
"""
Authentication router handling user registration, logins, JWT refresh rotation, and logout sessions.
"""

import contextlib
import datetime
import uuid

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import account_deletion, invites, password_reset, payments
from app import email as outbound
from app.admin.activity import evict_workspace
from app.admin.identity import (
    STAFF_MIN_PASSWORD,
    STAFF_SESSION_COOKIE,
    active_staff,
    record_sign_in,
    staff_password_too_short,
)
from app.config import settings
from app.dependencies import (
    commit_or_conflict,
    enforce_api_key_workspace_scope,
    get_api_key,
    get_current_user,
    get_db,
    resolve_active_api_key,
    user_for_access_token,
)
from app.models import APIKey, AuthSession, Membership, Plan, User, WorkspaceInvite, utcnow
from app.schemas import (
    MIN_PASSWORD_LENGTH,
    AccountDeletionRequest,
    DeletionPreview,
    DeletionScheduled,
    DeletionWorkspace,
    GeneratedUsernameResponse,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    PasswordResetRequested,
    Token,
    UserCreate,
    UsernameAvailabilityResponse,
    UsernameUpdate,
    UserProfile,
    UserResponse,
)
from app.security import (
    claims_match_user,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_password_hash,
    session_claims,
    verify_password,
)
from app.username import (
    find_user_by_username,
    generate_unique_username,
    is_valid_username_format,
    normalize_username,
)

router = APIRouter(prefix="/auth", tags=["auth"])
_STAFF_PASSWORD_DETAIL = f"Staff accounts need a password of at least {STAFF_MIN_PASSWORD} characters."


def _cleanup_auth_sessions(db: Session, user_id=None) -> None:
    query = db.query(AuthSession).filter(
        AuthSession.refresh_expires_at.is_not(None),
        AuthSession.refresh_expires_at < utcnow(),
    )
    if user_id is not None:
        query = query.filter(AuthSession.user_id == user_id)
    query.delete(synchronize_session=False)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    """Create an account and turn its unexpired email invites into pending memberships."""
    email = user_in.email.strip().lower()
    existing_user = db.query(User).filter(User.email == email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered."
        )

    if user_in.username:
        username = normalize_username(user_in.username)
        if find_user_by_username(db, username):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This username is already taken.",
            )
    else:
        username = generate_unique_username(db, seed=email.split("@")[0])

    hashed_pwd = get_password_hash(user_in.password)
    new_user = User(email=email, username=username, password_hash=hashed_pwd)

    db.add(new_user)
    commit_or_conflict(db, "That email or username was just taken. Please try again.")
    db.refresh(new_user)

    pending_invites = db.query(WorkspaceInvite).filter(WorkspaceInvite.email == new_user.email).all()
    for invite in pending_invites:
        if invites.is_expired(invite.created_at):
            db.delete(invite)
            continue
        db.add(
            Membership(
                user_id=new_user.id,
                workspace_id=invite.workspace_id,
                role=invite.role,
                status="pending_acceptance",
                invited_at=invite.created_at,
            )
        )
        db.delete(invite)
    if pending_invites:
        db.commit()

    return new_user


@router.get("/username-availability", response_model=UsernameAvailabilityResponse)
def check_username_availability(username: str, db: Session = Depends(get_db)):
    """Checks whether a username is valid and not already taken (used while typing)."""
    normalized = normalize_username(username)
    if not is_valid_username_format(normalized):
        return {"available": False}

    return {"available": find_user_by_username(db, normalized) is None}


@router.get("/generate-username", response_model=GeneratedUsernameResponse)
def generate_username_suggestion(seed: str | None = None, db: Session = Depends(get_db)):
    """Returns a fresh, available, randomly generated username suggestion."""
    return {"username": generate_unique_username(db, seed=seed)}


@router.patch("/me/username", response_model=UserResponse)
def update_username(
    payload: UsernameUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Updates the current user's username."""
    username = normalize_username(payload.username)

    if username == current_user.username:
        return current_user

    existing = find_user_by_username(db, username)
    if existing and existing.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This username is already taken.",
        )

    current_user.username = username
    commit_or_conflict(db, "That username was just taken. Please choose another.")
    db.refresh(current_user)
    return current_user


def _open_session(response: Response, access_token: str, refresh_token: str) -> None:
    """Hand the browser both cookies a signed-in session needs."""
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path="/api/v1/auth",
    )
    _set_session_cookie(response, access_token)


def _set_session_cookie(response: Response, access_token: str) -> None:
    """Sets a broad-path cookie carrying the access token so the nginx reverse
    proxy can gate console and visdom routes (including the visdom websocket,
    which cannot send Authorization headers) via an auth_request subrequest."""
    response.set_cookie(
        key="session_token",
        value=access_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )


