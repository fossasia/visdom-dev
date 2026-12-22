# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""
Workspace router handling workspace CRUD, team memberships/roles, and
public shared-link tokens.
"""

import base64
import binascii
import datetime
import json
import uuid
from typing import List, Union

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, contains_eager
from sqlalchemy.orm.exc import StaleDataError

from app import invites, retention
from app.admin.activity import FilesKept, drop_workspace
from app.config import settings
from app.dependencies import commit_or_conflict, get_current_user, get_db
from app.email import build_share_link_url, send_workspace_invite_email
from app.models import Membership, SharedLink, User, Workspace, WorkspaceInvite, WorkspaceInviteSend, utcnow
from app.schemas.workspace import (
    MemberInvite,
    MemberPageResponse,
    MemberResponse,
    MemberRoleUpdate,
    MyWorkspaceResponse,
    OwnerTransfer,
    PendingInviteResponse,
    RetentionNotice,
    SharedLinkCreate,
    SharedLinkJoinRequest,
    SharedLinkJoinResponse,
    SharedLinkResponse,
    StarredUpdate,
    WorkspaceCreate,
)
from app.security import get_password_hash, verify_password
from app.usage import (
    allowance,
    hold_account,
    invites_waiting,
    invites_waiting_in,
    members_used,
    refuse_if_at_limit,
    refuse_if_daily_invite_limit_reached,
    refuse_if_full,
    refuse_if_no_seat,
    workspaces_used,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _get_membership(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> Membership | None:
    return (
        db.query(Membership)
        .filter(Membership.workspace_id == workspace_id, Membership.user_id == user_id)
        .first()
    )


def _require_member(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
    """Ensures the user is an active member of the workspace, else 404."""
    membership = _get_membership(db, workspace_id, user_id)
    if not membership or membership.status != "active":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    return membership


def _require_admin(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
    membership = _require_member(db, workspace_id, user_id)
    if membership.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace admins can perform this action.",
        )
    return membership


def _owner_of(db: Session, workspace: Workspace) -> User | None:
    if workspace.created_by is None:
        return None
    return db.query(User).filter(User.id == workspace.created_by).first()


def _to_member_response(membership: Membership) -> MemberResponse:
    return MemberResponse(
        user_id=membership.user_id,
        email=membership.user.email,
        role=membership.role,
        status=membership.status,
    )


def _invite_to_member_response(invite: WorkspaceInvite) -> MemberResponse:
    return MemberResponse(
        invite_id=invite.id,
        email=invite.email,
        role=invite.role,
        status="pending_acceptance",
    )


def _encode_member_cursor(email: str, kind: str, item_id: uuid.UUID) -> str:
    raw_cursor = json.dumps(
        {"email": email, "kind": kind, "id": str(item_id)}, separators=(",", ":")
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw_cursor).decode("ascii").rstrip("=")


def _decode_member_cursor(cursor: str) -> tuple[str, str, uuid.UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        decoded = base64.b64decode(
            f"{cursor}{padding}", altchars=b"-_", validate=True
        ).decode("utf-8")
        payload = json.loads(decoded)
        email = payload["email"]
        kind = payload["kind"]
        item_id = payload["id"]
        if not isinstance(email, str) or not email or len(email) > 100:
            raise ValueError("Invalid cursor email")
        if kind not in {"m", "i"}:
            raise ValueError("Unknown cursor kind")
        if not isinstance(item_id, str):
            raise ValueError("Invalid cursor id")
        return email, kind, uuid.UUID(item_id)
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeDecodeError, binascii.Error):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid member listing cursor.",
        ) from None


def _member_email_sort_key(email: str) -> bytes:
    """Match PostgreSQL's C collation ordering used by the paged queries."""
    return email.encode("utf-8")


def _dispatch_invite_email(to_email: str, workspace_name: str, invite_url: str) -> None:
    send_workspace_invite_email(
        to_email=to_email.strip().lower(),
        workspace_name=workspace_name,
        invite_url=invite_url
    )


