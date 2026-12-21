# Copyright 2017-present, The Visdom Authors
import hashlib
import uuid
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, event, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base
from app.dependencies import resolve_active_api_key
from app.models import APIKey, User, utcnow
from app.services import webhook_delivery as delivery_service

KEYS = "/api/v1/keys"
KEY_CHECK = "/api/v1/auth/key-check"
WORKSPACES = "/api/v1/workspaces"


def test_scope_payload_validation(client, make_user, make_workspace):
    user = make_user()
    workspace = make_workspace(user)

    no_ids = client.post(
        KEYS, json={"name": "bad", "scope": "workspace", "workspace_ids": []}, headers=user["headers"]
    )
    assert no_ids.status_code == 422

    org_with_ids = client.post(
        KEYS,
        json={"name": "bad", "scope": "org", "workspace_ids": [workspace["id"]]},
        headers=user["headers"],
    )
    assert org_with_ids.status_code == 422


def test_workspace_scoped_key_enforcement(client, make_user, make_workspace):
    user = make_user()
    bound_ws = make_workspace(user)
    other_ws = make_workspace(user)

    created = client.post(
        KEYS,
        json={"name": "scoped", "scope": "workspace", "workspace_ids": [bound_ws["id"]]},
        headers=user["headers"],
    )
    assert created.status_code == 201
    data = created.json()
    assert data["scope"] == "workspace"
    assert [ws["id"] for ws in data["workspaces"]] == [bound_ws["id"]]
    raw_key = data["raw_key"]

    plain = client.get(KEY_CHECK, headers={"X-API-KEY": raw_key})
    assert plain.status_code == 200
    assert plain.json()["scope"] == "workspace"

    granted = client.get(
        KEY_CHECK, params={"workspace_id": bound_ws["id"]}, headers={"X-API-KEY": raw_key}
    )
    assert granted.status_code == 200
    assert granted.json()["workspace_access"] == "granted"
    assert granted.json()["workspace_id"] == bound_ws["id"]

    unbound = client.get(
        KEY_CHECK, params={"workspace_id": other_ws["id"]}, headers={"X-API-KEY": raw_key}
    )
    assert unbound.status_code == 403
    assert unbound.json()["detail"] == "This API key is not scoped to this workspace."

    unknown = client.get(
        KEY_CHECK, params={"workspace_id": str(uuid.uuid4())}, headers={"X-API-KEY": raw_key}
    )
    assert unknown.status_code == 403
    assert unknown.json()["detail"] == "This API key's owner is not a member of this workspace."


def test_workspace_key_requires_active_membership(client, make_user, make_workspace):
    owner = make_user()
    stranger = make_user()
    workspace = make_workspace(owner)

    as_stranger = client.post(
        KEYS,
        json={"name": "sneaky", "scope": "workspace", "workspace_ids": [workspace["id"]]},
        headers=stranger["headers"],
    )
    assert as_stranger.status_code == 403

    client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": stranger["email"], "role": "member"},
        headers=owner["headers"],
    )
    while_pending = client.post(
        KEYS,
        json={"name": "still-sneaky", "scope": "workspace", "workspace_ids": [workspace["id"]]},
        headers=stranger["headers"],
    )
    assert while_pending.status_code == 403


def test_org_key_follows_membership(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    created = client.post(KEYS, json={"name": "org-key"}, headers=member["headers"])
    assert created.status_code == 201
    assert created.json()["scope"] == "org"
    raw_key = created.json()["raw_key"]

    granted = client.get(
        KEY_CHECK, params={"workspace_id": workspace["id"]}, headers={"X-API-KEY": raw_key}
    )
    assert granted.status_code == 200
    assert granted.json()["workspace_access"] == "granted"

    removed = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}", headers=owner["headers"]
    )
    assert removed.status_code == 204

    rejected = client.get(
        KEY_CHECK, params={"workspace_id": workspace["id"]}, headers={"X-API-KEY": raw_key}
    )
    assert rejected.status_code == 403

    still_valid = client.get(KEY_CHECK, headers={"X-API-KEY": raw_key})
    assert still_valid.status_code == 200


