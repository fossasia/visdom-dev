# Copyright 2017-present, The Visdom Authors
import uuid

WORKSPACES = "/api/v1/workspaces"


def test_direct_invite_and_accept_flow(client, make_user, make_workspace):
    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    invited = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": invitee["email"].upper(), "role": "member"},
        headers=owner["headers"],
    )
    assert invited.status_code == 201
    assert invited.json()["user_id"] == invitee["id"]
    assert invited.json()["status"] == "pending_acceptance"

    assert client.get(WORKSPACES, headers=invitee["headers"]).json() == []

    pending = client.get(f"{WORKSPACES}/invites/pending", headers=invitee["headers"])
    assert pending.status_code == 200
    assert len(pending.json()) == 1
    assert pending.json()[0]["workspace"]["id"] == workspace["id"]
    assert pending.json()[0]["role"] == "member"

    accepted = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/me/accept", headers=invitee["headers"]
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "active"

    workspaces = client.get(WORKSPACES, headers=invitee["headers"]).json()
    assert [ws["id"] for ws in workspaces] == [workspace["id"]]
    assert workspaces[0]["role"] == "member"
    assert client.get(f"{WORKSPACES}/invites/pending", headers=invitee["headers"]).json() == []

    re_accept = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/me/accept", headers=invitee["headers"]
    )
    assert re_accept.status_code == 400


def test_invite_requires_admin(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    outsider = make_user()
    someone = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    as_member = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": someone["email"], "role": "member"},
        headers=member["headers"],
    )
    assert as_member.status_code == 403

    as_outsider = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": someone["email"], "role": "member"},
        headers=outsider["headers"],
    )
    assert as_outsider.status_code == 404


def test_invite_duplicate_member(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    duplicate = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": member["email"], "role": "viewer"},
        headers=owner["headers"],
    )
    assert duplicate.status_code == 400


def test_invitee_can_decline_invite(client, make_user, make_workspace):
    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": invitee["email"], "role": "member"},
        headers=owner["headers"],
    )

    declined = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{invitee['id']}", headers=invitee["headers"]
    )
    assert declined.status_code == 204
    assert client.get(f"{WORKSPACES}/invites/pending", headers=invitee["headers"]).json() == []

    members = client.get(f"{WORKSPACES}/{workspace['id']}/members", headers=owner["headers"]).json()
    assert [m["user_id"] for m in members] == [owner["id"]]

    re_invited = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": invitee["email"], "role": "member"},
        headers=owner["headers"],
    )
    assert re_invited.status_code == 201


def test_approve_endpoint_rejects_direct_invites(client, make_user, make_workspace):
    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": invitee["email"], "role": "member"},
        headers=owner["headers"],
    )

    approved = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/{invitee['id']}/approve",
        headers=owner["headers"],
    )
    assert approved.status_code == 400


def test_approval_returns_not_found_if_removal_wins_workspace_lock(
    client, make_user, make_workspace, db_session, monkeypatch
):
    from sqlalchemy.orm import Query

    from app.models import Membership, Workspace
    from app.routers import workspaces as workspace_router

    owner = make_user()
    requester = make_user()
    workspace = make_workspace(owner)
    workspace_id = uuid.UUID(workspace["id"])
    requester_id = uuid.UUID(requester["id"])
    db_session.add(
        Membership(
            user_id=requester_id,
            workspace_id=workspace_id,
            role="member",
            status="pending_approval",
        )
    )
    db_session.commit()

    original_with_for_update = Query.with_for_update
    original_hold_account = workspace_router.hold_account
    removal_completed = False
    lock_order = []

    def track_owner_lock(db, user):
        lock_order.append("owner")
        return original_hold_account(db, user)

    def remove_before_workspace_lock(query, *args, **kwargs):
        nonlocal removal_completed
        if not removal_completed and query.column_descriptions[0]["entity"] is Workspace:
            lock_order.append("workspace")
            query.session.query(Membership).filter_by(
                user_id=requester_id, workspace_id=workspace_id
            ).delete(synchronize_session=False)
            query.session.commit()
            removal_completed = True
        return original_with_for_update(query, *args, **kwargs)

    monkeypatch.setattr(workspace_router, "hold_account", track_owner_lock)
    monkeypatch.setattr(Query, "with_for_update", remove_before_workspace_lock)
    approved = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/{requester['id']}/approve",
        headers=owner["headers"],
    )

    assert removal_completed
    assert lock_order == ["workspace", "owner"]
    assert approved.status_code == 404
    assert approved.json()["detail"] == "Request not found in this workspace."


