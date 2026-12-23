# Copyright 2017-present, The Visdom Authors
"""Focused coverage for the access/refresh token lifecycle.

The existing auth tests cover the main happy paths. These tests exercise the
boundaries where a JWT can otherwise be accepted by the wrong endpoint or
continue working after the account's session generation changes.
"""

import datetime
import uuid

import jwt

from app.config import settings
from app.models import AuthSession, User
from app.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
)

AUTH = "/api/v1/auth"


def _refresh_cookie(client, token):
    client.cookies.clear()
    client.cookies.set("refresh_token", token, path=f"{AUTH}")


def _access_token(user_id, *, token_version=0, expires_delta=None):
    return create_access_token(
        {"sub": str(user_id), "tv": token_version},
        expires_delta=expires_delta,
    )


def _refresh_token(user_id, *, token_version=0, expires_delta=None, sid=None, sg=None):
    claims = {"sub": str(user_id), "tv": token_version}
    if sid is not None:
        claims.update({"sid": str(sid), "sg": sg})
    return create_refresh_token(
        claims,
        expires_delta=expires_delta,
    )


def test_issued_tokens_have_distinct_types_and_expected_claims(
    client, make_user, db_session
):
    user = make_user(email="token-claims@example.com")

    response = client.post(
        f"{AUTH}/login",
        data={"username": user["email"], "password": user["password"]},
    )
    assert response.status_code == 200

    access = decode_token(response.json()["access_token"])
    refresh = decode_token(client.cookies.get("refresh_token"))
    auth_session = db_session.get(AuthSession, uuid.UUID(access["sid"]))

    assert access["type"] == "access"
    assert refresh["type"] == "refresh"
    assert access["sub"] == refresh["sub"] == user["id"]
    assert access["tv"] == refresh["tv"] == 0
    assert auth_session is not None
    assert auth_session.user_id == uuid.UUID(user["id"])
    assert access["sid"] == refresh["sid"] == str(auth_session.id)
    assert access["sg"] == refresh["sg"] == auth_session.generation == 0
    assert access["exp"] > access["iat"] if "iat" in access else access["exp"] > 0


