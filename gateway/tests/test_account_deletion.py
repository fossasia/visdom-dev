# Copyright 2017-present, The Visdom Authors
import datetime
import uuid

from sqlalchemy.orm import Session

from app import account_deletion
from app.models import AdminAction, APIKey, Membership, User, Workspace, utcnow

AUTH = "/api/v1/auth"
WORKSPACES = "/api/v1/workspaces"


def _preview(client, user):
    response = client.get(f"{AUTH}/me/deletion", headers=user["headers"])
    assert response.status_code == 200, response.text
    return response.json()


def _request(client, user, password=None):
    return client.post(
        f"{AUTH}/me/deletion",
        json={"password": password or user["password"]},
        headers=user["headers"],
    )


def _login(client, user):
    return client.post(f"{AUTH}/login", data={"username": user["email"], "password": user["password"]})


def _record(db_session, user):
    db_session.expire_all()
    return db_session.query(User).filter(User.id == uuid.UUID(user["id"])).first()


def _age(db_session, user, days):
    record = _record(db_session, user)
    record.deletion_requested_at = utcnow() - datetime.timedelta(days=days)
    db_session.commit()


def _make_key(client, user):
    created = client.post("/api/v1/keys", json={"name": "k"}, headers=user["headers"])
    assert created.status_code == 201, created.text
    return created.json()["raw_key"]


def test_preview_lists_what_goes_with_the_account(client, make_user, make_workspace, add_member):
    user = make_user()
    other = make_user()
    alone = make_workspace(user, name="Alone")
    theirs = make_workspace(other)
    add_member(other, theirs, user)

    preview = _preview(client, user)
    assert preview["grace_days"] == account_deletion.GRACE_DAYS
    assert preview["blockers"] == []
    assert [ws["id"] for ws in preview["leaving_with"]] == [alone["id"]]


def test_standing_batches_other_active_membership_queries(make_user, db_session, monkeypatch):
    from sqlalchemy import event

    user = make_user()
    other = make_user()
    account = _record(db_session, user)
    other_account = _record(db_session, other)

    owned_team = Workspace(
        name="A owned team",
        slug=f"standing-{uuid.uuid4().hex}",
        created_by=account.id,
    )
    only_admin = Workspace(
        name="B only admin",
        slug=f"standing-{uuid.uuid4().hex}",
        created_by=other_account.id,
    )
    alone = Workspace(
        name="C alone",
        slug=f"standing-{uuid.uuid4().hex}",
        created_by=other_account.id,
    )
    shared_member = Workspace(
        name="D shared member",
        slug=f"standing-{uuid.uuid4().hex}",
        created_by=other_account.id,
    )
    db_session.add_all([owned_team, only_admin, alone, shared_member])
    db_session.flush()
    db_session.add_all(
        [
            Membership(user_id=account.id, workspace_id=owned_team.id, role="admin", status="active"),
            Membership(user_id=other_account.id, workspace_id=owned_team.id, role="member", status="active"),
            Membership(user_id=account.id, workspace_id=only_admin.id, role="admin", status="active"),
            Membership(user_id=other_account.id, workspace_id=only_admin.id, role="member", status="active"),
            Membership(user_id=account.id, workspace_id=alone.id, role="member", status="active"),
            Membership(user_id=account.id, workspace_id=shared_member.id, role="member", status="active"),
            Membership(user_id=other_account.id, workspace_id=shared_member.id, role="admin", status="active"),
        ]
    )
    db_session.commit()

    statements = []
    engine = db_session.get_bind()

    def capture_other_members(_connection, _cursor, statement, _parameters, _context, _executemany):
        lowered = statement.lower()
        if lowered.lstrip().startswith("select") and "memberships.user_id !=" in lowered:
            statements.append(lowered)

    event.listen(engine, "before_cursor_execute", capture_other_members)
    try:
        result = account_deletion.standing(db_session, account)
    finally:
        event.remove(engine, "before_cursor_execute", capture_other_members)

    assert [(workspace.id, reason) for workspace, reason in result["blockers"]] == [
        (owned_team.id, "you own it. Make another member the owner from the Members tab."),
        (only_admin.id, "you are its only admin. Make another member an admin from the Members tab."),
    ]
    assert [workspace.id for workspace in result["leaving_with"]] == [alone.id]
    assert len(statements) == 1
    assert "memberships.workspace_id in" in statements[0]
    assert "group by memberships.workspace_id" in statements[0]

    monkeypatch.setattr(account_deletion, "_WORKSPACE_BATCH_SIZE", 2)
    statements.clear()
    event.listen(engine, "before_cursor_execute", capture_other_members)
    try:
        chunked_result = account_deletion.standing(db_session, account)
    finally:
        event.remove(engine, "before_cursor_execute", capture_other_members)

    assert [(workspace.id, reason) for workspace, reason in chunked_result["blockers"]] == [
        (owned_team.id, "you own it. Make another member the owner from the Members tab."),
        (only_admin.id, "you are its only admin. Make another member an admin from the Members tab."),
    ]
    assert [workspace.id for workspace in chunked_result["leaving_with"]] == [alone.id]
    assert len(statements) == 2
    assert all("memberships.workspace_id in" in statement for statement in statements)
    assert all("group by memberships.workspace_id" in statement for statement in statements)

    empty_user = make_user()
    assert account_deletion.standing(db_session, _record(db_session, empty_user)) == {
        "blockers": [],
        "leaving_with": [],
    }