def _to_my_workspace_response(workspace: Workspace, membership: Membership) -> MyWorkspaceResponse:
    return MyWorkspaceResponse(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        created_by=workspace.created_by,
        role=membership.role,
        starred=bool(membership.starred),
        is_active=bool(workspace.is_active),
    )


def _to_shared_link_response(link: SharedLink) -> SharedLinkResponse:
    return SharedLinkResponse(
        id=link.id,
        workspace_id=link.workspace_id,
        role=link.role,
        expires_at=link.expires_at,
        has_password=bool(link.password_hash),
        invite_email=link.invite_email,
    )


# --- WORKSPACES ---
@router.post("", response_model=MyWorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    workspace_in: WorkspaceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates a workspace and grants the creator an admin membership."""
    existing = db.query(Workspace).filter(Workspace.slug == workspace_in.slug).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A workspace with this slug already exists.",
        )

    refuse_if_at_limit(db, current_user, "workspaces")
    workspace = Workspace(name=workspace_in.name, slug=workspace_in.slug, created_by=current_user.id)
    db.add(workspace)
    try:
        db.flush()  # populate workspace.id before creating the membership row
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A workspace with this slug already exists.",
        ) from None

    membership = Membership(user_id=current_user.id, workspace_id=workspace.id, role="admin")
    db.add(membership)
    commit_or_conflict(db, "A workspace with this slug already exists.")
    db.refresh(workspace)
    db.refresh(membership)
    return _to_my_workspace_response(workspace, membership)


@router.get("", response_model=List[MyWorkspaceResponse])
def list_workspaces(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists all workspaces the current user is an active member of."""
    rows = (
        db.query(Workspace, Membership)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .filter(Membership.user_id == current_user.id, Membership.status == "active")
        .all()
    )
    return [_to_my_workspace_response(ws, membership) for ws, membership in rows]


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a workspace, its memberships, shared links and plot files. Admins only.

    The files go first. If an instance does not confirm, nothing is deleted and
    the caller is asked to try again, so no rows are left pointing at files that
    are gone and no files are left that nothing points at.
    """
    _require_admin(db, workspace_id, current_user.id)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    try:
        drop_workspace(workspace.id)
    except FilesKept:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The workspace could not be deleted right now. Please try again.",
        ) from None
    db.delete(workspace)
    db.commit()


@router.get("/{workspace_id}/retention", response_model=RetentionNotice)
def workspace_retention(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """How long this workspace keeps work, and what is about to go."""
    _require_member(db, workspace_id, current_user.id)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    return retention.notice(db, workspace)


@router.patch("/{workspace_id}/star", response_model=MyWorkspaceResponse)
def set_workspace_starred(
    workspace_id: uuid.UUID,
    payload: StarredUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stars/unstars a workspace for the current user. A personal preference, not admin-gated."""
    membership = _require_member(db, workspace_id, current_user.id)
    membership.starred = payload.starred
    db.commit()
    db.refresh(membership)

    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    return _to_my_workspace_response(workspace, membership)


def _drop_expired_invite(
    db: Session, workspace_id: uuid.UUID, email: str, invitee: User | None
) -> None:
    """Clear an expired invite to this email so it can be sent again before the sweep.

    The delete itself checks the row is still an expired pending invite, so an
    invite accepted between the lookup and the delete is never removed.
    """
    before = invites.cutoff()
    if before is None:
        return
    if invitee:
        db.query(Membership).filter(
            Membership.workspace_id == workspace_id,
            Membership.user_id == invitee.id,
            Membership.status == "pending_acceptance",
            Membership.invited_at < before,
        ).delete(synchronize_session="fetch")
    else:
        db.query(WorkspaceInvite).filter(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.email == email,
            WorkspaceInvite.created_at < before,
        ).delete(synchronize_session="fetch")
    db.flush()


# --- MEMBERSHIPS ---
@router.post("/{workspace_id}/members", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
def invite_member(
    workspace_id: uuid.UUID,
    invite: MemberInvite,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Invites a collaborator by email, creating a pending invite. Admins only."""
    _require_admin(db, workspace_id, current_user.id)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    email_lower = invite.email.strip().lower()
    invitee = db.query(User).filter(User.email == email_lower).first()
    _drop_expired_invite(db, workspace_id, email_lower, invitee)

    refuse_if_no_seat(db, _owner_of(db, workspace) or current_user)

    if invitee:
        if _get_membership(db, workspace_id, invitee.id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User is already a member of, or already has a pending invite to, this workspace.",
            )
    else:
        existing_invite = (
            db.query(WorkspaceInvite)
            .filter(WorkspaceInvite.workspace_id == workspace_id, WorkspaceInvite.email == email_lower)
            .first()
        )
        if existing_invite:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This email has already been invited to this workspace.",
            )

    refuse_if_daily_invite_limit_reached(db, _owner_of(db, workspace) or current_user, workspace_id)

    if invitee:
        membership = Membership(
            user_id=invitee.id, workspace_id=workspace_id, role=invite.role, status="pending_acceptance",
            invited_at=utcnow()
        )
        db.add_all([membership, WorkspaceInviteSend(workspace_id=workspace_id)])
        commit_or_conflict(
            db,
            "User is already a member of, or already has a pending invite to, this workspace.",
        )
        db.refresh(membership)
        _dispatch_invite_email(
            to_email=email_lower, workspace_name=workspace.name, invite_url=settings.FRONTEND_URL
        )
        return _to_member_response(membership)

    ws_invite = WorkspaceInvite(
        workspace_id=workspace_id, email=email_lower, role=invite.role, invited_by=current_user.id
    )
    db.add_all([ws_invite, WorkspaceInviteSend(workspace_id=workspace_id)])
    commit_or_conflict(db, "This email has already been invited to this workspace.")
    db.refresh(ws_invite)
    _dispatch_invite_email(
        to_email=email_lower, workspace_name=workspace.name, invite_url=settings.FRONTEND_URL
    )
    return _invite_to_member_response(ws_invite)


@router.get(
    "/{workspace_id}/members",
    response_model=Union[List[MemberResponse], MemberPageResponse],
)
def list_members(
    workspace_id: uuid.UUID,
    response: Response,
    limit: int | None = Query(default=None, ge=1, le=100, description="Page size (maximum 100)."),
    cursor: str | None = Query(default=None, max_length=512, description="Cursor from the previous page."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists a bounded page, keeping the legacy list body unless pagination is requested."""
    _require_member(db, workspace_id, current_user.id)

    pagination_requested = limit is not None or cursor is not None
    page_size = limit or 100
    email_collation = "C" if db.get_bind().dialect.name == "postgresql" else "binary"
    member_email = func.lower(User.email).collate(email_collation)
    invite_email = func.lower(WorkspaceInvite.email).collate(email_collation)
    membership_query = (
        db.query(Membership)
        .join(Membership.user)
        .options(contains_eager(Membership.user))
        .filter(Membership.workspace_id == workspace_id)
    )
    invite_query = db.query(WorkspaceInvite).filter(WorkspaceInvite.workspace_id == workspace_id)
    cursor_email: str | None = None
    cursor_kind: str | None = None
    cursor_id: uuid.UUID | None = None
    if cursor is not None:
        cursor_email, cursor_kind, cursor_id = _decode_member_cursor(cursor)

        after_member = member_email > cursor_email
        if cursor_kind == "m":
            after_member = or_(
                after_member,
                and_(member_email == cursor_email, Membership.user_id > cursor_id),
            )
        membership_query = membership_query.filter(after_member)

        after_invite = invite_email > cursor_email
        if cursor_kind == "m":
            after_invite = or_(after_invite, invite_email == cursor_email)
        else:
            after_invite = or_(
                after_invite,
                and_(invite_email == cursor_email, WorkspaceInvite.id > cursor_id),
            )
        invite_query = invite_query.filter(after_invite)

    total = (
        db.query(Membership)
        .filter(Membership.workspace_id == workspace_id)
        .count()
        + db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.workspace_id == workspace_id)
        .count()
    )

    fetched_memberships = membership_query.order_by(member_email, Membership.user_id).limit(page_size + 1).all()
    fetched_invites = invite_query.order_by(invite_email, WorkspaceInvite.id).limit(page_size + 1).all()
    rows = [
        (
            membership.user.email.lower(),
            0,
            membership.user_id.bytes,
            "m",
            membership,
        )
        for membership in fetched_memberships
    ]
    rows.extend(
        (invite.email.lower(), 1, invite.id.bytes, "i", invite)
        for invite in fetched_invites
    )
    rows.sort(key=lambda row: (_member_email_sort_key(row[0]), row[1], row[2]))
    has_more = len(rows) > page_size
    page = rows[:page_size]
    next_cursor = None
    if has_more:
        email, _, _, kind, item = page[-1]
        item_id = item.user_id if kind == "m" else item.id
        next_cursor = _encode_member_cursor(email, kind, item_id)

    items = [
        _to_member_response(item) if kind == "m" else _invite_to_member_response(item)
        for _, _, _, kind, item in page
    ]
    if not pagination_requested:
        response.headers["X-Total-Count"] = str(total)
        if next_cursor:
            response.headers["X-Next-Cursor"] = next_cursor
        return items

    return MemberPageResponse(items=items, total=total, next_cursor=next_cursor)


@router.put("/{workspace_id}/members/{user_id}", response_model=MemberResponse)
def update_member_role(
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    role_update: MemberRoleUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Updates a collaborator's role. Admins only, and only for other members —
    no one can change their own role, and the workspace owner's role can only
    ever be set by no one at all (it's fixed once the workspace is created).
    """
    _require_admin(db, workspace_id, current_user.id)

    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot change your own role.",
        )

    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    if workspace.created_by == user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The workspace owner's role cannot be changed.",
        )

    membership = _get_membership(db, workspace_id, user_id)
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found in this workspace.")
    if membership.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Approve this member's request before changing their role.",
        )

    membership.role = role_update.role
    db.commit()
    db.refresh(membership)
    return _to_member_response(membership)


@router.post("/{workspace_id}/owner", response_model=MyWorkspaceResponse)
def transfer_ownership(
    workspace_id: uuid.UUID,
    payload: OwnerTransfer,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hand the workspace to another active member. Owner only.

    The new owner becomes an admin and the workspace counts against their plan
    from then on, so the move is refused when their plan has no room for it.
    The previous owner stays on as an admin, and can leave afterwards like
    anyone else.
    """
    membership = _require_admin(db, workspace_id, current_user.id)
    workspace = (
        db.query(Workspace)
        .filter(Workspace.id == workspace_id)
        .with_for_update()
        .first()
    )
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    if workspace.created_by != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the workspace owner can hand it over.",
        )
    if payload.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You already own this workspace.",
        )

    target = _get_membership(db, workspace_id, payload.user_id)
    if not target or target.status != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Only an active member of this workspace can become its owner.",
        )

    new_owner = target.user
    hold_account(db, new_owner)
    tier = new_owner.tier or "free"
    room = allowance(db, new_owner, "workspaces")
    if room is not None and workspaces_used(db, new_owner) >= room:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"{new_owner.email} has no room for another workspace on the {tier} plan.",
        )
    arriving = (
        db.query(Membership)
        .filter(
            Membership.workspace_id == workspace_id,
            Membership.status == "active",
            Membership.user_id != new_owner.id,
        )
        .count()
    )
    arriving += invites_waiting_in(db, workspace_id)
    ceiling = allowance(db, new_owner, "members")
    held = members_used(db, new_owner) + invites_waiting(db, new_owner)
    if ceiling is not None and held + arriving > ceiling:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"{new_owner.email} has no room for this many members on the {tier} plan.",
        )

    target.role = "admin"
    workspace.created_by = new_owner.id
    db.commit()
    db.refresh(workspace)
    db.refresh(membership)
    return _to_my_workspace_response(workspace, membership)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Removes a member from the workspace. Admins can remove non-owner members; members may
    remove (leave) themselves. The workspace owner (its creator) can only be removed by
    themselves — no other admin can kick the owner out.
    """
    is_self_leave = current_user.id == user_id
    if is_self_leave:
        requester_membership = _get_membership(db, workspace_id, current_user.id)
        if not requester_membership:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    else:
        requester_membership = _require_member(db, workspace_id, current_user.id)
        if requester_membership.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only workspace admins can remove other members.",
            )

    workspace = (
        db.query(Workspace).filter(Workspace.id == workspace_id).with_for_update().first()
    )
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    if workspace.created_by == user_id and not is_self_leave:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the workspace owner can remove themselves from the workspace.",
        )

    membership = _get_membership(db, workspace_id, user_id)
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found in this workspace.")

    if membership.status == "active" and membership.role == "admin":
        other_admins = (
            db.query(Membership)
            .filter(
                Membership.workspace_id == workspace_id,
                Membership.role == "admin",
                Membership.status == "active",
                Membership.user_id != user_id,
            )
            .with_for_update()
            .all()
        )
        if not other_admins:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the last admin of a workspace.",
            )

    db.delete(membership)
    db.commit()


@router.delete("/{workspace_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_email_invite(
    workspace_id: uuid.UUID,
    invite_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancels a pending email invite. Admins only."""
    _require_admin(db, workspace_id, current_user.id)

    invite = (
        db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.id == invite_id, WorkspaceInvite.workspace_id == workspace_id)
        .first()
    )
    if not invite:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite not found in this workspace.")

    db.delete(invite)
    db.commit()