def test_access_endpoint_rejects_missing_malformed_expired_and_refresh_tokens(
    client, make_user
):
    user = make_user(email="access-boundaries@example.com")
    endpoint = f"{AUTH}/me"

    assert client.get(endpoint).status_code == 401
    assert client.get(endpoint, headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401

    expired = _access_token(
        user["id"], expires_delta=datetime.timedelta(seconds=-1)
    )
    assert client.get(endpoint, headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    refresh = _refresh_token(user["id"])
    assert client.get(endpoint, headers={"Authorization": f"Bearer {refresh}"}).status_code == 401


def test_access_endpoint_rejects_wrong_signature_and_unknown_user(client, make_user):
    user = make_user(email="signature-boundaries@example.com")
    wrong_signature = jwt.encode(
        {
            "sub": user["id"],
            "tv": 0,
            "type": "access",
            "exp": datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(minutes=5),
        },
        "a-different-secret",
        algorithm=settings.JWT_ALGORITHM,
    )
    unknown_user = _access_token(uuid.uuid4())

    endpoint = f"{AUTH}/me"
    assert client.get(endpoint, headers={"Authorization": f"Bearer {wrong_signature}"}).status_code == 401
    assert client.get(endpoint, headers={"Authorization": f"Bearer {unknown_user}"}).status_code == 401


def test_old_access_and_refresh_tokens_stop_working_after_session_generation_changes(
    client, make_user, db_session
):
    user = make_user(email="generation-revocation@example.com")
    access = user["headers"]["Authorization"]
    refresh = client.cookies.get("refresh_token")
    assert refresh

    record = db_session.query(User).filter(User.id == uuid.UUID(user["id"])).one()
    record.token_version += 1
    db_session.commit()

    assert client.get(f"{AUTH}/me", headers={"Authorization": access}).status_code == 401
    _refresh_cookie(client, refresh)
    response = client.post(f"{AUTH}/refresh")
    assert response.status_code == 401
    assert "Max-Age=0" not in "\n".join(response.headers.get_list("set-cookie"))


def test_refresh_requires_a_refresh_token_and_rejects_access_token(client, make_user):
    user = make_user(email="refresh-type@example.com")
    access = user["headers"]["Authorization"].split(" ", 1)[1]

    client.cookies.clear()
    assert client.post(f"{AUTH}/refresh").status_code == 401

    _refresh_cookie(client, access)
    response = client.post(f"{AUTH}/refresh")
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid refresh token."


def test_refresh_rejects_expired_malformed_and_unknown_user_tokens(client, make_user):
    user = make_user(email="refresh-boundaries@example.com")
    current = decode_token(client.cookies.get("refresh_token"))
    cases = [
        "not-a-jwt",
        _refresh_token(
            user["id"], expires_delta=datetime.timedelta(seconds=-1),
            sid=current["sid"], sg=current["sg"],
        ),
        _refresh_token(uuid.uuid4(), sid=uuid.uuid4(), sg=0),
    ]

    for token in cases:
        _refresh_cookie(client, token)
        assert client.post(f"{AUTH}/refresh").status_code == 401


def test_refresh_rotates_both_tokens_and_new_access_token_is_usable(client, make_user):
    make_user(email="refresh-rotation@example.com")
    original_refresh = client.cookies.get("refresh_token")
    assert original_refresh
    original_claims = decode_token(original_refresh)

    response = client.post(f"{AUTH}/refresh")
    assert response.status_code == 200
    new_access = response.json()["access_token"]
    new_refresh = client.cookies.get("refresh_token")
    new_access_claims = decode_token(new_access)
    new_refresh_claims = decode_token(new_refresh)

    assert new_access
    assert new_refresh
    assert new_access_claims["sid"] == new_refresh_claims["sid"] == original_claims["sid"]
    assert new_access_claims["sg"] == new_refresh_claims["sg"] == original_claims["sg"] + 1
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 200
    assert "refresh_token=" in "\n".join(response.headers.get_list("set-cookie"))

    # Rotation consumes the old refresh credential.
    _refresh_cookie(client, original_refresh)
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_refresh_rotation_is_isolated_per_login(client, make_user):
    user = make_user(email="refresh-session-isolation@example.com")
    first_refresh = client.cookies.get("refresh_token")
    client.post(
        f"{AUTH}/login",
        data={"username": user["email"], "password": user["password"]},
    )
    second_refresh = client.cookies.get("refresh_token")

    client.cookies.clear()
    _refresh_cookie(client, first_refresh)
    assert client.post(
        f"{AUTH}/refresh",
        headers={"X-Refresh-Request-ID": "11111111-1111-1111-1111-111111111111"},
    ).status_code == 200

    _refresh_cookie(client, second_refresh)
    assert client.post(
        f"{AUTH}/refresh",
        headers={"X-Refresh-Request-ID": "22222222-2222-2222-2222-222222222222"},
    ).status_code == 200


def test_refresh_retries_the_same_operation_after_a_lost_response(client, make_user):
    make_user(email="refresh-retry@example.com")
    original_refresh = client.cookies.get("refresh_token")
    request_id = "33333333-3333-3333-3333-333333333333"

    first = client.post(f"{AUTH}/refresh", headers={"X-Refresh-Request-ID": request_id})
    assert client.cookies.get("refresh_token")
    assert first.status_code == 200

    _refresh_cookie(client, original_refresh)
    retry = client.post(f"{AUTH}/refresh", headers={"X-Refresh-Request-ID": request_id})
    assert retry.status_code == 200
    first_claims = decode_token(first.json()["access_token"])
    retry_claims = decode_token(retry.json()["access_token"])
    assert retry_claims["sid"] == first_claims["sid"]
    assert retry_claims["sg"] == first_claims["sg"]


def test_login_normalizes_email_and_returns_no_session_on_bad_password(client):
    registered = client.post(
        f"{AUTH}/register",
        json={"email": "Mixed-Case@example.com", "password": "securepassword"},
    )
    assert registered.status_code == 201
    client.cookies.clear()

    bad = client.post(
        f"{AUTH}/login",
        data={"username": " MIXED-CASE@EXAMPLE.COM ", "password": "wrong-password"},
    )
    assert bad.status_code == 401
    assert client.cookies.get("session_token") is None
    assert client.cookies.get("refresh_token") is None

    good = client.post(
        f"{AUTH}/login",
        data={"username": " MIXED-CASE@EXAMPLE.COM ", "password": "securepassword"},
    )
    assert good.status_code == 200


def test_inactive_user_cannot_use_existing_access_or_refresh_tokens(
    client, make_user, db_session
):
    user = make_user(email="inactive-token@example.com")
    access = user["headers"]["Authorization"]
    refresh = client.cookies.get("refresh_token")
    record = db_session.query(User).filter(User.id == uuid.UUID(user["id"])).one()
    record.is_active = False
    db_session.commit()

    assert client.get(f"{AUTH}/me", headers={"Authorization": access}).status_code == 400
    _refresh_cookie(client, refresh)
    assert client.post(f"{AUTH}/refresh").status_code == 401
    assert (
        client.get(
            f"{AUTH}/verify",
            headers={"Cookie": f"session_token={access.split(' ', 1)[1]}"},
        ).status_code
        == 401
    )


def test_cookie_attributes_and_paths_separate_refresh_and_access_tokens(client, make_user):
    make_user(email="cookie-attributes@example.com")
    response = client.post(
        f"{AUTH}/login",
        data={"username": "cookie-attributes@example.com", "password": "securepassword"},
    )
    cookies = {}
    for header in response.headers.get_list("set-cookie"):
        name, attributes = header.split(";", 1)
        cookie_name = name.split("=", 1)[0]
        cookies[cookie_name] = attributes
    assert "refresh_token" in cookies
    assert "session_token" in cookies
    assert "HttpOnly" in cookies["refresh_token"]
    assert "HttpOnly" in cookies["session_token"]
    assert "SameSite=lax" in cookies["refresh_token"]
    assert "SameSite=lax" in cookies["session_token"]
    assert f"Path={AUTH}" in cookies["refresh_token"]
    assert "Path=/" in cookies["session_token"]
    assert f"Path={AUTH}" not in cookies["session_token"]
    assert "Path=/;" not in cookies["refresh_token"]


def test_logout_revokes_tokens_even_when_replayed_after_cookie_clear(client, make_user):
    user = make_user(email="logout-replay@example.com")
    access = user["headers"]["Authorization"].split(" ", 1)[1]
    refresh = client.cookies.get("refresh_token")
    assert refresh

    assert client.post(f"{AUTH}/logout").status_code == 200
    client.cookies.clear()
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
    _refresh_cookie(client, refresh)
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_token_claim_helpers_reject_missing_or_mismatched_session_generation(client, make_user):
    user = make_user(email="claim-helper@example.com")
    current = _access_token(user["id"], token_version=0)
    missing_version = jwt.encode(
        {
            "sub": user["id"],
            "type": "access",
            "exp": datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(minutes=5),
        },
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    mismatched = _access_token(user["id"], token_version=99)

    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {current}"}).status_code == 200
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {missing_version}"}).status_code == 401
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {mismatched}"}).status_code == 401