def test_expired_key_rejected(client, make_user):
    user = make_user(tier="enterprise")

    expired = client.post(
        KEYS, json={"name": "expired", "expires_at": "2020-01-01T00:00:00Z"}, headers=user["headers"]
    ).json()
    naive_expired = client.post(
        KEYS, json={"name": "naive-expired", "expires_at": "2020-01-01T00:00:00"}, headers=user["headers"]
    ).json()
    fresh = client.post(
        KEYS, json={"name": "fresh", "expires_at": "2099-01-01T00:00:00Z"}, headers=user["headers"]
    ).json()

    for key in (expired, naive_expired):
        response = client.get(KEY_CHECK, headers={"X-API-KEY": key["raw_key"]})
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid, expired, or inactive API key."

    ok = client.get(KEY_CHECK, headers={"X-API-KEY": fresh["raw_key"]})
    assert ok.status_code == 200


def test_key_use_is_recorded_then_throttled(client, make_user):
    user = make_user()
    created = client.post(KEYS, json={"name": "stamped"}, headers=user["headers"]).json()

    def last_used():
        listed = client.get(KEYS, headers=user["headers"]).json()
        return next(key["last_used_at"] for key in listed if key["id"] == created["id"])

    assert last_used() is None

    assert client.get(KEY_CHECK, headers={"X-API-KEY": created["raw_key"]}).status_code == 200
    first = last_used()
    assert first is not None

    # A second use inside the throttle window must not write again, otherwise every
    # request on the read path costs a commit.
    assert client.get(KEY_CHECK, headers={"X-API-KEY": created["raw_key"]}).status_code == 200
    assert last_used() == first


def test_a_rejected_key_is_not_stamped(client, make_user):
    user = make_user()
    expired = client.post(
        KEYS, json={"name": "expired", "expires_at": "2020-01-01T00:00:00Z"}, headers=user["headers"]
    ).json()

    assert client.get(KEY_CHECK, headers={"X-API-KEY": expired["raw_key"]}).status_code == 401

    listed = client.get(KEYS, headers=user["headers"]).json()
    assert next(key["last_used_at"] for key in listed if key["id"] == expired["id"]) is None


@pytest.fixture
def stored_key(tmp_path):
    """Give the grant and staff changes independent, committed transactions."""
    engine = create_engine(f"sqlite:///{tmp_path / 'keys.db'}")
    Base.metadata.create_all(engine)
    raw_key = "local-test-key"
    with Session(engine) as db:
        owner = User(email="owner@example.com", username="owner", password_hash="unused")
        key = APIKey(name="key", prefix="local", hashed_key=hashlib.sha256(raw_key.encode()).hexdigest(), owner=owner)
        db.add(key)
        db.commit()
        yield db, key, raw_key
    engine.dispose()


def test_the_grant_rechecks_the_key_after_the_usage_commit(stored_key):
    """Staff may disable a key between the stamp's commit and the final grant."""
    db, key, raw_key = stored_key
    key_id = key.id

    def disable_after_stamp(session):
        with session.get_bind().begin() as connection:
            connection.execute(update(APIKey).where(APIKey.id == key_id).values(is_active=False))

    event.listen(db, "after_commit", disable_after_stamp, once=True)
    assert resolve_active_api_key(db, raw_key) is None


@pytest.mark.parametrize(
    ("used_ago", "notice_ago", "allowed"),
    [
        (timedelta(days=5), None, True),
        (timedelta(days=91), None, False),
        (timedelta(days=91), timedelta(days=2), False),
        (timedelta(seconds=30), timedelta(seconds=10), False),
    ],
)
def test_a_failed_stamp_requires_a_durable_use_that_covers_the_notice(
    stored_key, monkeypatch, used_ago, notice_ago, allowed,
):
    db, key, raw_key = stored_key
    now = utcnow()
    key.last_used_at = now - used_ago
    if notice_ago:
        key.owner_notified_at = now - notice_ago
        key.revoke_after = now + timedelta(days=28)
    db.commit()
    stored_use, stored_notice = key.last_used_at, key.owner_notified_at
    attempts = []

    def fail_stamp():
        attempts.append(True)
        raise SQLAlchemyError("usage write unavailable")

    monkeypatch.setattr(db, "commit", fail_stamp)
    assert (resolve_active_api_key(db, raw_key) is not None) is allowed
    assert attempts == [True]
    db.refresh(key)
    assert (key.last_used_at, key.owner_notified_at) == (stored_use, stored_notice)


def test_a_successful_use_clears_a_notice_inside_the_throttle_window(stored_key):
    db, key, raw_key = stored_key
    now = utcnow()
    key.last_used_at = now - timedelta(seconds=20)
    key.owner_notified_at = now - timedelta(seconds=10)
    key.revoke_after = now + timedelta(days=30)
    db.commit()
    previous = key.last_used_at

    assert resolve_active_api_key(db, raw_key) is not None
    with Session(db.get_bind()) as reader:
        saved = reader.get(APIKey, key.id)
        assert saved.last_used_at > previous
        assert saved.owner_notified_at is None
        assert saved.revoke_after is None