def test_approval_rechecks_admin_access_after_lock(
    client, make_user, make_workspace, add_member, db_session, monkeypatch
):
    from sqlalchemy.orm import Query

    from app.models import Membership, Workspace

    owner = make_user()
    admin = make_user()
    requester = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, admin, role="admin")
    workspace_id = uuid.UUID(workspace["id"])
    admin_id = uuid.UUID(admin["id"])
    requester_id = uuid.UUID(requester["id"])
    db_session.add(
        Membership(
            user_id=requester_id,
            workspace_id=workspace_id,
            role="member",
            status="pending_approval",
        )
    )
    db_session.commit()
    db_session.expire_on_commit = False

    original_with_for_update = Query.with_for_update
    demoted = False

    def demote_before_workspace_lock(query, *args, **kwargs):
        nonlocal demoted
        if not demoted and query.column_descriptions[0]["entity"] is Workspace:
            query.session.query(Membership).filter_by(
                user_id=admin_id, workspace_id=workspace_id
            ).update({"role": "member"}, synchronize_session=False)
            query.session.commit()
            demoted = True
        return original_with_for_update(query, *args, **kwargs)

    monkeypatch.setattr(Query, "with_for_update", demote_before_workspace_lock)
    approved = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/{requester['id']}/approve",
        headers=admin["headers"],
    )

    assert demoted
    assert approved.status_code == 403
    assert approved.json()["detail"] == "Only workspace admins can perform this action."


def test_approval_builds_response_before_commit_without_refresh(
    client, make_user, make_workspace, db_session, monkeypatch
):
    from app.models import Membership

    owner = make_user()
    requester = make_user()
    workspace = make_workspace(owner)
    workspace_id = uuid.UUID(workspace["id"])
    requester_id = uuid.UUID(requester["id"])
    db_session.add(
        Membership(
            user_id=requester_id,
            workspace_id=workspace_id,
            role="member",
            status="pending_approval",
        )
    )
    db_session.commit()

    original_commit = db_session.commit
    original_refresh = db_session.refresh
    committed = False

    def track_commit():
        nonlocal committed
        result = original_commit()
        committed = True
        return result

    def reject_refresh_after_commit(instance, *args, **kwargs):
        assert not committed, "approval must not refresh an expired membership after commit"
        return original_refresh(instance, *args, **kwargs)

    monkeypatch.setattr(db_session, "commit", track_commit)
    monkeypatch.setattr(db_session, "refresh", reject_refresh_after_commit)
    approved = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/{requester['id']}/approve",
        headers=owner["headers"],
    )

    assert approved.status_code == 200
    assert approved.json() == {
        "user_id": requester["id"],
        "email": requester["email"],
        "role": "member",
        "status": "active",
        "invite_id": None,
    }
    assert committed


def test_role_update_rules(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    second_admin = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)
    add_member(owner, workspace, second_admin, role="admin")

    promoted = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}",
        json={"role": "viewer"},
        headers=owner["headers"],
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "viewer"

    own_role = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}",
        json={"role": "member"},
        headers=owner["headers"],
    )
    assert own_role.status_code == 403
    assert own_role.json()["detail"] == "You cannot change your own role."

    as_member = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}",
        json={"role": "member"},
        headers=member["headers"],
    )
    assert as_member.status_code == 403

    owner_role = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}",
        json={"role": "member"},
        headers=second_admin["headers"],
    )
    assert owner_role.status_code == 403
    assert owner_role.json()["detail"] == "The workspace owner's role cannot be changed."

    invalid = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}",
        json={"role": "superuser"},
        headers=owner["headers"],
    )
    assert invalid.status_code == 422