def test_an_owner_with_a_team_must_hand_over_first(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner, name="Team")
    add_member(owner, workspace, member)

    preview = _preview(client, owner)
    assert [ws["id"] for ws in preview["blockers"]] == [workspace["id"]]
    assert "owner" in preview["blockers"][0]["reason"]

    refused = _request(client, owner)
    assert refused.status_code == 409
    assert "Team" in refused.json()["detail"]


def test_the_only_admin_must_make_another_admin_first(client, make_user, make_workspace, add_member):
    owner = make_user()
    admin = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, admin, role="admin")
    add_member(owner, workspace, member)
    left = client.delete(f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}", headers=owner["headers"])
    assert left.status_code == 204

    preview = _preview(client, admin)
    assert [ws["id"] for ws in preview["blockers"]] == [workspace["id"]]
    assert "admin" in preview["blockers"][0]["reason"]
    assert _preview(client, member)["blockers"] == []


def test_a_wrong_password_changes_nothing(client, make_user, db_session):
    user = make_user()
    refused = _request(client, user, password="not-the-password")
    assert refused.status_code == 400
    assert _record(db_session, user).deletion_requested_at is None


def test_a_request_closes_sessions_and_keys(client, make_user, db_session):
    user = make_user()
    raw_key = _make_key(client, user)

    scheduled = _request(client, user)
    assert scheduled.status_code == 202, scheduled.text
    assert scheduled.json()["delete_after"]
    assert _record(db_session, user).deletion_requested_at is not None

    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 401
    assert client.get(f"{AUTH}/key-check", headers={"X-API-KEY": raw_key}).status_code == 401


def test_signing_in_cancels_the_request(client, make_user, db_session):
    user = make_user()
    raw_key = _make_key(client, user)
    assert _request(client, user).status_code == 202

    signed_in = _login(client, user)
    assert signed_in.status_code == 200
    assert signed_in.json()["deletion_cancelled"] is True
    assert _record(db_session, user).deletion_requested_at is None
    assert client.get(f"{AUTH}/key-check", headers={"X-API-KEY": raw_key}).status_code == 200

    again = _login(client, user)
    assert again.json()["deletion_cancelled"] is False


def test_nothing_is_removed_before_the_deadline(client, make_user, make_workspace, db_session):
    user = make_user()
    make_workspace(user)
    assert _request(client, user).status_code == 202
    _age(db_session, user, account_deletion.GRACE_DAYS - 1)

    assert account_deletion.erase_due(db_session) == 0
    assert _record(db_session, user) is not None


def test_after_the_deadline_the_account_and_its_lone_workspaces_go(
    client, make_user, make_workspace, add_member, db_session
):
    user = make_user()
    other = make_user()
    alone = make_workspace(user)
    shared = make_workspace(other)
    add_member(other, shared, user)
    _make_key(client, user)
    assert _request(client, user).status_code == 202
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)

    assert account_deletion.erase_due(db_session) == 1

    db_session.expire_all()
    assert _record(db_session, user) is None
    assert db_session.query(Workspace).filter(Workspace.id == uuid.UUID(alone["id"])).first() is None
    assert db_session.query(Workspace).filter(Workspace.id == uuid.UUID(shared["id"])).first() is not None
    assert db_session.query(APIKey).filter(APIKey.user_id == uuid.UUID(user["id"])).count() == 0

    trail = db_session.query(AdminAction).filter(AdminAction.row_id == user["id"]).one()
    assert trail.action == "delete"
    assert trail.changes["workspaces_removed"] == [alone["slug"]]
    assert trail.changes["username"] == user["username"]

    members = client.get(f"{WORKSPACES}/{shared['id']}/members", headers=other["headers"]).json()
    assert [m["user_id"] for m in members] == [other["id"]]


def test_a_workspace_they_had_left_passes_to_an_admin(
    client, make_user, make_workspace, add_member, db_session
):
    owner = make_user()
    admin = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, admin, role="admin")
    left = client.delete(f"{WORKSPACES}/{workspace['id']}/members/{owner['id']}", headers=owner["headers"])
    assert left.status_code == 204

    assert _request(client, owner).status_code == 202
    _age(db_session, owner, account_deletion.GRACE_DAYS + 1)
    assert account_deletion.erase_due(db_session) == 1

    db_session.expire_all()
    row = db_session.query(Workspace).filter(Workspace.id == uuid.UUID(workspace["id"])).first()
    assert row.created_by == uuid.UUID(admin["id"])