def test_the_proxy_gate_and_workspace_resolver_both_recheck_recent_keys(client, db_session, make_user, make_workspace):
    owner = make_user()
    workspace = make_workspace(owner)
    created = client.post(KEYS, json={"name": "workspace-key"}, headers=owner["headers"]).json()
    headers = {"X-API-KEY": created["raw_key"]}
    client.cookies.clear()

    def gate():
        return client.get("/api/v1/auth/verify", headers=headers)

    def resolve():
        return client.post("/api/v1/visdom/resolve", headers=headers, json={"workspace_slug": workspace["slug"]})

    assert gate().status_code == resolve().status_code == 200
    key = db_session.get(APIKey, uuid.UUID(created["id"]))
    key.is_active = False
    db_session.commit()
    assert gate().status_code == resolve().status_code == 401


def test_revoking_one_key_does_not_revoke_another(client, make_user):
    """Revoking one API key must not affect other keys owned by the same user."""
    user = make_user(email="revoke-isolation@example.com")

    first = client.post(
        KEYS,
        json={"name": "first-key"},
        headers=user["headers"],
    )
    second = client.post(
        KEYS,
        json={"name": "second-key"},
        headers=user["headers"],
    )

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    first_data = first.json()
    second_data = second.json()

    revoked = client.delete(
        f"{KEYS}/{first_data['id']}",
        headers=user["headers"],
    )
    assert revoked.status_code == 204

    first_check = client.get(
        KEY_CHECK,
        headers={"X-API-KEY": first_data["raw_key"]},
    )
    second_check = client.get(
        KEY_CHECK,
        headers={"X-API-KEY": second_data["raw_key"]},
    )

    assert first_check.status_code == 401
    assert second_check.status_code == 200


def test_user_cannot_revoke_another_users_api_key(client, make_user):
    """A user must not be able to revoke an API key belonging to another user."""
    owner = make_user(email="key-owner@example.com")
    attacker = make_user(email="key-attacker@example.com")

    created = client.post(
        KEYS,
        json={"name": "owner-key"},
        headers=owner["headers"],
    )
    assert created.status_code == 201, created.text

    key_data = created.json()

    revoke = client.delete(
        f"{KEYS}/{key_data['id']}",
        headers=attacker["headers"],
    )

    assert revoke.status_code == 404
    assert revoke.json()["detail"] == "API Key not found or does not belong to you."

    check = client.get(
        KEY_CHECK,
        headers={"X-API-KEY": key_data["raw_key"]},
    )
    assert check.status_code == 200

@pytest.fixture
def delivery_environment(monkeypatch):
    monkeypatch.setattr(
        settings,
        "WEBHOOK_ENCRYPTION_KEY",
        Fernet.generate_key().decode(),
    )
    monkeypatch.setattr(
        delivery_service,
        "resolve_webhook_url",
        lambda url: (
            "example.com",
            443,
            ["93.184.216.34"],
        ),
    )
def test_revoking_api_key_enqueues_workspace_webhook(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
):
    from uuid import UUID

    from app.models import WebhookDelivery

    owner = make_user()
    workspace = make_workspace(owner)

    endpoint_response = client.post(
        f"{WORKSPACES}/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["api_key.revoked"],
        },
        headers=owner["headers"],
    )
    assert endpoint_response.status_code == 201, endpoint_response.text

    key_response = client.post(
        KEYS,
        json={
            "name": "webhook-test-key",
            "scope": "workspace",
            "workspace_ids": [workspace["id"]],
        },
        headers=owner["headers"],
    )
    assert key_response.status_code == 201, key_response.text

    key_id = key_response.json()["id"]

    revoked = client.delete(
        f"{KEYS}/{key_id}",
        headers=owner["headers"],
    )
    assert revoked.status_code == 204

    delivery = (
        db_session.query(WebhookDelivery)
        .filter_by(
            endpoint_id=UUID(endpoint_response.json()["id"]),
            event_type="api_key.revoked",
        )
        .first()
    )

    assert delivery is not None
    assert delivery.status == "pending"
    assert delivery.payload["workspace_id"] == workspace["id"]
    assert delivery.payload["api_key_id"] == key_id
    assert delivery.payload["key_name"] == "webhook-test-key"
