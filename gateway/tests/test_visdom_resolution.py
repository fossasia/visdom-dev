# Copyright 2017-present, The Visdom Authors

import uuid

from app.models import Membership, Workspace

RESOLVE_SESSION = "/api/v1/visdom/resolve-session"
RESOLVE = "/api/v1/visdom/resolve"
KEYS = "/api/v1/keys"


def _resolve(client, user, workspace_slug):
    return client.post(
        RESOLVE_SESSION,
        json={"workspace_slug": workspace_slug},
        headers=user["headers"],
    )


def _set_membership_status(db_session, user, workspace, status):
    membership = (
        db_session.query(Membership)
        .filter(
            Membership.user_id == uuid.UUID(user["id"]),
            Membership.workspace_id == uuid.UUID(workspace["id"]),
        )
        .one()
    )
    membership.status = status
    db_session.commit()


def _set_workspace_active(db_session, workspace, is_active):
    row = db_session.get(Workspace, uuid.UUID(workspace["id"]))
    row.is_active = is_active
    db_session.commit()


def test_session_resolution_returns_the_member_workspace_and_role(
    client, make_user, make_workspace
):
    user = make_user()
    workspace = make_workspace(user)

    response = _resolve(client, user, workspace["slug"])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "workspace_id": workspace["id"],
        "role": "admin",
        "allowed": True,
        "storage_full": None,
    }


def test_session_resolution_rejects_a_non_member(
    client, make_user, make_workspace
):
    owner = make_user()
    outsider = make_user()
    workspace = make_workspace(owner)

    response = _resolve(client, outsider, workspace["slug"])

    assert response.status_code == 403
    assert "active member" in response.json()["detail"].lower()


def test_session_resolution_rejects_an_unknown_slug(client, make_user):
    user = make_user()

    response = _resolve(client, user, "does-not-exist")

    assert response.status_code == 404
    assert response.json()["detail"] == "Workspace not found."


def test_session_resolution_rejects_revoked_membership(
    client, make_user, make_workspace, db_session
):
    user = make_user()
    workspace = make_workspace(user)
    _set_membership_status(db_session, user, workspace, "revoked")

    response = _resolve(client, user, workspace["slug"])

    assert response.status_code == 403
    assert "active member" in response.json()["detail"].lower()


def test_session_resolution_rejects_suspended_workspace(
    client, make_user, make_workspace, db_session
):
    user = make_user()
    workspace = make_workspace(user)
    _set_workspace_active(db_session, workspace, False)

    response = _resolve(client, user, workspace["slug"])

    assert response.status_code == 403
    assert "suspended" in response.json()["detail"].lower()


def test_session_resolution_cannot_cross_workspace_boundaries(
    client, make_user, make_workspace
):
    first_user = make_user()
    second_user = make_user()
    first_workspace = make_workspace(first_user, slug="first-tenant")
    second_workspace = make_workspace(second_user, slug="second-tenant")

    by_slug = _resolve(client, first_user, second_workspace["slug"])
    by_id = client.post(
        RESOLVE_SESSION,
        json={"workspace_id": second_workspace["id"]},
        headers=first_user["headers"],
    )
    mixed_identifiers = client.post(
        RESOLVE_SESSION,
        json={
            "workspace_slug": first_workspace["slug"],
            "workspace_id": second_workspace["id"],
        },
        headers=first_user["headers"],
    )

    assert by_slug.status_code == 403
    assert by_id.status_code == 422
    assert mixed_identifiers.status_code == 422
    assert first_workspace["id"] not in by_slug.text
    assert second_workspace["id"] not in by_slug.text


def test_api_key_cannot_resolve_workspace_after_owner_is_removed(
    client, make_user, make_workspace, add_member
):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)

    add_member(owner, workspace, member)

    created = client.post(
        KEYS,
        json={"name": "member-key"},
        headers=member["headers"],
    )
    assert created.status_code == 201, created.text

    raw_key = created.json()["raw_key"]
    payload = {"workspace_slug": workspace["slug"]}

    allowed = client.post(
        RESOLVE,
        json=payload,
        headers={"X-API-KEY": raw_key},
    )
    assert allowed.status_code == 200, allowed.text

    removed = client.delete(
        f"/api/v1/workspaces/{workspace['id']}/members/{member['id']}",
        headers=owner["headers"],
    )
    assert removed.status_code == 204

    rejected = client.post(
        RESOLVE,
        json=payload,
        headers={"X-API-KEY": raw_key},
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == (
        "This API key's owner is not a member of this workspace."
    )