@router.post("/{workspace_id}/members/{user_id}/approve", response_model=MemberResponse)
def approve_member(
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Approves a pending shared-link join request. Admins only."""
    _require_admin(db, workspace_id, current_user.id)

    membership = _get_membership(db, workspace_id, user_id)
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found in this workspace.")
    if membership.status != "pending_approval":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="There's no join request awaiting approval for this member.",
        )

    owner = _owner_of(db, membership.workspace)
    if owner is not None:
        refuse_if_no_seat(db, owner)

    membership.status = "active"
    db.commit()
    db.refresh(membership)
    return _to_member_response(membership)


def _commit_or_expired(db: Session, membership: Membership) -> None:
    """Commit this invite write, or 410 if the expiry sweep removed the row.

    The pending membership is loaded and then written later. The sweep can
    delete that row in between, on its own transaction. The UPDATE or DELETE
    then matches nothing and SQLAlchemy raises ``StaleDataError``. A missing
    row is the expired-invite outcome. A stale write that leaves the row in
    place is not, and every other database error propagates unchanged.
    """
    user_id = membership.user_id
    workspace_id = membership.workspace_id
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        still_there = (
            db.query(Membership.user_id)
            .filter(Membership.user_id == user_id, Membership.workspace_id == workspace_id)
            .first()
        )
        if still_there is None:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This invite has expired.",
            ) from None
        raise


@router.post("/{workspace_id}/members/me/accept", response_model=MemberResponse)
def accept_invite(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Accept a direct email invite sent to the current user.

    The row is locked for the decision, so on PostgreSQL the expiry sweep
    cannot delete it until this request finishes. An invite past
    ``INVITE_EXPIRY_DAYS`` is removed and refused. If the sweep still wins the
    race and the pending row is gone before the write commits, the response is
    the same expired-invite refusal rather than a stale-row error.
    """
    membership = (
        db.query(Membership)
        .filter(Membership.workspace_id == workspace_id, Membership.user_id == current_user.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No invite found for this workspace.")
    if membership.status != "pending_acceptance":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="There's no pending invite for you to accept in this workspace.",
        )
    if invites.is_expired(membership.invited_at):
        db.delete(membership)
        _commit_or_expired(db, membership)
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This invite has expired.")

    owner = _owner_of(db, membership.workspace)
    if owner is not None and owner.id != current_user.id:
        refuse_if_full(db, owner)

    membership.status = "active"
    _commit_or_expired(db, membership)
    db.refresh(membership)
    return _to_member_response(membership)


@router.get("/invites/pending", response_model=List[PendingInviteResponse])
def list_pending_invites(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists the current user's unexpired pending email invites."""
    query = (
        db.query(Workspace, Membership)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .filter(Membership.user_id == current_user.id, Membership.status == "pending_acceptance")
    )
    rows = invites.unexpired(query, Membership.invited_at).all()
    return [PendingInviteResponse(workspace=ws, role=membership.role) for ws, membership in rows]


# --- SHARED LINKS ---
@router.post("/{workspace_id}/share", response_model=SharedLinkResponse, status_code=status.HTTP_201_CREATED)
def create_shared_link(
    workspace_id: uuid.UUID,
    link_in: SharedLinkCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generates a secure public share token for the workspace. Admins only."""
    _require_admin(db, workspace_id, current_user.id)
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    invite_email = link_in.invite_email.strip().lower() if link_in.invite_email else None

    if invite_email:
        owner = _owner_of(db, workspace) or current_user
        hold_account(db, owner)
        refuse_if_daily_invite_limit_reached(db, owner, workspace_id)

    link = SharedLink(
        workspace_id=workspace_id,
        role=link_in.role,
        expires_at=link_in.expires_at,
        password_hash=get_password_hash(link_in.password) if link_in.password else None,
        invite_email=invite_email,
    )
    if invite_email:
        db.add_all([link, WorkspaceInviteSend(workspace_id=workspace_id)])
    else:
        db.add(link)
    db.commit()
    db.refresh(link)

    if invite_email:
        _dispatch_invite_email(
            to_email=invite_email,
            workspace_name=workspace.name,
            invite_url=build_share_link_url(link.id),
        )

    return _to_shared_link_response(link)


@router.get("/{workspace_id}/share", response_model=List[SharedLinkResponse])
def list_shared_links(
    workspace_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists all active share links for the workspace."""
    _require_member(db, workspace_id, current_user.id)
    links = db.query(SharedLink).filter(SharedLink.workspace_id == workspace_id).all()
    return [_to_shared_link_response(link) for link in links]


@router.delete("/share/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_shared_link(
    link_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revokes a public sharing link. Admins of the owning workspace only."""
    link = db.query(SharedLink).filter(SharedLink.id == link_id).first()
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared link not found.")

    _require_admin(db, link.workspace_id, current_user.id)

    db.delete(link)
    db.commit()


@router.post("/share/{link_id}/join", response_model=SharedLinkJoinResponse)
def join_via_shared_link(
    link_id: uuid.UUID,
    join_in: SharedLinkJoinRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Requests to join the workspace behind a shared link. Admins must approve."""
    link = db.query(SharedLink).filter(SharedLink.id == link_id).first()
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared link not found or has been revoked.")

    if link.expires_at:
        link_expires = link.expires_at
        if link_expires.tzinfo is None:
            link_expires = link_expires.replace(tzinfo=datetime.timezone.utc)
        if link_expires < utcnow():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="This shared link has expired.")

    if link.invite_email and link.invite_email != current_user.email.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invite was issued to a different email address.",
        )

    if link.password_hash:
        if not join_in.password:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="This shared link requires a password."
            )
        if not verify_password(join_in.password, link.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect password for this shared link."
            )

    workspace = db.query(Workspace).filter(Workspace.id == link.workspace_id).first()
    if not workspace:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="The workspace behind this link no longer exists."
        )

    existing = _get_membership(db, workspace.id, current_user.id)
    if existing:
        return SharedLinkJoinResponse(workspace=workspace, role=existing.role, status=existing.status)

    membership = Membership(
        user_id=current_user.id, workspace_id=workspace.id, role=link.role, status="pending_approval"
    )
    db.add(membership)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _get_membership(db, workspace.id, current_user.id)
        if existing is None:
            raise
        return SharedLinkJoinResponse(
            workspace=workspace, role=existing.role, status=existing.status
        )

    return SharedLinkJoinResponse(workspace=workspace, role=membership.role, status="pending_approval")