@router.post("/login", response_model=Token)
def login(
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """
    Validates user credentials (mapping username to email in form data).
    Returns an access token in the JSON body and sets the refresh token in an HTTP-only cookie.
    """
    user = db.query(User).filter(User.email == form_data.username.strip().lower()).first()
    if user is not None and verify_password(form_data.password, user.password_hash):
        # A password reset, trash action or erasure may have raced the password check.
        user = account_deletion.lock_user(db, user.id, User.password_hash == user.password_hash)
    else:
        user = None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inactive user."
        )

    if account_deletion.final(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is being deleted.",
        )

    cancelled = account_deletion.cancel(user)
    _cleanup_auth_sessions(db)
    user.last_login_at = utcnow()
    if settings.ADMIN_ENABLED:
        record_sign_in(db, user)
    auth_session = AuthSession(user_id=user.id)
    auth_session.refresh_expires_at = utcnow() + datetime.timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    db.add(auth_session)
    db.flush()
    claims = session_claims(user, auth_session)
    db.commit()

    access_token = create_access_token(data=claims)
    refresh_token = create_refresh_token(data=claims)

    _open_session(response, access_token, refresh_token)

    return {"access_token": access_token, "token_type": "bearer", "deletion_cancelled": cancelled}


@router.post("/refresh", response_model=Token)
def refresh_session(request: Request, response: Response, db: Session = Depends(get_db)):
    """
    Validates the refresh token cookie, rotates it,
    and returns a new Access Token.
    """
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid refresh cookie."
        )

    try:
        payload = decode_token(refresh_token)
        user_id_str: str = payload.get("sub")
        token_type: str = payload.get("type")

        if user_id_str is None or token_type != "refresh":
            raise jwt.PyJWTError()
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token."
        ) from None

    try:
        user_id = uuid.UUID(user_id_str)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token."
        ) from None

    user = (
        db.query(User)
        .filter(User.id == user_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User associated with this token is inactive or does not exist."
        )

    if not claims_match_user(payload, user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This session has been logged out.",
        )

    _cleanup_auth_sessions(db)

    session_id = payload.get("sid")
    session_generation = payload.get("sg")
    if session_id is None and session_generation is None:
        # Refresh tokens issued before per-login rotation state existed remain
        # valid for their normal lifetime and are upgraded on first use.
        auth_session = AuthSession(user_id=user.id)
        auth_session.refresh_expires_at = utcnow() + datetime.timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
        db.add(auth_session)
        db.flush()
        token_generation = auth_session.generation
    else:
        try:
            session_id = uuid.UUID(session_id)
            token_generation = int(session_generation)
        except (TypeError, ValueError):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.") from None
        auth_session = (
            db.query(AuthSession)
            .filter(AuthSession.id == session_id, AuthSession.user_id == user.id)
            .with_for_update()
            .first()
        )
        if auth_session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")

    request_id = request.headers.get("X-Refresh-Request-ID")
    try:
        uuid.UUID(request_id or "")
    except (AttributeError, ValueError):
        request_id = str(uuid.uuid4())

    if token_generation == auth_session.generation:
        auth_session.generation += 1
        auth_session.last_rotation_id = request_id
    elif not (
        token_generation == auth_session.generation - 1
        and auth_session.last_rotation_id == request_id
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This refresh token has already been used.",
        )

    auth_session.refresh_expires_at = utcnow() + datetime.timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    # Take the replacement generation before commit. SQLAlchemy may expire the
    # row at commit, and a later revocation must never change these claims.
    claims = session_claims(user, auth_session)
    db.commit()

    # Rotate both access and refresh tokens only after the state transition is durable.
    new_access_token = create_access_token(data=claims)
    new_refresh_token = create_refresh_token(data=claims)

    _open_session(response, new_access_token, new_refresh_token)

    return {"access_token": new_access_token, "token_type": "bearer"}


def _users_logging_out(db: Session, request: Request) -> list[User]:
    """Everyone the request can still prove it is, from either cookie.

    Usually both cookies name the same account. A client can also hold only
    the session token, or two cookies that name different accounts, and each
    of those is a token that must stop working.
    """
    found = {}
    refresh_token = request.cookies.get("refresh_token")
    if refresh_token:
        try:
            user_id = uuid.UUID(decode_token(refresh_token).get("sub"))
        except (jwt.PyJWTError, TypeError, ValueError):
            user_id = None
        if user_id is not None:
            user = (
                db.query(User)
                .filter(User.id == user_id)
                .with_for_update()
                .populate_existing()
                .first()
            )
            if user is not None:
                found[user.id] = user

    access_token = request.cookies.get("session_token")
    if access_token:
        try:
            access_payload = decode_token(access_token)
            access_user_id = uuid.UUID(access_payload.get("sub"))
        except (jwt.PyJWTError, TypeError, ValueError):
            access_user_id = None
        if access_user_id is not None:
            user = (
                db.query(User)
                .filter(User.id == access_user_id)
                .with_for_update()
                .populate_existing()
                .first()
            )
            if user is not None and access_payload.get("type") == "access" and claims_match_user(access_payload, user):
                found[user.id] = user
    return list(found.values())


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(key="refresh_token", path="/api/v1/auth")
    response.delete_cookie(key="session_token", path="/")
    response.delete_cookie(key=STAFF_SESSION_COOKIE, path="/admin")
    response.delete_cookie(key="session", path="/admin")  # Older console sessions used this name.


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db), return_to_login: bool = False):
    """Clears the session cookies and revokes the tokens already issued.

    Bumping `token_version` is what actually ends the session, since every path
    that resolves a token checks it. Clearing the cookies only ends it for a
    client that cooperates, which a stolen token does not. So if the bump cannot
    be saved, the answer is an error and not a logout that did not happen. The
    cookies are cleared either way, so this browser is not left signed in.
    """
    try:
        users = _users_logging_out(db, request)
        for user in users:
            user.token_version = (user.token_version or 0) + 1
            db.query(AuthSession).filter(AuthSession.user_id == user.id).delete(
                synchronize_session=False
            )
        if users:
            db.commit()
    except SQLAlchemyError:
        with contextlib.suppress(SQLAlchemyError):
            db.rollback()
        response = JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Could not log out. Please try again."},
        )
        _clear_session_cookies(response)
        return response

    if return_to_login:
        response = RedirectResponse("/login", status_code=303)
        _clear_session_cookies(response)
        return response
    _clear_session_cookies(response)
    return {"detail": "Successfully logged out"}