def test_role_update_requires_active_membership(client, make_user, make_workspace):
    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": invitee["email"], "role": "member"},
        headers=owner["headers"],
    )

    changed = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{invitee['id']}",
        json={"role": "admin"},
        headers=owner["headers"],
    )
    assert changed.status_code == 400


def _before_workspace_lock(monkeypatch, concurrent_change):
    """Commit another request's change just before the role update takes the workspace lock."""
    from sqlalchemy.orm import Query

    from app.models import Workspace

    original_with_for_update = Query.with_for_update
    calls = []

    def change_then_lock(query, *args, **kwargs):
        if not calls and query.column_descriptions[0]["entity"] is Workspace:
            calls.append("workspace")
            concurrent_change(query.session)
            query.session.commit()
        return original_with_for_update(query, *args, **kwargs)

    monkeypatch.setattr(Query, "with_for_update", change_then_lock)
    return calls


def test_role_update_returns_not_found_if_removal_wins_workspace_lock(
    client, make_user, make_workspace, add_member, monkeypatch
):
    from app.models import Membership

    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    def remove_member(db):
        db.query(Membership).filter_by(
            user_id=uuid.UUID(member["id"]), workspace_id=uuid.UUID(workspace["id"])
        ).delete(synchronize_session=False)

    locked = _before_workspace_lock(monkeypatch, remove_member)
    changed = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}",
        json={"role": "viewer"},
        headers=owner["headers"],
    )

    assert locked == ["workspace"]
    assert changed.status_code == 404
    assert changed.json()["detail"] == "Member not found in this workspace."


def test_role_update_keeps_new_owner_admin_if_transfer_wins_workspace_lock(
    client, make_user, make_workspace, add_member, db_session, monkeypatch
):
    from app.models import Membership, Workspace

    owner = make_user()
    new_owner = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, new_owner)
    workspace_id = uuid.UUID(workspace["id"])
    new_owner_id = uuid.UUID(new_owner["id"])
    db_session.expire_on_commit = False

    def transfer_ownership(db):
        db.query(Membership).filter_by(user_id=new_owner_id, workspace_id=workspace_id).update(
            {"role": "admin"}, synchronize_session=False
        )
        db.query(Workspace).filter_by(id=workspace_id).update(
            {"created_by": new_owner_id}, synchronize_session=False
        )

    locked = _before_workspace_lock(monkeypatch, transfer_ownership)
    changed = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{new_owner['id']}",
        json={"role": "viewer"},
        headers=owner["headers"],
    )

    assert locked == ["workspace"]
    assert changed.status_code == 403
    assert changed.json()["detail"] == "The workspace owner's role cannot be changed."
    role = db_session.query(Membership.role).filter_by(user_id=new_owner_id, workspace_id=workspace_id).scalar()
    assert role == "admin"


def test_role_update_rechecks_admin_access_after_lock(
    client, make_user, make_workspace, add_member, db_session, monkeypatch
):
    from app.models import Membership

    owner = make_user()
    admin = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, admin, role="admin")
    add_member(owner, workspace, member)
    db_session.expire_on_commit = False

    def demote_admin(db):
        db.query(Membership).filter_by(
            user_id=uuid.UUID(admin["id"]), workspace_id=uuid.UUID(workspace["id"])
        ).update({"role": "member"}, synchronize_session=False)

    locked = _before_workspace_lock(monkeypatch, demote_admin)
    changed = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}",
        json={"role": "admin"},
        headers=admin["headers"],
    )

    assert locked == ["workspace"]
    assert changed.status_code == 403
    assert changed.json()["detail"] == "Only workspace admins can perform this action."