def test_a_blocker_that_appears_later_stops_the_removal(client, make_user, make_workspace, db_session):
    user = make_user()
    other = make_user()
    workspace = make_workspace(user)
    assert _request(client, user).status_code == 202

    db_session.add(
        Membership(
            user_id=uuid.UUID(other["id"]),
            workspace_id=uuid.UUID(workspace["id"]),
            role="member",
        )
    )
    db_session.commit()
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)

    assert account_deletion.erase_due(db_session) == 0
    assert _record(db_session, user) is not None


def test_after_the_deadline_signing_in_is_refused_and_the_request_stands(
    client, make_user, make_workspace, db_session
):
    user = make_user()
    make_workspace(user)
    assert _request(client, user).status_code == 202
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)

    response = _login(client, user)

    assert response.status_code == 403
    assert _record(db_session, user).deletion_requested_at is not None


def test_a_refused_removal_does_not_hold_the_account_row(client, make_user, make_workspace, db_session):
    user = make_user()
    other = make_user()
    workspace = make_workspace(user)
    assert _request(client, user).status_code == 202
    db_session.add(
        Membership(
            user_id=uuid.UUID(other["id"]),
            workspace_id=uuid.UUID(workspace["id"]),
            role="member",
        )
    )
    db_session.commit()
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)

    assert account_deletion.erase(db_session, uuid.UUID(user["id"])) is None
    assert not db_session.in_transaction()


def test_due_accounts_are_removed_without_the_lock_on_a_database_that_has_none(
    client, make_user, db_session, monkeypatch
):
    user = make_user()
    assert _request(client, user).status_code == 202
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)
    monkeypatch.setattr(account_deletion, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "close", lambda: None)

    assert account_deletion.erase_once() == 1


def test_time_in_staff_trash_pauses_a_pending_deletion(
    client, make_user, make_workspace, db_session, monkeypatch
):
    user = make_user()
    workspace = make_workspace(user)
    user_id = uuid.UUID(user["id"])
    requested = utcnow()
    day = datetime.timedelta(days=1)
    monkeypatch.setattr(account_deletion, "utcnow", lambda: requested)
    monkeypatch.setattr(account_deletion.activity, "evict_workspace", lambda *args: None)
    assert _request(client, user).status_code == 202

    monkeypatch.setattr(account_deletion, "utcnow", lambda: requested + 10 * day)
    assert account_deletion.trash(db_session, user_id, "staff") == user["email"]
    later = requested + (account_deletion.GRACE_DAYS + 20) * day
    monkeypatch.setattr(account_deletion, "utcnow", lambda: later)
    assert user_id not in account_deletion.due_ids(db_session)
    assert account_deletion.erase(db_session, user_id) is None
    assert db_session.get(Workspace, uuid.UUID(workspace["id"])) is not None

    assert account_deletion.restore(db_session, user_id) == user["email"]
    deadline = account_deletion.delete_after(_record(db_session, user))
    assert deadline == later + (account_deletion.GRACE_DAYS - 10) * day
    assert account_deletion.erase_due(db_session) == 0
    assert _login(client, user).json()["deletion_cancelled"] is True


def test_trashing_an_already_due_account_prevents_a_selected_erase(
    client, make_user, make_workspace, db_session, monkeypatch
):
    user = make_user()
    workspace = make_workspace(user)
    assert _request(client, user).status_code == 202
    _age(db_session, user, account_deletion.GRACE_DAYS + 1)
    [selected] = account_deletion.due_ids(db_session)
    monkeypatch.setattr(account_deletion.activity, "evict_workspace", lambda *args: None)

    assert account_deletion.trash(db_session, selected, "staff") == user["email"]
    assert account_deletion.erase(db_session, selected) is None
    assert account_deletion.erase_due(db_session) == 0
    assert db_session.get(Workspace, uuid.UUID(workspace["id"])) is not None

    # Files may already be gone if the account was due before it went to the trash.
    assert account_deletion.restore(db_session, selected) == user["email"]
    assert _login(client, user).status_code == 403
    assert selected in account_deletion.due_ids(db_session)


def test_restoring_does_not_lift_an_existing_suspension(client, make_user, db_session):
    user = make_user()
    record = _record(db_session, user)
    user_id = record.id
    record.is_active = False
    db_session.commit()
    assert account_deletion.trash(db_session, user_id, "staff") == user["email"]

    assert account_deletion.restore(db_session, user_id) == user["email"]
    assert _record(db_session, user).is_active is False
    assert _login(client, user).status_code == 400


def test_restoring_an_older_trash_entry_keeps_the_account_suspended(make_user, db_session):
    user = make_user()
    record = _record(db_session, user)
    user_id = record.id
    record.is_active = False
    record.trashed_at = utcnow()
    db_session.commit()

    assert account_deletion.restore(db_session, user_id) == user["email"]
    assert _record(db_session, user).is_active is False


def test_a_request_from_before_trash_and_restore_cannot_start_deletion(make_user, db_session):
    user = make_user()
    record = _record(db_session, user)
    with Session(db_session.get_bind()) as staff:
        account_deletion.trash(staff, record.id, "staff")
        account_deletion.restore(staff, record.id)

    assert account_deletion.request(db_session, record) is None
    assert _record(db_session, user).deletion_requested_at is None