@router.post("/forgot-password", response_model=PasswordResetRequested, status_code=status.HTTP_202_ACCEPTED)
def forgot_password(body: PasswordResetRequest, db: Session = Depends(get_db)):
    """Email a reset link, answering the same whether or not the account exists.

    The reply says only whether this server can send email at all, so the page
    can point to support instead of leaving someone waiting for a message that
    will never come. It never says whether the address has an account.
    """
    email_enabled = outbound.configured()
    if email_enabled:
        user = db.query(User).filter(User.email == body.email.strip().lower()).first()
        if user is not None and user.is_active:
            token = password_reset.issue(db, user)
            if token is not None:
                outbound.send_password_reset_email(
                    user.email,
                    f"{settings.FRONTEND_URL}/reset-password#token={token}",
                    password_reset.LINK_MINUTES,
                )
    return {"email_enabled": email_enabled, "support_contact": settings.SUPPORT_CONTACT}


@router.post("/reset-password")
def reset_password(body: PasswordResetConfirm, db: Session = Depends(get_db)):
    """Set a new password from an emailed link, signing out every session."""
    try:
        user = password_reset.redeem(db, body.token, body.password)
    except password_reset.StaffPasswordTooShort:
        raise HTTPException(status_code=422, detail=_STAFF_PASSWORD_DETAIL) from None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired. Ask for a new one.",
        )
    return {"detail": "Your password has been changed. Sign in with the new one."}