def test_role_update_succeeds_if_member_is_removed_after_commit(
    client, make_user, make_workspace, add_member, db_session, monkeypatch
):
    from app.models import Membership

    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)
    original_commit = db_session.commit

    def commit_then_remove():
        original_commit()
        db_session.query(Membership).filter_by(
            user_id=uuid.UUID(member["id"]), workspace_id=uuid.UUID(workspace["id"])
        ).delete(synchronize_session=False)
        original_commit()

    monkeypatch.setattr(db_session, "commit", commit_then_remove)
    changed = client.put(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}",
        json={"role": "viewer"},
        headers=owner["headers"],
    )

    assert changed.status_code == 200
    assert changed.json()["role"] == "viewer"


def test_remove_member_rules(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    second_admin = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)
    add_member(owner, workspace, second_admin, role="admin")

    as_member = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{second_admin['id']}", headers=member["headers"]
    )
    assert as_member.status_code == 403

    owner_kick = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}", headers=second_admin["headers"]
    )
    assert owner_kick.status_code == 403
    assert (
        owner_kick.json()["detail"]
        == "Only the workspace owner can remove themselves from the workspace."
    )

    removed = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{member['id']}", headers=owner["headers"]
    )
    assert removed.status_code == 204
    assert client.get(WORKSPACES, headers=member["headers"]).json() == []

    owner_leave = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}", headers=owner["headers"]
    )
    assert owner_leave.status_code == 204
    assert client.get(WORKSPACES, headers=owner["headers"]).json() == []
    assert [
        ws["id"] for ws in client.get(WORKSPACES, headers=second_admin["headers"]).json()
    ] == [workspace["id"]]


def test_cannot_remove_last_admin(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    blocked = client.delete(
        f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}", headers=owner["headers"]
    )
    assert blocked.status_code == 400
    assert blocked.json()["detail"] == "Cannot remove the last admin of a workspace."


def test_unregistered_email_invite_lifecycle(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)
    ghost_email = "ghost@example.com"

    invited = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": ghost_email, "role": "viewer"},
        headers=owner["headers"],
    )
    assert invited.status_code == 201
    data = invited.json()
    assert data["user_id"] is None
    assert data["invite_id"] is not None
    assert data["status"] == "pending_acceptance"
    invite_id = data["invite_id"]

    re_invited = client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": ghost_email, "role": "viewer"},
        headers=owner["headers"],
    )
    assert re_invited.status_code == 400

    as_member = client.delete(
        f"{WORKSPACES}/{workspace['id']}/invites/{invite_id}", headers=member["headers"]
    )
    assert as_member.status_code == 403

    cancelled = client.delete(
        f"{WORKSPACES}/{workspace['id']}/invites/{invite_id}", headers=owner["headers"]
    )
    assert cancelled.status_code == 204
    members = client.get(f"{WORKSPACES}/{workspace['id']}/members", headers=owner["headers"]).json()
    assert all(m["invite_id"] is None for m in members)

    client.post(
        f"{WORKSPACES}/{workspace['id']}/members",
        json={"email": ghost_email, "role": "viewer"},
        headers=owner["headers"],
    )
    ghost = make_user(email=ghost_email)

    pending = client.get(f"{WORKSPACES}/invites/pending", headers=ghost["headers"]).json()
    assert len(pending) == 1
    assert pending[0]["workspace"]["id"] == workspace["id"]
    assert pending[0]["role"] == "viewer"

    members = client.get(f"{WORKSPACES}/{workspace['id']}/members", headers=owner["headers"]).json()
    ghost_row = next(m for m in members if m["email"] == ghost_email)
    assert ghost_row["user_id"] == ghost["id"]
    assert ghost_row["invite_id"] is None

    accepted = client.post(
        f"{WORKSPACES}/{workspace['id']}/members/me/accept", headers=ghost["headers"]
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "active"
    assert accepted.json()["role"] == "viewer"