@router.post("/change-password", response_model=Token)
def change_password(
    body: PasswordChange,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change your own password, which signs out everywhere else.

    Bumping ``token_version`` ends every session this account has, including
    this one, so a fresh pair of tokens is issued to the browser that made the
    change. Anything signed in elsewhere with the old password is closed, which
    is the point of changing it.
    """
    if not verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That is not your current password.",
        )
    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The new password is the same as the current one.",
        )
    current_user = account_deletion.lock_user(
        db, current_user.id,
        User.password_hash == current_user.password_hash,
        User.token_version == current_user.token_version,
        User.is_active.is_(True),
    )
    if current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in again to change your password.")
    if staff_password_too_short(db, current_user, body.new_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_STAFF_PASSWORD_DETAIL)

    current_user.password_hash = get_password_hash(body.new_password)
    current_user.token_version = (current_user.token_version or 0) + 1
    password_reset.spend_all(db, current_user)
    db.query(AuthSession).filter(AuthSession.user_id == current_user.id).delete(
        synchronize_session=False
    )
    auth_session = AuthSession(user_id=current_user.id)
    db.add(auth_session)
    db.flush()
    claims = session_claims(current_user, auth_session)
    db.commit()

    access_token = create_access_token(data=claims)
    _open_session(response, access_token, create_refresh_token(data=claims))
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/verify")
def verify_session(request: Request, db: Session = Depends(get_db)):
    """auth_request target for the nginx reverse proxy. Returns 200 when the
    caller presents either a valid `session_token` cookie (browser read path) or
    a valid `X-API-KEY` (programmatic write path), and 401 otherwise. This is a
    coarse "is this a legitimate caller?" gate; the precise workspace + role check
    is done separately by the visdom resolve endpoints.

    Both paths resolve against the database so that logging out, or revoking a
    key, actually closes the gate. Note that nginx caches this response per
    credential, so a revoked session keeps passing until that entry expires."""
    user = user_for_access_token(db, request.cookies.get("session_token"))
    if user is not None and user.is_active:
        return {"status": "ok", "auth": "session"}

    if resolve_active_api_key(db, request.headers.get("X-API-KEY")) is not None:
        return {"status": "ok", "auth": "api_key"}

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No valid session or API key.",
    )


@router.get("/me", response_model=UserProfile)
def get_user_profile(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Returns the current authenticated user's profile info."""
    profile = UserResponse.model_validate(current_user).model_dump()
    is_staff = active_staff(db, current_user.id) is not None
    return {
        **profile,
        "has_staff_access": settings.ADMIN_ENABLED and is_staff,
        "password_min_length": STAFF_MIN_PASSWORD if is_staff else MIN_PASSWORD_LENGTH,
    }

@router.get("/key-check")
def check_api_key(
    workspace_id: uuid.UUID | None = None,
    key_record: APIKey = Depends(get_api_key),
    db: Session = Depends(get_db),
):
    """
    Verifies an API key and returns the owner details. If a workspace_id is
    supplied, additionally enforces the key's workspace-scope binding for that
    workspace: a workspace-scoped key is rejected (403) for any workspace it is
    not bound to, and any key is rejected if its owner has lost access there.
    """
    response = {
        "status": "authenticated",
        "email": key_record.owner.email,
        "key_name": key_record.name,
        "scope": key_record.scope,
    }

    if workspace_id is not None:
        enforce_api_key_workspace_scope(db, key_record, workspace_id)
        response["workspace_id"] = str(workspace_id)
        response["workspace_access"] = "granted"

    return response


def _preview(db: Session, user: User) -> dict:
    state = account_deletion.standing(db, user)
    return {
        "grace_days": account_deletion.GRACE_DAYS,
        "blockers": [
            DeletionWorkspace(id=ws.id, name=ws.name, slug=ws.slug, reason=reason)
            for ws, reason in state["blockers"]
        ],
        "leaving_with": [
            DeletionWorkspace(id=ws.id, name=ws.name, slug=ws.slug)
            for ws in state["leaving_with"]
        ],
        "renewing_plan": _renewing_plan(db, user),
    }


def _renewing_plan(db: Session, user: User) -> str | None:
    live = payments.current(db, user)
    if live is None or live.ends_at is not None:
        return None
    plan = db.get(Plan, live.plan_id) if live.plan_id else None
    return plan.name if plan else "paid"


@router.get("/me/deletion", response_model=DeletionPreview)
def preview_account_deletion(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What deleting this account would take with it, and what is in the way."""
    return _preview(db, current_user)


@router.post("/me/deletion", response_model=DeletionScheduled, status_code=status.HTTP_202_ACCEPTED)
def request_account_deletion(
    body: AccountDeletionRequest,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Close the account now and delete it after the waiting period.

    Every session ends and every key stops working straight away. Signing in
    before the deadline cancels the whole thing.
    """
    if not verify_password(body.password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That is not your password.",
        )
    preview = _preview(db, current_user)
    if preview["blockers"]:
        names = ", ".join(ws.name for ws in preview["blockers"])
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Put someone else in charge of {names} first.",
        )

    try:
        delete_after = account_deletion.request(db, current_user)
    except account_deletion.ActiveStaff as exc:
        raise HTTPException(status_code=409, detail="Stop staff access before deleting this account.") from exc
    except (payments.PaymentsDown, payments.PaymentsOff) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Your paid plan could not be stopped, so the account was not deleted. Try again shortly.",
        ) from exc
    if delete_after is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The account changed. Sign in again before requesting deletion.",
        )
    for ws in preview["leaving_with"]:
        evict_workspace(ws.slug, "this account is being deleted")

    _clear_session_cookies(response)
    return {"delete_after": delete_after}
