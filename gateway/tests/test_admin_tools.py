# Copyright 2017-present, The Visdom Authors
"""The staff panel's cleanup, plan, usage and account trash pages."""

import uuid

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker
from staff_accounts import create_staff, use_session
from starlette.testclient import TestClient

from app.admin import panel
from app.models import APIKey, Membership, User, Workspace, WorkspaceInvite, utcnow


@pytest.fixture
def admin_client(db_session, monkeypatch):
    """A signed-in superadmin, and a session whose writes the panel can see.

    The engine comes from the session fixture rather than by importing conftest,
    which under pytest would load a second copy of that module with its own
    in-memory database and none of the tables in it.

    Rows for these tests are written through ``staff_db`` and committed, because
    sqladmin opens its own sessions and cannot see anything still sitting in the
    fixture's transaction.
    """
    bind = db_session.get_bind()
    engine = getattr(bind, "engine", bind)
    staff_sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(panel, "SessionLocal", staff_sessions)
    monkeypatch.setattr(panel, "engine", engine)

    staff_db = staff_sessions()
    create_staff(staff_db, "staff@example.com", "superadmin")

    app = FastAPI()
    panel.mount_admin(app, secret_key="test-secret-for-the-admin-session")
    with TestClient(app) as client:
        use_session(client, staff_db, "staff@example.com")
        client.staff_db = staff_db
        client.headers["Origin"] = str(client.base_url).rstrip("/")
        yield client
    staff_db.close()


def _instances_answer(monkeypatch, workspaces, answered=True):
    from app.admin import activity

    monkeypatch.setattr(
        activity, "activity_snapshot", lambda timeout=None: {"answered": answered, "workspaces": workspaces}
    )
    monkeypatch.setattr(activity, "_cache", {"at": 0.0, "value": {"answered": False, "workspaces": {}}})


def test_the_workspace_page_reports_the_work_a_workspace_caused(admin_client, monkeypatch):
    """The counters come from the instances, so the page is asked with a known
    answer rather than a live deployment."""

    workspace = Workspace(id=uuid.uuid4(), name="Busy", slug="busy-one")
    admin_client.staff_db.add(workspace)
    admin_client.staff_db.commit()

    _instances_answer(
        monkeypatch,
        {
            str(workspace.id): {
                "viewers": 1,
                "writers": 0,
                "writes": 12,
                "broadcasts": 30,
                "broadcast_bytes": 4096,
            }
        },
    )

    detail = admin_client.get(
        f"/admin/workspace/details/{workspace.id}", follow_redirects=False
    )
    assert detail.status_code == 200
    assert "12 writes" in detail.text
    assert "30 pushes" in detail.text
    assert "4.0 KB" in detail.text


def test_a_workspace_whose_instance_reports_no_counters_says_so(admin_client, monkeypatch):
    """A visdom without the counters should read as unknown rather than as a
    workspace that has done nothing."""

    workspace = Workspace(id=uuid.uuid4(), name="Quiet", slug="quiet-one")
    admin_client.staff_db.add(workspace)
    admin_client.staff_db.commit()

    _instances_answer(monkeypatch, {str(workspace.id): {"viewers": 0}})

    detail = admin_client.get(
        f"/admin/workspace/details/{workspace.id}", follow_redirects=False
    )
    assert detail.status_code == 200
    assert "not reported" in detail.text


@pytest.mark.parametrize(
    ("metrics", "shown"),
    [
        ({"writes": 12}, "12 writes, pushes not reported (bytes not reported)"),
        ({"broadcasts": 0}, "writes not reported, 0 pushes (bytes not reported)"),
        ({"broadcast_bytes": 0}, "writes not reported, pushes not reported (0 B)"),
    ],
)
def test_workspace_traffic_preserves_each_missing_counter(admin_client, monkeypatch, metrics, shown):
    """An instance can report any one counter, including a measured zero."""
    workspace = _workspace(admin_client.staff_db, "partial-traffic")
    admin_client.staff_db.commit()
    _instances_answer(monkeypatch, {str(workspace.id): metrics})
    detail = admin_client.get(f"/admin/workspace/details/{workspace.id}")
    assert shown in detail.text


@pytest.mark.parametrize(
    ("metrics", "last_write", "size"),
    [({"last_active_at": None}, "never", "unknown"), ({"bytes": 0}, "unknown", "0 B")],
)
def test_workspace_details_distinguish_missing_metrics_from_reported_ones(
    admin_client, monkeypatch, metrics, last_write, size
):
    db = admin_client.staff_db
    workspace = _workspace(db, "metrics-lab")
    db.commit()
    _instances_answer(monkeypatch, {str(workspace.id): {"workspace_id": str(workspace.id), **metrics}})

    page = admin_client.get(f"/admin/workspace/details/{workspace.id}")
    assert page.status_code == 200
    cells = " ".join(page.text.split())
    assert f"<td>Last write</td> <td>{last_write}</td>" in cells
    assert f"<td>On disk</td> <td>{size}</td>" in cells


def test_a_workspace_no_instance_mentions_has_never_been_written_to(
    admin_client, monkeypatch
):
    """Absent from an answer is a real answer.

    Every instance shares the env volume, so one that replies at all reports
    every workspace that has a directory. A workspace it does not mention has
    none, which means nobody has ever written to it.
    """

    workspace = Workspace(id=uuid.uuid4(), name="Fresh", slug="fresh-one")
    admin_client.staff_db.add(workspace)
    admin_client.staff_db.commit()

    _instances_answer(monkeypatch, {})

    detail = admin_client.get(
        f"/admin/workspace/details/{workspace.id}", follow_redirects=False
    )
    assert detail.status_code == 200
    assert "never" in detail.text
    assert "nothing yet" in detail.text


def test_a_workspace_stays_unknown_when_no_instance_answered(admin_client, monkeypatch):
    """Silence from every instance is not evidence that nothing has happened."""

    workspace = Workspace(id=uuid.uuid4(), name="Offline", slug="offline-one")
    admin_client.staff_db.add(workspace)
    admin_client.staff_db.commit()

    _instances_answer(monkeypatch, {}, answered=False)

    detail = admin_client.get(
        f"/admin/workspace/details/{workspace.id}", follow_redirects=False
    )
    assert detail.status_code == 200
    assert "unknown" in detail.text


def _account(db, email="locked-out@example.com", password="their-own-password"):
    from app.security import get_password_hash

    user = User(
        id=uuid.uuid4(),
        email=email,
        username=email.split("@")[0],
        password_hash=get_password_hash(password),
        tier="free",
    )
    db.add(user)
    db.commit()
    return user


def _user_form(user, **extra):
    """Build the editable fields SQLAdmin posts when saving an account."""
    form = {"id": str(user.id), "is_active": "true", "tier": user.tier or "free"}
    form.update(extra)
    return form


def _key(db, owner, name, *, age_days=5, used_days_ago=None):
    """Set creation and use dates independently so tests can cover each inactivity rule."""
    import datetime


    now = datetime.datetime.now(datetime.timezone.utc)
    key = APIKey(
        id=uuid.uuid4(),
        name=name,
        prefix="visdom_live",
        hashed_key=uuid.uuid4().hex,
        user_id=owner.id,
        created_at=now - datetime.timedelta(days=age_days),
        last_used_at=(
            None if used_days_ago is None else now - datetime.timedelta(days=used_days_ago)
        ),
    )
    db.add(key)
    return key


def _owner(db):

    user = User(
        id=uuid.uuid4(),
        email=f"owner-{uuid.uuid4().hex[:6]}@example.com",
        username=f"owner-{uuid.uuid4().hex[:6]}",
        password_hash="x",
    )
    db.add(user)
    return user


def test_the_cleanup_page_links_to_the_unused_keys_page(admin_client):
    db = admin_client.staff_db
    _key(db, _owner(db), "forgotten")
    db.commit()

    cleanup = admin_client.get("/admin/janitor").text
    assert 'href="?section=keys"' in cleanup
    assert "Revoke forgotten" not in cleanup
    assert "accounts scheduled for deletion" in cleanup

    keys = admin_client.get("/admin/janitor?section=keys").text
    assert "forgotten" in keys
    assert 'name="revoke_one"' in keys


def test_revoking_one_unused_key_switches_it_off_and_records_it(admin_client):
    from app.models import AdminAction

    db = admin_client.staff_db
    owner = _owner(db)
    forgotten = _key(db, owner, "forgotten")
    other = _key(db, owner, "also-forgotten")
    db.commit()

    done = admin_client.post(
        "/admin/janitor",
        data={"intent": "revoke", "key_id": str(forgotten.id)},
        follow_redirects=False,
    )
    assert done.status_code == 303
    assert "Revoked+1+unused+key" in done.headers["location"]

    db.expire_all()
    assert db.get(APIKey, forgotten.id).is_active is False
    assert db.get(APIKey, other.id).is_active is True
    entry = db.query(AdminAction).filter(AdminAction.row_id == str(forgotten.id)).one()
    assert entry.model == "APIKey"
    assert entry.changes["is_active"] is False


def test_revoke_all_switches_off_every_unused_key_and_nothing_else(admin_client):

    """Keep both recently used keys and new keys still waiting for their first use."""
    db = admin_client.staff_db
    owner = _owner(db)
    stale = [_key(db, owner, f"stale-{n}") for n in range(3)]
    in_use = _key(db, owner, "in-use", used_days_ago=1)
    brand_new = _key(db, owner, "brand-new", age_days=0)
    db.commit()

    admin_client.post("/admin/janitor", data={"intent": "revoke_all"}, follow_redirects=False)

    db.expire_all()
    assert all(db.get(APIKey, key.id).is_active is False for key in stale)
    assert db.get(APIKey, in_use.id).is_active is True
    assert db.get(APIKey, brand_new.id).is_active is True


def test_manual_revocation_and_its_audit_run_off_the_event_loop(admin_client, monkeypatch):
    import asyncio

    db = admin_client.staff_db
    key = _key(db, _owner(db), "unused")
    db.commit()
    calls = []

    def check_thread(operation):
        def checked(*args):
            with pytest.raises(RuntimeError, match="no running event loop"):
                asyncio.get_running_loop()
            calls.append(operation.__name__)
            return operation(*args)

        return checked

    monkeypatch.setattr(panel.activity, "evict_key_access", check_thread(panel.activity.evict_key_access))
    monkeypatch.setattr(panel, "_record_action", check_thread(panel._record_action))
    response = admin_client.post(KEYS_PAGE, data={"revoke_one": str(key.id)}, follow_redirects=False)
    assert "Revoked+1+unused+key" in response.headers["location"]
    assert calls == ["evict_key_access", "_record_action"]


def test_a_key_that_is_in_use_cannot_be_revoked_from_the_cleanup_page(admin_client):
    """The route is reachable without the page, so the page's list is not
    trusted: a key that is not on it is left alone."""

    db = admin_client.staff_db
    in_use = _key(db, _owner(db), "in-use", used_days_ago=1)
    db.commit()

    done = admin_client.post(
        "/admin/janitor",
        data={"intent": "revoke", "key_id": str(in_use.id)},
        follow_redirects=False,
    )
    assert "Nothing+was+revoked" in done.headers["location"]
    db.expire_all()
    assert db.get(APIKey, in_use.id).is_active is True


def test_a_key_name_cannot_reach_the_pages_javascript(admin_client):
    """Key names are typed by users; they reach the confirmation only as text."""
    db = admin_client.staff_db
    _key(db, _owner(db), '"><script>alert(1)</script>')
    db.commit()

    page = admin_client.get("/admin/janitor?section=keys").text
    assert "Revoke &#34;&gt;&lt;script&gt;alert(1)&lt;/script&gt;?" in page
    assert "<script>alert(1)" not in page


def _workspace(db, slug):
    workspace = Workspace(id=uuid.uuid4(), name=slug, slug=slug)
    db.add(workspace)
    return workspace


def _shared_link(db, workspace, *, expired_days_ago, email=None):
    import datetime

    from app.models import SharedLink

    now = datetime.datetime.now(datetime.timezone.utc)
    link = SharedLink(
        id=uuid.uuid4(),
        workspace_id=workspace.id,
        role="member",
        invite_email=email,
        expires_at=now - datetime.timedelta(days=expired_days_ago),
    )
    db.add(link)
    return link


def _invite(db, workspace, email):

    invite = WorkspaceInvite(id=uuid.uuid4(), workspace_id=workspace.id, email=email, role="member")
    db.add(invite)
    return invite


def _answered_invite(db, workspace, status="pending_acceptance"):
    """Leave a redundant invite for a recipient who already has the corresponding membership."""
    recipient = _owner(db)
    db.add(Membership(user_id=recipient.id, workspace_id=workspace.id, status=status))
    return _invite(db, workspace, recipient.email)


def test_each_leftover_list_links_to_a_page_of_its_own(admin_client):
    db = admin_client.staff_db
    workspace = _workspace(db, "left-behind")
    _shared_link(db, workspace, expired_days_ago=3, email="gone@example.com")
    _answered_invite(db, workspace)
    db.commit()

    cleanup = admin_client.get("/admin/janitor").text
    assert 'href="?section=links"' in cleanup
    assert 'href="?section=invites"' in cleanup

    links = admin_client.get("/admin/janitor?section=links").text
    assert "gone@example.com" in links
    assert 'name="delete_one"' in links
    invites = admin_client.get("/admin/janitor?section=invites").text
    assert "left-behind" in invites
    assert 'name="delete_one"' in invites


def test_a_list_with_nothing_on_it_still_links_to_its_page(admin_client):
    """The way in cannot depend on there being something to clean up: staff open
    the page to check, and an empty card with no link reads as a missing feature."""
    cleanup = admin_client.get("/admin/janitor").text
    assert "Nothing to clean up here." in cleanup
    for section in ("keys", "links", "invites"):
        assert f'href="?section={section}"' in cleanup

    empty = admin_client.get("/admin/janitor?section=links")
    assert empty.status_code == 200
    assert "No links to clean up." in empty.text


def test_deleting_one_expired_link_leaves_the_rest_and_records_it(admin_client):
    from app.models import AdminAction, SharedLink

    db = admin_client.staff_db
    workspace = _workspace(db, "two-links")
    doomed = _shared_link(db, workspace, expired_days_ago=3, email="a@example.com")
    kept = _shared_link(db, workspace, expired_days_ago=5, email="b@example.com")
    db.commit()
    doomed_id, kept_id = doomed.id, kept.id

    done = admin_client.post(
        "/admin/janitor?section=links", data={"delete_one": str(doomed_id)}, follow_redirects=False
    )
    assert "Deleted+1+link" in done.headers["location"]
    assert "section=links" in done.headers["location"]

    db.expire_all()
    assert db.get(SharedLink, doomed_id) is None
    assert db.get(SharedLink, kept_id) is not None
    entry = db.query(AdminAction).filter(AdminAction.row_id == str(doomed_id)).one()
    assert (entry.action, entry.model) == ("delete", "SharedLink")
    assert entry.changes["issued_to"] == "a@example.com"


def test_a_link_still_in_date_cannot_be_deleted_from_the_cleanup_page(admin_client):
    from app.models import SharedLink

    db = admin_client.staff_db
    live = _shared_link(db, _workspace(db, "live-link"), expired_days_ago=-3)
    db.commit()

    done = admin_client.post(
        "/admin/janitor?section=links", data={"delete_one": str(live.id)}, follow_redirects=False
    )
    assert "notice_kind=info" in done.headers["location"]
    db.expire_all()
    assert db.get(SharedLink, live.id) is not None


def test_expired_links_filter_by_strict_cutoff_in_sql(admin_client, monkeypatch):
    import datetime

    from sqlalchemy import event

    from app.admin import janitor
    from app.models import SharedLink

    db = admin_client.staff_db
    cutoff = datetime.datetime(2025, 1, 15, 12, 0, tzinfo=datetime.timezone.utc)
    monkeypatch.setattr(janitor, "utcnow", lambda: cutoff)
    workspace = _workspace(db, "expiry-cutoff")
    expired = SharedLink(
        workspace_id=workspace.id,
        role="member",
        expires_at=cutoff - datetime.timedelta(seconds=1),
    )
    at_cutoff = SharedLink(workspace_id=workspace.id, role="member", expires_at=cutoff)
    future = SharedLink(
        workspace_id=workspace.id,
        role="member",
        expires_at=cutoff + datetime.timedelta(seconds=1),
    )
    no_expiry = SharedLink(workspace_id=workspace.id, role="member", expires_at=None)
    db.add_all([expired, at_cutoff, future, no_expiry])
    db.commit()

    statements = []
    engine = db.get_bind()

    def capture_select(_connection, _cursor, statement, parameters, _context, _executemany):
        lowered = statement.lower()
        if lowered.lstrip().startswith("select") and "shared_links" in lowered:
            statements.append((lowered, parameters))

    event.listen(engine, "before_cursor_execute", capture_select)
    try:
        found = janitor.expired_links(db)
    finally:
        event.remove(engine, "before_cursor_execute", capture_select)

    assert [link.id for link in found] == [expired.id]
    matching = [
        parameters
        for statement, parameters in statements
        if "shared_links.expires_at <" in statement
    ]
    assert matching

    def is_cutoff(value):
        if isinstance(value, str):
            try:
                value = datetime.datetime.fromisoformat(value)
            except ValueError:
                return False
        if not isinstance(value, datetime.datetime):
            return False
        value = (
            value.replace(tzinfo=datetime.timezone.utc)
            if value.tzinfo is None
            else value.astimezone(datetime.timezone.utc)
        )
        return value == cutoff

    assert any(
        is_cutoff(value)
        for parameters in matching
        for value in (parameters.values() if isinstance(parameters, dict) else parameters)
    )


def test_delete_all_preserves_invites_until_signup_has_created_the_membership(admin_client):
    db = admin_client.staff_db
    workspace = _workspace(db, "invites-here")
    answered = [_answered_invite(db, workspace, status) for status in ("active", "pending_acceptance")]
    registering = _owner(db)
    converting = _invite(db, workspace, registering.email)
    elsewhere = _workspace(db, "other-workspace")
    db.add(Membership(user_id=registering.id, workspace_id=elsewhere.id, status="active"))
    pending = _invite(db, workspace, "not-yet@example.com")
    db.commit()
    answered_ids = [invite.id for invite in answered]
    pending_ids = [pending.id, converting.id]

    page = admin_client.get("/admin/janitor?section=invites").text
    assert registering.email not in page
    done = admin_client.post(
        "/admin/janitor?section=invites", data={"intent": "delete_all"}, follow_redirects=False
    )
    assert "Deleted+2+invites" in done.headers["location"]
    db.expire_all()
    assert all(db.get(WorkspaceInvite, invite_id) is None for invite_id in answered_ids)
    assert all(db.get(WorkspaceInvite, invite_id) is not None for invite_id in pending_ids)


def test_deleting_with_nothing_selected_deletes_nothing(admin_client):

    db = admin_client.staff_db
    invite = _answered_invite(db, _workspace(db, "unselected"))
    db.commit()

    done = admin_client.post(
        "/admin/janitor?section=invites", data={"intent": "delete"}, follow_redirects=False
    )
    assert "Select+at+least+one+invite" in done.headers["location"]
    db.expire_all()
    assert db.get(WorkspaceInvite, invite.id) is not None


def test_support_sees_the_leftovers_but_cannot_delete_them(admin_client):
    from app.models import SharedLink

    db = admin_client.staff_db
    link = _shared_link(db, _workspace(db, "support-view"), expired_days_ago=3)
    member = create_staff(db, "support@example.com", "support")
    use_session(admin_client, db, member.email)

    page = admin_client.get("/admin/janitor?section=links").text
    assert "but not delete them" in page

    done = admin_client.post(
        "/admin/janitor?section=links", data={"delete_one": str(link.id)}, follow_redirects=False
    )
    assert "notice_kind=error" in done.headers["location"]
    db.expire_all()
    assert db.get(SharedLink, link.id) is not None


@pytest.mark.parametrize(
    ("path", "headers"),
    [
        ("/admin/janitor", {}),
        ("/admin/janitor?section=keys", {"Origin": "http://other.testserver", "Referer": "http://testserver/"}),
        ("/admin/janitor?section=links", {"Origin": "null"}),
        ("/admin/janitor?section=invites", {"Referer": "http://other.testserver/admin/janitor"}),
        ("/admin/account-trash", {}),
        ("/admin/plan-moves", {"Origin": "http://other.testserver"}),
    ],
)
def test_staff_forms_require_the_panels_origin(admin_client, path, headers):
    del admin_client.headers["Origin"]
    response = admin_client.post(path, data={}, headers=headers)
    assert response.status_code == 403


def test_cleanup_form_accepts_its_own_referer_when_origin_is_absent(admin_client):
    del admin_client.headers["Origin"]
    response = admin_client.post(
        "/admin/janitor?section=keys",
        data={"intent": "revoke"},
        headers={"Referer": "http://testserver/admin/janitor?section=keys"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "Select+at+least+one+key" in response.headers["location"]


def test_moving_a_whole_plan_moves_every_account_on_it(admin_client):
    """Verify both the saved tiers and the source plan recorded in the audit trail."""
    from app.models import AdminAction

    db = admin_client.staff_db
    movers = [_account(db, email=f"mover{n}@example.com") for n in range(3)]
    staying = _account(db, email="already-paid@example.com")
    staying.tier = "pro"
    db.commit()

    done = admin_client.post(
        "/admin/plan-moves",
        data={"from_plan": "free", "to_plan": "pro"},
        follow_redirects=False,
    )
    assert "Moved+3+accounts" in done.headers["location"]

    db.expire_all()
    assert {db.get(User, user.id).tier for user in movers} == {"pro"}
    assert db.get(User, staying.id).tier == "pro"
    entries = db.query(AdminAction).filter(AdminAction.row_id == str(movers[0].id)).all()
    assert entries and entries[0].changes["moved_from"] == "free"


def test_moving_to_the_same_plan_changes_nothing(admin_client):
    db = admin_client.staff_db
    _account(db, email="staying-put@example.com")

    done = admin_client.post(
        "/admin/plan-moves",
        data={"from_plan": "free", "to_plan": "free"},
        follow_redirects=False,
    )
    assert "notice_kind=info" in done.headers["location"]


def _pick(admin_client, to_plan, accounts, query=""):
    """Submit the same list of account IDs sent by the checkboxes on Plan moves."""
    form = {"intent": "move_picked", "to_plan": to_plan, "row_ids": [str(a.id) for a in accounts]}
    return admin_client.post(f"/admin/plan-moves{query}", data=form, follow_redirects=False)


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
def test_plan_moves_exclude_the_trash_but_include_suspended_accounts(admin_client, picked):
    from app.models import AdminAction

    db = admin_client.staff_db
    active = _account(db, "active@example.com")
    suspended = _account(db, "suspended@example.com")
    trashed = _account(db, "trashed@example.com")
    suspended.is_active = trashed.is_active = False
    trashed.trashed_at = utcnow()
    db.commit()

    page = admin_client.get("/admin/plan-moves").text
    assert trashed.email not in page
    assert active.email in page and suspended.email in page
    assert "Free (2)" in page
    if picked:
        response = _pick(admin_client, "pro", [active, suspended, trashed])
    else:
        response = admin_client.post(
            "/admin/plan-moves", data={"from_plan": "free", "to_plan": "pro"}, follow_redirects=False
        )
    assert "Moved+2+accounts" in response.headers["location"]
    if picked:
        assert "1+ticked+account+is+no+longer+available" in response.headers["location"]
    db.expire_all()
    assert active.tier == suspended.tier == "pro"
    assert trashed.tier == "free"
    assert {row.row_id for row in db.query(AdminAction).filter_by(model="User")} == {
        str(active.id), str(suspended.id)
    }


def test_ticked_plan_destination_has_a_label(admin_client):
    import re

    _account(admin_client.staff_db)
    page = admin_client.get("/admin/plan-moves").text
    label = re.search(r'<label\b[^>]*\bfor="([^"]+)"[^>]*>Move the ticked accounts to</label>', page)
    assert label
    matching = [tag for tag in re.findall(r"<select\b[^>]*>", page) if f'id="{label[1]}"' in tag]
    assert len(matching) == 1 and 'name="to_plan"' in matching[0]


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
@pytest.mark.parametrize("has_mover", [False, True], ids=["all-subscribed", "mixed"])
def test_bulk_plan_moves_skip_accounts_with_live_subscriptions(admin_client, picked, has_mover):
    from urllib.parse import parse_qs, urlsplit

    from app.models import AdminAction, Subscription

    db = admin_client.staff_db
    managed = []
    for status in ("active", "trialing", "past_due"):
        user = _account(db, email=f"{status}@example.com")
        user.tier = "pro"
        managed.append(user)
        db.add(Subscription(id=f"sub_{status}", user_id=user.id, status=status, plan_id="pro"))
    if picked:
        # A previous manual edit can leave the local tier different from the subscription.
        managed[0].tier = "free"
    before = {user.id: user.tier for user in managed}
    accounts = managed.copy()
    if has_mover:
        ended = _account(db, email="ended@example.com")
        ended.tier = "pro"
        db.add(Subscription(id="sub_ended", user_id=ended.id, status="canceled", plan_id="pro"))
        accounts.append(ended)
    db.commit()

    if picked:
        response = _pick(admin_client, "free", accounts)
    else:
        response = admin_client.post(
            "/admin/plan-moves", data={"from_plan": "pro", "to_plan": "free"}, follow_redirects=False
        )
    notice = parse_qs(urlsplit(response.headers["location"]).query)
    assert notice["notice_kind"] == ["success" if has_mover else "info"]
    assert "Skipped 3 accounts" in notice["notice"][0]
    assert "Stripe" in notice["notice"][0]
    db.expire_all()
    assert {user.id: user.tier for user in managed} == before
    changes = db.query(AdminAction).filter_by(model="User").all()
    if has_mover:
        assert "Moved 1 account" in notice["notice"][0]
        assert ended.tier == "free"
        assert [change.row_id for change in changes] == [str(ended.id)]
    else:
        assert changes == []


def test_ticked_accounts_move_together_whatever_plan_they_were_on(admin_client):
    """Count accounts already on the destination separately from actual moves."""
    from app.models import AdminAction

    db = admin_client.staff_db
    on_free = _account(db, email="picked-free@example.com")
    on_enterprise = _account(db, email="picked-enterprise@example.com")
    on_enterprise.tier = "enterprise"
    already = _account(db, email="picked-already@example.com")
    already.tier = "pro"
    left_alone = _account(db, email="not-picked@example.com")
    db.commit()

    done = _pick(admin_client, "pro", [on_free, on_enterprise, already])
    assert "notice_kind=success" in done.headers["location"]
    assert "Moved+2+accounts+to+pro" in done.headers["location"]
    assert "1+was+already+on+it" in done.headers["location"]

    db.expire_all()
    assert {db.get(User, a.id).tier for a in (on_free, on_enterprise, already)} == {"pro"}
    assert db.get(User, left_alone.id).tier == "free"
    moved_from = {
        entry.row_id: entry.changes["moved_from"]
        for entry in db.query(AdminAction).filter(AdminAction.model == "User")
    }
    assert moved_from == {str(on_free.id): "free", str(on_enterprise.id): "enterprise"}


def test_the_account_list_can_be_searched_and_filtered_by_plan(admin_client):
    """Check case-insensitive account search, the plan filter, and the empty result."""
    db = admin_client.staff_db
    _account(db, email="alpha.search@example.com")
    paid = _account(db, email="beta.search@example.com")
    paid.tier = "pro"
    db.commit()

    everyone = admin_client.get("/admin/plan-moves").text
    assert "alpha.search@example.com" in everyone and "beta.search@example.com" in everyone

    by_name = admin_client.get("/admin/plan-moves?q=ALPHA.search").text
    assert "alpha.search@example.com" in by_name
    assert "beta.search@example.com" not in by_name

    by_plan = admin_client.get("/admin/plan-moves?plan=pro").text
    assert "beta.search@example.com" in by_plan
    assert "alpha.search@example.com" not in by_plan

    nobody = admin_client.get("/admin/plan-moves?q=no-such-account").text
    assert "No account matches that." in nobody


def test_a_search_treats_percent_and_underscore_as_plain_text(admin_client):
    db = admin_client.staff_db
    _account(db, email="plain@example.com")

    assert "plain@example.com" not in admin_client.get("/admin/plan-moves?q=%25").text
    assert "plain@example.com" not in admin_client.get("/admin/plan-moves?q=pl_in").text


def test_moving_with_nothing_ticked_changes_nothing(admin_client):
    from app.models import AdminAction

    db = admin_client.staff_db
    user = _account(db, email="unticked@example.com")

    done = _pick(admin_client, "pro", [])
    assert "notice_kind=info" in done.headers["location"]

    db.expire_all()
    assert db.get(User, user.id).tier == "free"
    assert db.query(AdminAction).count() == 0


def test_ticked_accounts_cannot_go_onto_an_archived_plan(admin_client):
    from app.models import Plan

    db = admin_client.staff_db
    user = _account(db, email="not-onto-retired@example.com")
    db.add(
        Plan(
            id="retired",
            name="Retired",
            price=0,
            sort_order=9,
            is_public=False,
            archived_at=utcnow(),
            limits={"workspaces": 1, "members": 1, "api_keys": 1, "storage_mb": 1, "workspace_storage_mb": 1},
            features=[],
        )
    )
    db.commit()

    done = _pick(admin_client, "retired", [user])
    assert "notice_kind=error" in done.headers["location"]
    db.expire_all()
    assert db.get(User, user.id).tier == "free"


def test_the_search_is_kept_after_a_move(admin_client):
    db = admin_client.staff_db
    user = _account(db, email="kept.filter@example.com")

    done = _pick(admin_client, "pro", [user], query="?q=kept.filter&plan=free")
    assert "q=kept.filter" in done.headers["location"]
    assert "plan=free" in done.headers["location"]


def test_support_cannot_move_ticked_accounts(admin_client):

    db = admin_client.staff_db
    user = _account(db, email="support-cannot-pick@example.com")
    member = create_staff(db, "support-picks@example.com", "support")
    use_session(admin_client, db, member.email)

    assert _pick(admin_client, "pro", [user]).status_code == 403
    db.expire_all()
    assert db.get(User, user.id).tier == "free"


def test_nobody_can_be_moved_onto_an_archived_plan(admin_client):
    from app.models import Plan

    db = admin_client.staff_db
    user = _account(db, email="not-archived@example.com")
    db.add(
        Plan(
            id="retired",
            name="Retired",
            price=0,
            sort_order=9,
            is_public=False,
            archived_at=utcnow(),
            limits={"workspaces": 1, "members": 1, "api_keys": 1, "storage_mb": 1, "workspace_storage_mb": 1},
            features=[],
        )
    )
    db.commit()

    done = admin_client.post(
        "/admin/plan-moves",
        data={"from_plan": "free", "to_plan": "retired"},
        follow_redirects=False,
    )
    assert "notice_kind=error" in done.headers["location"]
    db.expire_all()
    assert db.get(User, user.id).tier == "free"


def test_support_cannot_reach_the_plan_moves_page(admin_client):

    db = admin_client.staff_db
    user = _account(db, email="support-cannot@example.com")
    member = create_staff(db, "support-moves@example.com", "support")
    use_session(admin_client, db, member.email)

    assert admin_client.get("/admin/plan-moves").status_code == 403
    refused = admin_client.post(
        "/admin/plan-moves",
        data={"from_plan": "free", "to_plan": "pro"},
        follow_redirects=False,
    )
    assert refused.status_code == 403
    db.expire_all()
    assert db.get(User, user.id).tier == "free"

TEAM_LIMITS = {
    "workspaces": 3,
    "members": 5,
    "api_keys": 4,
    "storage_mb": 2048,
    "workspace_storage_mb": 1024,
}


def _limit_boxes(limits):
    """The plan form's limit inputs, an empty box standing for unlimited."""
    return {f"limits-{key}": "" if value is None else str(value) for key, value in limits.items()}


def _plan_form(plan_id="team", limits=None, **extra):
    """Supply all of the plan editor fields, including a box for each limit."""
    form = {
        "id": plan_id,
        "name": "Team",
        "price": "12",
        "sort_order": "5",
        "is_public": "y",
        "features": "3 workspaces",
        "retention_days": "30",
    }
    form.update(_limit_boxes(TEAM_LIMITS if limits is None else limits))
    form.update(extra)
    return form


@pytest.mark.parametrize("tier", ["free", "pro"])
def test_only_the_default_plan_is_protected_from_archiving(admin_client, tier):
    from app.models import Plan

    response = admin_client.post(
        f"/admin/plan/edit/{tier}",
        data=_plan_form("different-id", archived_at="2026-01-01 12:00:00"),
        follow_redirects=False,
    )
    db = admin_client.staff_db
    db.expire_all()
    if tier == "free":
        assert response.status_code == 400
        assert "default plan" in response.text.lower()
        assert db.get(Plan, tier).archived_at is None
    else:
        assert response.status_code in (302, 303), response.text
        assert db.get(Plan, tier).archived_at is not None


def test_a_superadmin_can_add_a_plan(admin_client):
    from app.models import Plan

    made = admin_client.post("/admin/plan/create", data=_plan_form(), follow_redirects=False)
    assert made.status_code in (302, 303), made.text

    admin_client.staff_db.expire_all()
    plan = admin_client.staff_db.get(Plan, "team")
    assert plan.limits == TEAM_LIMITS
    assert plan.features == ["3 workspaces"]


def test_features_are_typed_one_to_a_line(admin_client):
    """Feature text must round-trip through the editor as separate lines."""
    from app.models import Plan

    typed = "5 workspaces\n\n  Priority support  \r\nShared links\n"
    made = admin_client.post(
        "/admin/plan/create", data=_plan_form("lined", features=typed), follow_redirects=False
    )
    assert made.status_code in (302, 303), made.text

    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.get(Plan, "lined").features == [
        "5 workspaces",
        "Priority support",
        "Shared links",
    ]
    page = admin_client.get("/admin/plan/edit/lined").text
    assert "5 workspaces\nPriority support\nShared links" in page.replace("\r\n", "\n")
    assert "[&#34;" not in page and '["5' not in page


def test_an_empty_limit_box_means_unlimited(admin_client):
    from app.models import Plan

    limits = dict(TEAM_LIMITS, members=None, storage_mb=None)
    made = admin_client.post(
        "/admin/plan/create", data=_plan_form("roomy", limits=limits), follow_redirects=False
    )
    assert made.status_code in (302, 303), made.text

    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.get(Plan, "roomy").limits == limits


@pytest.mark.parametrize("typed", ["three", "-1", "1.5", "1e3", pytest.param("9" * 4301, id="too-many-digits")])
def test_a_limit_that_is_not_a_whole_number_is_refused(admin_client, typed):
    from app.models import Plan

    form = _plan_form("typo")
    form["limits-workspaces"] = typed
    refused = admin_client.post("/admin/plan/create", data=form, follow_redirects=False)

    assert refused.status_code not in (302, 303)
    assert "Workspaces must be a whole number" in refused.text
    assert 'class="ap-limits is-invalid"' in refused.text
    assert 'type="text" inputmode="numeric"' in refused.text
    assert f'value="{typed}"' in refused.text
    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.get(Plan, "typo") is None


def test_the_plan_form_shows_a_box_for_each_limit(admin_client):
    """An unlimited ceiling must render as an empty input when the editor opens."""
    from app import billing

    page = admin_client.get("/admin/plan/edit/free").text

    for key in billing.LIMIT_KEYS:
        assert f'name="limits-{key}"' in page
    assert 'name="limits-workspaces" value="1"' in page
    assert 'name="limits"' not in page

    unlimited = admin_client.get("/admin/plan/edit/enterprise").text
    assert 'name="limits-workspaces" value=""' in unlimited


def test_a_plan_with_a_missing_limit_is_refused(admin_client):
    from app.models import Plan

    refused = admin_client.post(
        "/admin/plan/create",
        data=_plan_form("gappy", limits={"workspaces": 3, "members": 5}),
        follow_redirects=False,
    )
    assert refused.status_code not in (302, 303)
    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.get(Plan, "gappy") is None


def test_a_plan_id_must_be_a_slug(admin_client):
    from app.models import Plan

    refused = admin_client.post(
        "/admin/plan/create", data=_plan_form("Not A Slug!"), follow_redirects=False
    )
    assert refused.status_code not in (302, 303)
    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.query(Plan).filter(Plan.name == "Team").count() == 0


def test_editing_a_plan_changes_its_limits_but_never_its_id(admin_client):
    from app.models import Plan

    admin_client.post(
        "/admin/plan/edit/pro",
        data={
            "id": "renamed",
            "name": "Pro",
            "price": "29",
            "sort_order": "1",
            "is_public": "y",
            "features": "",
            "retention_days": "90",
            **_limit_boxes(
                {
                    "workspaces": 15,
                    "members": None,
                    "api_keys": 20,
                    "storage_mb": 10240,
                    "workspace_storage_mb": 5120,
                }
            ),
        },
        follow_redirects=False,
    )
    admin_client.staff_db.expire_all()
    assert admin_client.staff_db.get(Plan, "renamed") is None
    changed = admin_client.staff_db.get(Plan, "pro").limits
    assert changed["workspaces"] == 15
    assert changed["members"] is None


def test_an_account_already_on_an_archived_plan_can_still_be_suspended(admin_client):
    """Saving for an unrelated reason must not be refused for a plan nobody is
    changing."""
    import datetime

    from app.models import Plan

    db = admin_client.staff_db
    db.add(
        Plan(
            id="legacy",
            name="Legacy",
            archived_at=datetime.datetime.now(datetime.timezone.utc),
            limits={},
            features=[],
        )
    )
    user = User(
        id=uuid.uuid4(), email="stayer@example.com", username="stayer", password_hash="x", tier="legacy"
    )
    db.add(user)
    db.commit()

    admin_client.post(f"/admin/user/edit/{user.id}", data={"tier": "legacy"}, follow_redirects=False)
    db.expire_all()
    record = db.get(User, user.id)
    assert record.is_active is False
    assert record.tier == "legacy"


def test_the_usage_page_renders_for_staff(admin_client):
    page = admin_client.get("/admin/usage")
    assert page.status_code == 200
    assert "Server" in page.text
    assert "1-minute load per core" in page.text
    assert "This month, all workspaces" in page.text


def test_the_usage_reports_share_a_session_on_a_worker_thread(admin_client, monkeypatch):
    from threading import get_ident

    from sqlalchemy.orm import Session

    from app.admin import usage_view

    class TrackedSession(Session):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.opened_on = get_ident()

        def close(self):
            self.closed_on = get_ident()
            super().close()

    calls = []

    def track(report):
        def run(db):
            calls.append((db, get_ident()))
            return report(db)

        return run

    bind = admin_client.staff_db.get_bind()
    monkeypatch.setattr(panel, "SessionLocal", sessionmaker(bind=bind, class_=TrackedSession))
    monkeypatch.setattr(usage_view, "usage_report", track(usage_view.usage_report))
    monkeypatch.setattr(usage_view, "server_report", track(usage_view.server_report))
    assert admin_client.get("/admin/usage").status_code == 200

    (workspace_db, worker), (server_db, server_thread) = calls
    assert worker != admin_client.portal.call(get_ident)
    assert workspace_db is server_db
    assert workspace_db.opened_on == worker == server_thread == workspace_db.closed_on


def test_the_usage_page_renders_if_database_size_cannot_be_read(admin_client, monkeypatch):
    db = admin_client.staff_db
    workspace = _workspace(db, "usage-still-visible")
    db.commit()
    # SQLite cannot execute PostgreSQL's size query.
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql")

    page = admin_client.get("/admin/usage")
    assert page.status_code == 200
    assert workspace.slug in page.text
    cells = " ".join(page.text.split())
    assert '>n/a</div> <div class="ap-usage-label">Database size' in cells


def test_the_usage_page_lists_what_each_workspace_used(admin_client):
    """Display monthly work and storage together, with the busiest workspace first."""
    import datetime

    from app.models import WorkspaceUsageHour
    from app.routers.usage import month_start

    db = admin_client.staff_db
    owner = User(id=uuid.uuid4(), email="busy@example.com", username="busy", password_hash="x", tier="pro")
    busy = Workspace(id=uuid.uuid4(), name="Busy", slug="busy-one", created_by=owner.id)
    quiet = Workspace(id=uuid.uuid4(), name="Quiet", slug="quiet-one", created_by=owner.id)
    db.add_all([owner, busy, quiet])
    db.commit()
    db.add(
        WorkspaceUsageHour(
            workspace_id=busy.id,
            hour_start=month_start() + datetime.timedelta(days=1, hours=9),
            active_minutes=95,
            writes=1200,
            broadcasts=3400,
            broadcast_bytes=5 * 1024 * 1024,
            peak_bytes=40 * 1024 * 1024,
            current_bytes=40 * 1024 * 1024,
        )
    )
    db.commit()

    page = admin_client.get("/admin/usage").text
    assert "busy-one" in page and "quiet-one" in page
    assert "1h 35m" in page
    assert "1,200" in page
    assert "40.0 MB" in page
    assert page.index("busy-one") < page.index("quiet-one")


def test_support_can_see_usage_and_a_stranger_cannot(admin_client):
    from app.admin.usage_view import UsageView

    class Req:
        def __init__(self, role):
            self.session = {"admin_role": role}

    assert UsageView._allowed(Req("support"))
    assert not UsageView._allowed(Req("stranger"))


def test_the_server_report_survives_a_machine_that_reports_nothing(monkeypatch, db_session):
    """On a development machine there is no /proc; the page must still render."""
    from app.admin import server_stats, usage_view

    monkeypatch.setattr(
        server_stats,
        "snapshot",
        lambda: {"cpus": 2, "load": None, "memory": None, "disk": None, "uptime_seconds": None},
    )
    report = usage_view.server_report(db_session)
    assert report["memory"] is None
    assert report["disk"] is None
    assert report["load_share"] is None


def test_a_full_disk_is_reported_as_a_share():
    from app.admin.usage_view import _share, format_bytes, format_minutes

    assert _share(69, 100) == 69
    assert _share(1, 0) is None
    assert format_bytes(40 * 1024 * 1024) == "40.0 MB"
    assert format_minutes(95) == "1h 35m"


def test_reserved_disk_blocks_are_neither_used_nor_available(monkeypatch, db_session):
    from types import SimpleNamespace

    from app.admin import server_stats, usage_view

    stat = SimpleNamespace(f_blocks=100, f_bfree=40, f_bavail=20, f_frsize=1024)
    monkeypatch.setattr(server_stats.os, "statvfs", lambda path: stat, raising=False)

    disk = usage_view.server_report(db_session)["disk"]
    assert disk == {"total": "100 KB", "used": "60.0 KB", "free": "20.0 KB", "share": 75}


def test_disk_reading_is_optional_on_platforms_without_statvfs(monkeypatch):
    from app.admin import server_stats

    monkeypatch.delattr(server_stats.os, "statvfs", raising=False)
    assert server_stats._disk() is None


def test_the_disk_tile_shows_no_percentage_if_all_blocks_are_reserved(admin_client, monkeypatch):
    from types import SimpleNamespace

    from app.admin import server_stats

    stat = SimpleNamespace(f_blocks=10, f_bfree=10, f_bavail=0, f_frsize=1024)
    monkeypatch.setattr(server_stats.os, "statvfs", lambda path: stat, raising=False)
    page = admin_client.get("/admin/usage")
    cells = " ".join(page.text.split())
    assert '>n/a</div> <div class="ap-usage-label">Disk' in cells
    assert "0 B free of 10.0 KB" in cells


def _nav(page_html):
    """Extract each sidebar link and its selected state from the rendered page."""
    import re

    return {
        text.strip(): (href, "is-active" in cls)
        for cls, href, text in re.findall(
            r'<a class="ap-nav-row([^"]*)" href="([^"]+)">.*?<span[^>]*>([^<]+)</span>',
            page_html,
            re.S,
        )
    }

KEYS_PAGE = "/admin/janitor?section=keys"


def _sent_to(monkeypatch, fail_for=()):
    """Record outgoing notices and allow individual deliveries to fail."""
    from app.admin import panel as admin_panel

    sent = []

    def fake_send(to, subject, body):
        if to in fail_for:
            return False
        sent.append((to, subject, body))
        return True

    monkeypatch.setattr(admin_panel.outbound, "configured", lambda: True)
    monkeypatch.setattr(admin_panel.outbound, "send", fake_send)
    return sent


def test_the_keys_page_says_where_each_key_stands(admin_client):
    db = admin_client.staff_db
    owner = _owner(db)
    _key(db, owner, "never-touched")
    db.commit()

    page = admin_client.get(KEYS_PAGE).text
    assert "never-touched" in page
    assert owner.email in page
    assert "never used" in page


def test_cleanup_stays_selected_on_the_keys_page(admin_client):
    """Following the keys link should keep the parent Cleanup menu selected."""
    nav = _nav(admin_client.get(KEYS_PAGE).text)
    assert [name for name, (_href, on) in nav.items() if on] == ["Cleanup"]


def test_a_row_button_revokes_only_that_key(admin_client):

    db = admin_client.staff_db
    owner = _owner(db)
    target, other = _key(db, owner, "target"), _key(db, owner, "other")
    db.commit()

    done = admin_client.post(
        KEYS_PAGE,
        data={"revoke_one": str(target.id), "key_ids": [str(target.id), str(other.id)]},
        follow_redirects=False,
    )
    assert "section=keys" in done.headers["location"]
    db.expire_all()
    assert db.get(APIKey, target.id).is_active is False
    assert db.get(APIKey, other.id).is_active is True


def test_revoke_with_nothing_selected_revokes_nothing(admin_client):
    """The bulk button says 'selected'; with none selected it must not fall
    through to revoking everything."""

    db = admin_client.staff_db
    keys = [_key(db, _owner(db), f"keep-{n}") for n in range(2)]
    db.commit()

    done = admin_client.post(KEYS_PAGE, data={"intent": "revoke"}, follow_redirects=False)
    assert "Select+at+least+one+key" in done.headers["location"]
    db.expire_all()
    assert all(db.get(APIKey, key.id).is_active for key in keys)


def test_revoking_the_selected_keys_leaves_the_rest(admin_client):

    """Post the checkbox selection and read back all three key states."""
    db = admin_client.staff_db
    owner = _owner(db)
    a, b, c = (_key(db, owner, name) for name in ("a", "b", "c"))
    db.commit()

    admin_client.post(
        KEYS_PAGE, data={"intent": "revoke", "key_ids": [str(a.id), str(b.id)]}, follow_redirects=False
    )
    db.expire_all()
    assert [db.get(APIKey, k.id).is_active for k in (a, b, c)] == [False, False, True]


def test_notifying_is_refused_while_email_is_not_set_up(admin_client, monkeypatch):
    from app.admin import panel as admin_panel

    monkeypatch.setattr(admin_panel.outbound, "configured", lambda: False)
    db = admin_client.staff_db
    key = _key(db, _owner(db), "quiet")
    db.commit()

    done = admin_client.post(KEYS_PAGE, data={"notify_one": str(key.id)}, follow_redirects=False)
    assert "Email+is+not+set+up" in done.headers["location"]
    db.expire_all()
    assert db.get(APIKey, key.id).owner_notified_at is None


def test_each_owner_gets_one_email_listing_all_their_keys(admin_client, monkeypatch):
    """The keys named in one email must share the notice deadline recorded for that owner."""
    import datetime


    sent = _sent_to(monkeypatch)
    db = admin_client.staff_db
    owner = _owner(db)
    first, second = _key(db, owner, "first-key"), _key(db, owner, "second-key")
    db.commit()

    admin_client.post(
        KEYS_PAGE,
        data={"intent": "notify", "key_ids": [str(first.id), str(second.id)]},
        follow_redirects=False,
    )
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == owner.email
    assert "first-key" in body and "second-key" in body

    db.expire_all()
    marked = db.get(APIKey, first.id)
    deadline = marked.revoke_after.replace(tzinfo=marked.revoke_after.tzinfo or datetime.timezone.utc)
    days = (deadline - datetime.datetime.now(datetime.timezone.utc)).days
    assert marked.owner_notified_at is not None
    assert 29 <= days <= 30


def test_bulk_notifications_skip_current_notices_and_handle_missing_creation_dates(admin_client, monkeypatch):
    from datetime import timedelta

    db = admin_client.staff_db
    owner = _owner(db)
    told = _key(db, owner, "already-warned")
    stale = _key(db, owner, "needs-another-notice", used_days_ago=100)
    now = utcnow()
    told.owner_notified_at, told.revoke_after = now - timedelta(days=3), now + timedelta(days=27)
    stale.owner_notified_at, stale.revoke_after = now - timedelta(days=140), now - timedelta(days=110)
    db.flush()
    stale.created_at = None
    db.commit()
    previous_notice = told.owner_notified_at, told.revoke_after
    sent = _sent_to(monkeypatch)

    form = {"intent": "notify", "key_ids": [str(told.id), str(stale.id)]}
    first = admin_client.post(KEYS_PAGE, data=form, follow_redirects=False)
    second = admin_client.post(KEYS_PAGE, data=form, follow_redirects=False)
    assert "Told+the+owners+of+1+key" in first.headers["location"]
    assert "No+unused+keys+needed+a+new+notice" in second.headers["location"]
    assert len(sent) == 1
    assert "needs-another-notice (creation date unknown)" in sent[0][2]
    assert "already-warned" not in sent[0][2]
    db.expire_all()
    assert (told.owner_notified_at, told.revoke_after) == previous_notice


def test_a_key_is_only_marked_once_its_owners_email_went_out(admin_client, monkeypatch):
    """Otherwise a failed send could end with a key revoked without warning."""

    db = admin_client.staff_db
    reachable, unreachable = _owner(db), _owner(db)
    good, bad = _key(db, reachable, "good"), _key(db, unreachable, "bad")
    db.commit()
    _sent_to(monkeypatch, fail_for=(unreachable.email,))

    done = admin_client.post(
        KEYS_PAGE, data={"intent": "notify", "key_ids": [str(good.id), str(bad.id)]}, follow_redirects=False
    )
    assert "Could+not+email" in done.headers["location"]
    db.expire_all()
    assert db.get(APIKey, good.id).owner_notified_at is not None
    assert db.get(APIKey, bad.id).owner_notified_at is None


def test_only_keys_past_their_notice_are_revoked_as_due(admin_client):
    import datetime


    now = datetime.datetime.now(datetime.timezone.utc)
    db = admin_client.staff_db
    owner = _owner(db)
    overdue, waiting = _key(db, owner, "overdue"), _key(db, owner, "waiting")
    day = datetime.timedelta(days=1)
    overdue.owner_notified_at, overdue.revoke_after = now - 31 * day, now - day
    waiting.owner_notified_at, waiting.revoke_after = now - 5 * day, now + 25 * day
    db.commit()

    assert "due for revocation" in admin_client.get(KEYS_PAGE).text
    admin_client.post(KEYS_PAGE, data={"intent": "revoke_due"}, follow_redirects=False)
    db.expire_all()
    assert db.get(APIKey, overdue.id).is_active is False
    assert db.get(APIKey, waiting.id).is_active is True


def test_keys_past_their_notice_are_switched_off_without_anyone_pressing_a_button(admin_client):
    """Only overdue notices produce a revocation entry attributed to the scheduled job."""
    import datetime

    from app.admin import janitor
    from app.models import AdminAction

    now = datetime.datetime.now(datetime.timezone.utc)
    day = datetime.timedelta(days=1)
    db = admin_client.staff_db
    owner = _owner(db)
    overdue = _key(db, owner, "overdue")
    waiting = _key(db, owner, "waiting")
    used_since = _key(db, owner, "used-since", used_days_ago=2)
    never_told = _key(db, owner, "never-told")
    overdue.owner_notified_at, overdue.revoke_after = now - 31 * day, now - day
    waiting.owner_notified_at, waiting.revoke_after = now - 5 * day, now + 25 * day
    used_since.owner_notified_at, used_since.revoke_after = now - 31 * day, now - day
    db.commit()

    revoked = janitor.revoke_due_keys(db)

    assert [name for _id, name in revoked] == ["overdue"]
    db.expire_all()
    assert db.get(APIKey, overdue.id).is_active is False
    assert db.get(APIKey, waiting.id).is_active is True
    assert db.get(APIKey, used_since.id).is_active is True
    assert db.get(APIKey, never_told.id).is_active is True

    trail = db.query(AdminAction).filter(AdminAction.row_id == str(overdue.id)).one()
    assert trail.admin_email == janitor.AUTOMATIC
    assert trail.changes == {"is_active": False, "revoked_from": "notice period ended"}


def test_with_nothing_due_the_automatic_revoke_does_nothing(admin_client):
    from app.admin import janitor
    from app.models import AdminAction

    db = admin_client.staff_db
    _key(db, _owner(db), "fine")
    db.commit()

    assert janitor.revoke_due_keys(db) == []
    assert db.query(AdminAction).filter(AdminAction.model == "APIKey").count() == 0


@pytest.mark.parametrize(("intent", "field"), [
    ("revoke_all", "last_used_at"),
    ("revoke_due", "revoke_after"),
    ("automatic", "revoke_after"),
])
def test_revocation_checks_key_state_when_the_update_runs(admin_client, intent, field):
    """A new use or a renewed deadline committed before the update must win."""
    from datetime import timedelta

    from sqlalchemy import event, update

    from app.admin import janitor
    from app.models import AdminAction

    db = admin_client.staff_db
    owner = _owner(db)
    changed, overdue = _key(db, owner, "changed"), _key(db, owner, "overdue")
    now = utcnow()
    for key in (changed, overdue):
        key.owner_notified_at, key.revoke_after = now - timedelta(days=31), now - timedelta(days=1)
    db.commit()
    changed_id, overdue_id = changed.id, overdue.id
    refreshed = False

    def refresh_before_write(connection, statement, *args):
        nonlocal refreshed
        if not refreshed and getattr(statement, "is_update", False) and statement.table.name == APIKey.__tablename__:
            refreshed = True
            moment = now if field == "last_used_at" else now + timedelta(days=30)
            connection.execute(update(APIKey).where(APIKey.id == changed_id).values({field: moment}))

    engine = db.get_bind().engine
    event.listen(engine, "before_execute", refresh_before_write)
    try:
        if intent == "automatic":
            assert janitor.revoke_due_keys(db) == [(str(overdue_id), "overdue")]
        else:
            response = admin_client.post(KEYS_PAGE, data={"intent": intent}, follow_redirects=False)
            assert "Revoked+1+unused+key" in response.headers["location"]
    finally:
        event.remove(engine, "before_execute", refresh_before_write)

    assert refreshed
    db.expire_all()
    assert db.get(APIKey, changed_id).is_active is True
    assert db.get(APIKey, overdue_id).is_active is False
    assert db.query(AdminAction).filter_by(row_id=str(changed_id)).count() == 0
    assert db.query(AdminAction).filter_by(row_id=str(overdue_id)).count() == 1


def test_an_automatic_audit_failure_leaves_the_key_active(admin_client):
    from datetime import timedelta

    from sqlalchemy import event

    from app.admin import janitor
    from app.models import AdminAction

    db = admin_client.staff_db
    key = _key(db, _owner(db), "overdue")
    now = utcnow()
    key.owner_notified_at, key.revoke_after = now - timedelta(days=31), now - timedelta(days=1)
    db.commit()
    key_id = key.id

    def fail_audit_insert(mapper, connection, target):
        raise RuntimeError("audit write failed")

    event.listen(AdminAction, "before_insert", fail_audit_insert)
    try:
        with pytest.raises(RuntimeError, match="audit write failed"):
            janitor.revoke_due_keys(db)
    finally:
        event.remove(AdminAction, "before_insert", fail_audit_insert)
    db.rollback()
    assert db.get(APIKey, key_id).is_active is True
    assert db.query(AdminAction).filter_by(row_id=str(key_id)).count() == 0


def test_reactivating_a_key_clears_its_old_notice(admin_client):
    from datetime import timedelta

    from app.admin import janitor

    db = admin_client.staff_db
    key = _key(db, _owner(db), "restored")
    now = utcnow()
    key.is_active = False
    key.owner_notified_at, key.revoke_after = now - timedelta(days=31), now - timedelta(days=1)
    db.commit()

    saved = admin_client.post(
        f"/admin/api-key/edit/{key.id}", data={"is_active": "y"}, follow_redirects=False,
    )
    assert saved.status_code in (302, 303), saved.text
    db.refresh(key)
    assert key.is_active is True
    assert key.owner_notified_at is None
    assert key.revoke_after is None
    assert janitor.revoke_due_keys(db) == []


def test_using_a_key_after_its_notice_cancels_the_notice():
    import datetime
    import types

    from app.admin import janitor

    now = datetime.datetime.now(datetime.timezone.utc)
    key = types.SimpleNamespace(
        owner_notified_at=now - datetime.timedelta(days=10),
        last_used_at=now - datetime.timedelta(days=2),
        revoke_after=now - datetime.timedelta(days=1),
    )
    assert janitor.notice_is_current(key) is False
    assert janitor.is_due(key, now) is False


def _reviewed_accounts(admin_client):
    """Use the review values from the page the staff member actually saw."""
    import re

    page = admin_client.get("/admin/account-trash").text
    reviews = {}
    for row in page.split("</tr>"):
        review = re.search(r'data-review="([^"]+)"', row)
        if review:
            key = re.search(r'type="checkbox" value="([^"]+)"', row).group(1)
            reviews[f"review_{key}"] = review.group(1)
    return reviews


def _trash_post(admin_client, intent, accounts, query="", reviewed=None):
    """Submit the selected accounts through the staff trash form."""
    form = {"intent": intent, "row_ids": [str(a.id) for a in accounts]}
    if intent == "delete":
        form.update(_reviewed_accounts(admin_client) if reviewed is None else reviewed)
    return admin_client.post(f"/admin/account-trash{query}", data=form, follow_redirects=False)


@pytest.mark.parametrize("url", ["/admin/user/list", "/admin/account-trash"])
def test_account_dates_and_filters_share_utc_boundaries(admin_client, monkeypatch, url):
    from datetime import datetime, timedelta, timezone

    now = datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc)
    monkeypatch.setattr(panel, "utcnow", lambda: now)
    db = admin_client.staff_db
    ages = [*range(9), 30, 31]
    for days in ages:
        user = _account(db, f"day{days}@example.org")
        user.tier = "pro"
        user.created_at = now.replace(minute=0) - timedelta(days=days)
        user.last_login_at = user.created_at if days != 8 else None
    db.commit()

    page = admin_client.get(url, params={"plan": "pro", "sortBy": "created_at", "sort": "desc"}).text
    body = page.split("<tbody>")[1].split("</tbody>")[0]
    assert 'title="2026-12-31 00:00 UTC"' in body
    for label in ("Today", "Yesterday", *(f"{n} days ago" for n in range(2, 7)), "1 week ago"):
        assert body.count(f">{label}</time>") == 2
    assert ">2026-12-24</time>" in body
    assert ">Never</td>" in body
    assert body.index("day0@example.org") < body.index("day8@example.org")

    def matches(**params):
        page = admin_client.get(url, params={"plan": "pro", **params})
        assert page.status_code == 200
        return [i for i in ages if f"day{i}@example.org" in page.text]

    assert matches(joined="today", last_login="today") == [0]
    assert matches(last_login="never") == [8]
    assert matches(joined="week") == matches(last_login="week") == list(range(8))
    assert matches(joined="month") == [*range(9), 30]
    assert matches(last_login="month") == [*range(8), 30]
    assert matches(joined="older_month") == matches(last_login="older_month") == [31]


def test_account_date_choices_and_user_details(admin_client, monkeypatch):
    import re
    from datetime import datetime, timedelta, timezone

    now = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(panel, "utcnow", lambda: now)
    db = admin_client.staff_db
    user = _account(db, "recent@example.org")
    user.created_at = now - timedelta(days=7)
    user.last_login_at = now - timedelta(days=1)
    db.commit()
    details = admin_client.get(f"/admin/user/details/{user.id}").text
    assert ">1 week ago</time>" in details and ">Yesterday</time>" in details
    _trash_post(admin_client, "trash", [user])
    choices = ["Today", "Within a week", "Over 30 days", "Within 30 days"]
    for url, prefix in [("/admin/user/list", ""), ("/admin/account-trash", ""), ("/admin/account-trash", "trash_")]:
        page = admin_client.get(url).text
        for field in ("joined", "last_login"):
            menu = page.split(f'<select name="{prefix}{field}"')[1].split("</select>")[0]
            labels = re.findall(r'<option(?![^>]*hidden)[^>]*>([^<]+)</option>', menu)
            assert labels == (["Never signed in"] if field == "last_login" else []) + choices
        if prefix:
            row = page.split("<tbody>")[1].split("</tbody>")[0]
            assert ">1 week ago</time>" in row and ">Yesterday</time>" in row


@pytest.mark.parametrize("url", ["/admin/user/list", "/admin/account-trash"])
def test_account_lists_sort_underlying_values_with_never_last(admin_client, url):
    from datetime import timedelta

    db = admin_client.staff_db
    early, late, never = [_account(db, f"{name}@sample.test") for name in ("first", "second", "third")]
    early.tier = "pro"
    late.tier = "free"
    never.tier = "enterprise"
    late.last_login_at = utcnow()
    early.last_login_at = late.last_login_at - timedelta(minutes=5)
    db.commit()

    def order(field, direction):
        search = "search" if url.endswith("/list") else "q"
        page = admin_client.get(url, params={search: "SAMPLE.TEST", "sortBy": field, "sort": direction})
        assert page.status_code == 200
        body = page.text.split("<tbody>")[1].split("</tbody>")[0]
        return sorted([early, late, never], key=lambda user: body.index(user.email))

    assert order("tier", "asc") == [never, late, early]
    assert order("tier", "desc") == [early, late, never]
    assert order("last_login_at", "desc") == [late, early, never]
    assert order("last_login_at", "asc") == [early, late, never]
    for bad in ({"sortBy": "password_hash"}, {"joined": "never"}, {"last_login": "invalid"}):
        assert admin_client.get(url, params=bad).status_code == 400


def test_user_filters_respect_viewer_access_and_literal_search(admin_client):
    db = admin_client.staff_db
    viewer = create_staff(db, "viewer@example.org", "viewer")
    _account(db, "one_two@example.org")
    _account(db, "oneXtwo@example.org")
    use_session(admin_client, db, viewer.email)
    page = admin_client.get("/admin/user/list", params={"search": "ONE_T", "plan": "free"})
    assert page.status_code == 200
    assert 'aria-label="View one_two@example.org"' in page.text
    assert "oneXtwo@example.org" not in page.text
    assert "/admin/user/edit/" not in page.text
    assert admin_client.get("/admin/account-trash").status_code == 403


@pytest.mark.parametrize("trash", [False, True])
def test_filter_accounts_without_a_plan(admin_client, trash):
    db = admin_client.staff_db
    missing = _account(db, "missing@example.org")
    named = _account(db, "named@example.org")
    missing.tier = None
    named.tier = "none"
    db.commit()
    if trash:
        _trash_post(admin_client, "trash", [missing, named])
    for url, key in [("/admin/user/list", "plan"), ("/admin/account-trash", "trash_plan" if trash else "plan")]:
        page = admin_client.get(url, params={key: "_none"}).text
        assert 'value="_none" selected>No plan</option>' in page
        assert "missing@example.org" in page and "named@example.org" not in page
        named_only = admin_client.get(url, params={key: "none"}).text
        assert "named@example.org" in named_only and "missing@example.org" not in named_only


def test_account_trash_filters_are_independent_and_survive_post(admin_client):
    from urllib.parse import parse_qs, urlsplit

    db = admin_client.staff_db
    one = _account(db, "before@example.org")
    two = _account(db, "second@example.org")
    other = _account(db, "after@example.org")
    one.tier = two.tier = "pro"
    two.last_login_at = utcnow()
    db.commit()
    _trash_post(admin_client, "trash", [one, two])
    query = "?trash_plan=pro&trash_last_login=never&trash_sortBy=tier&q=AFTER&plan=free&sortBy=created_at"
    page = admin_client.get("/admin/account-trash" + query).text
    assert "before@example.org" in page and "second@example.org" not in page
    assert "after@example.org" in page
    assert 'name="trash_plan" value="pro"' in page
    assert 'name="q" value="AFTER"' in page
    assert admin_client.get("/admin/account-trash?trash_q=not-found").text.count("No accounts match") == 1
    done = _trash_post(admin_client, "trash", [other], query=query)
    params = parse_qs(urlsplit(done.headers["location"]).query)
    assert params.pop("notice_kind") == ["success"]
    params.pop("notice")
    assert params == parse_qs(query[1:])


def test_trash_filters_and_sorts_before_paginating(admin_client, monkeypatch):
    monkeypatch.setattr(panel.AccountTrashView, "PICK_LIMIT", 1)
    db = admin_client.staff_db
    for name in ("aaa", "bbb", "ccc"):
        _account(db, f"{name}@sample.test")
    _account(db, "zzz@unrelated.test")
    url = "/admin/account-trash?q=sample.test&sortBy=email&sort=desc"
    first = admin_client.get(url).text
    assert "ccc@sample.test" in first and "bbb@sample.test" not in first
    assert "1 shown of 3" in " ".join(first.split())
    second = admin_client.get(url + "&page=2").text
    assert "bbb@sample.test" in second and "ccc@sample.test" not in second
    assert "aaa@sample.test" in admin_client.get(url + "&page=5").text


def test_trash_selection_respects_grants_and_protects_staff(admin_client):
    db = admin_client.staff_db
    member = create_staff(db, "deleter@example.org", "admin")
    user = _account(db, "retired@example.org")
    _trash_post(admin_client, "trash", [user])
    page = admin_client.get("/admin/account-trash").text
    assert 'aria-label="Select deleter@example.org" disabled' in page
    _grant(admin_client, single=[("delete_accounts", member)])
    use_session(admin_client, db, member.email)
    page = admin_client.get("/admin/account-trash").text
    assert 'data-action="delete"' in page
    assert 'data-action="restore"' not in page and 'data-action="trash"' not in page
    assert "notice_kind=error" in _trash_post(admin_client, "restore", [user]).headers["location"]
    db.expire_all()
    assert db.get(User, user.id).trashed_at is not None


def test_trashing_locks_an_account_out_and_deletes_nothing(admin_client):
    """A trash action must invalidate sessions while retaining workspace data and its audit record."""
    from app.models import AdminAction, Workspace

    db = admin_client.staff_db
    user = _account(db, email="to-the-trash@example.com")
    workspace = _workspace(db, "trashed-owner-lab")
    workspace.created_by = user.id
    before = user.token_version or 0
    db.commit()

    done = _trash_post(admin_client, "trash", [user])
    assert "notice_kind=success" in done.headers["location"]

    db.expire_all()
    trashed = db.get(User, user.id)
    assert trashed.trashed_at is not None
    assert trashed.trashed_by == "staff@example.com"
    assert trashed.is_active is False
    assert trashed.token_version == before + 1
    assert db.get(Workspace, workspace.id) is not None
    entry = db.query(AdminAction).filter(AdminAction.row_id == str(user.id)).one()
    assert entry.changes == {"trashed": True, "email": "to-the-trash@example.com"}

    page = admin_client.get("/admin/account-trash").text
    assert page.count("to-the-trash@example.com") >= 1
    assert "1 in the trash" in page


def test_restoring_puts_an_account_back(admin_client):

    """Restoring an active account removes its trash metadata and restores access."""
    db = admin_client.staff_db
    user = _account(db, email="back-again@example.com")
    _trash_post(admin_client, "trash", [user])

    done = _trash_post(admin_client, "restore", [user])
    assert "notice_kind=success" in done.headers["location"]

    db.expire_all()
    back = db.get(User, user.id)
    assert back.trashed_at is None and back.trashed_by is None
    assert back.is_active is True
    assert "The trash is empty." in admin_client.get("/admin/account-trash").text


def test_the_trash_list_marks_accounts_that_will_be_due_on_restore(admin_client):
    import datetime

    from app import account_deletion

    db = admin_client.staff_db
    user = _account(db, email="pending-when-trashed@example.com")
    user.deletion_requested_at = utcnow() - datetime.timedelta(days=account_deletion.GRACE_DAYS + 1)
    db.commit()
    _trash_post(admin_client, "trash", [user])

    page = admin_client.get("/admin/account-trash").text
    assert "Already due for deletion on restore" in page


def test_an_account_can_only_be_deleted_from_the_trash(admin_client):

    db = admin_client.staff_db
    user = _account(db, email="not-trashed-yet@example.com")

    done = _trash_post(admin_client, "delete", [user])
    assert "notice_kind=error" in done.headers["location"]
    db.expire_all()
    assert db.get(User, user.id) is not None


@pytest.mark.parametrize("change", ["added", "removed", "renamed", "missing review"])
def test_delete_requires_the_reviewed_workspace_impact(admin_client, monkeypatch, change):
    from app import account_deletion
    from app.models import AdminAction

    db = admin_client.staff_db
    user = _account(db, "reviewed@example.org")
    workspace = _workspace(db, "sample")
    membership = Membership(user_id=user.id, workspace_id=workspace.id, role="member", status="active")
    if change != "added":
        db.add(membership)
    db.commit()
    _trash_post(admin_client, "trash", [user])
    reviewed = _reviewed_accounts(admin_client)
    if change == "added":
        db.add(membership)
    elif change == "removed":
        db.delete(membership)
    elif change == "renamed":
        workspace.slug = "new-name"
    else:
        reviewed.clear()
    db.commit()

    calls = []
    monkeypatch.setattr(account_deletion.payments, "end_now", lambda *_: calls.append("billing"))
    monkeypatch.setattr(account_deletion, "drop_workspace", lambda wid: calls.append(wid) or {"bytes": 0})
    done = _trash_post(admin_client, "delete", [user], reviewed=reviewed)
    assert "notice_kind=error" in done.headers["location"]
    assert "review+again" in done.headers["location"]
    assert calls == []
    db.expire_all()
    assert user.trashed_at and user.plot_removal_started_at is None
    assert db.query(AdminAction).filter_by(row_id=str(user.id), action="delete").count() == 0
    assert "notice_kind=success" in _trash_post(admin_client, "delete", [user]).headers["location"]


def test_bulk_removal_keeps_a_workspace_that_becomes_personal(admin_client, monkeypatch):
    from app import account_deletion

    db = admin_client.staff_db
    first = _account(db, "first@example.org")
    second = _account(db, "second@example.org")
    workspace = _workspace(db, "shared")
    for user in [first, second]:
        db.add(Membership(user_id=user.id, workspace_id=workspace.id, role="member", status="active"))
    db.commit()
    first_id, second_id, workspace_id = first.id, second.id, workspace.id
    _trash_post(admin_client, "trash", [first, second])
    monkeypatch.setattr(account_deletion, "drop_workspace", lambda _: pytest.fail("unreviewed removal"))
    result = _trash_post(admin_client, "delete", [first, second])
    assert "notice_kind=info" in result.headers["location"]
    assert "review+again" in result.headers["location"]
    db.expire_all()
    assert db.get(User, first_id) is None
    assert db.get(User, second_id).trashed_at is not None
    assert db.get(Workspace, workspace_id) is not None


def test_removal_rechecks_impact_after_relocking(admin_client, monkeypatch):
    from app import account_deletion

    db = admin_client.staff_db
    user = _account(db, "recheck@example.org")
    workspace = _workspace(db, "original")
    db.add(Membership(user_id=user.id, workspace_id=workspace.id, role="admin", status="active"))
    db.commit()
    _trash_post(admin_client, "trash", [user])
    commit = account_deletion._commit_removal_state

    def change_after_commit(session, account):
        commit(session, account)
        workspace.slug = "changed"
        db.commit()

    monkeypatch.setattr(account_deletion, "_commit_removal_state", change_after_commit)
    monkeypatch.setattr(account_deletion, "drop_workspace", lambda _: pytest.fail("unreviewed removal"))
    result = _trash_post(admin_client, "delete", [user])
    assert "review+again" in result.headers["location"]
    db.expire_all()
    assert user.plot_removal_started_at and workspace.slug == "changed"


def test_deleting_from_the_trash_removes_the_account_and_is_recorded(admin_client, monkeypatch):
    from app import account_deletion
    from app.models import AdminAction

    monkeypatch.setattr(account_deletion, "drop_workspace", lambda workspace_id: {"bytes": 0})
    db = admin_client.staff_db
    user = _account(db, email="gone-for-good@example.com")
    user_id = user.id
    _trash_post(admin_client, "trash", [user])

    done = _trash_post(admin_client, "delete", [user])
    assert "Deleted+1+account+for+good" in done.headers["location"]

    db.expire_all()
    assert db.get(User, user_id) is None
    entry = (
        db.query(AdminAction)
        .filter(AdminAction.row_id == str(user_id), AdminAction.action == "delete")
        .one()
    )
    assert entry.admin_email == "staff@example.com"
    assert entry.changes["email"] == "gone-for-good@example.com"
    assert entry.changes["reason"] == "deleted from the trash by staff"


def test_an_account_that_owns_a_shared_workspace_is_kept(admin_client):

    db = admin_client.staff_db
    owner = _account(db, email="owner-of-shared@example.com")
    member = _account(db, email="member-of-shared@example.com")
    workspace = _workspace(db, "shared-lab")
    workspace.created_by = owner.id
    db.add(Membership(user_id=owner.id, workspace_id=workspace.id, role="admin", status="active"))
    db.add(Membership(user_id=member.id, workspace_id=workspace.id, role="member", status="active"))
    db.commit()
    _trash_post(admin_client, "trash", [owner])

    page = admin_client.get("/admin/account-trash").text
    assert "Cannot be deleted yet: it owns shared-lab" in page

    done = _trash_post(admin_client, "delete", [owner])
    assert "notice_kind=error" in done.headers["location"]
    assert "still+owns+shared-lab" in done.headers["location"]
    db.expire_all()
    assert db.get(User, owner.id).plot_removal_started_at is None
    assert "notice_kind=success" in _trash_post(admin_client, "restore", [owner]).headers["location"]


@pytest.mark.parametrize("interruption", ["later workspace refused", "worker crashed", "crash before dispatch"])
def test_started_plot_removal_prevents_restore_and_can_be_retried(admin_client, monkeypatch, interruption):
    """A new request can see the removal attempt even after the first worker exits."""
    from sqlalchemy import event

    from app import account_deletion

    db = admin_client.staff_db
    owner = _account(db, email="partly-removed@example.com")
    untouched = _account(db, email="untouched@example.com")
    owner_id = owner.id
    workspace_ids = []
    for slug in ("first-workspace", "second-workspace"):
        workspace = _workspace(db, slug)
        workspace.created_by = owner_id
        db.add(Membership(user_id=owner_id, workspace_id=workspace.id, role="admin", status="active"))
        workspace_ids.append(workspace.id)
    db.commit()
    monkeypatch.setattr(account_deletion.activity, "evict_workspace", lambda *args: None)
    _trash_post(admin_client, "trash", [owner, untouched])

    attempted = []

    def drop(workspace_id):
        attempted.append(workspace_id)
        if interruption == "worker crashed":
            raise RuntimeError("worker died before recording a reply")
        if workspace_id == workspace_ids[1]:
            raise account_deletion.FilesKept("instance did not confirm")
        return {"bytes": 512}

    monkeypatch.setattr(account_deletion, "drop_workspace", drop)
    if interruption == "crash before dispatch":
        def crash_after_commit(session):
            if any(isinstance(row, User) and row.plot_removal_started_at for row in session.identity_map.values()):
                raise RuntimeError("worker died after commit")

        event.listen(panel.SessionLocal, "after_commit", crash_after_commit)
        try:
            with pytest.raises(RuntimeError, match="worker died"):
                _trash_post(admin_client, "delete", [owner])
        finally:
            event.remove(panel.SessionLocal, "after_commit", crash_after_commit)
        assert attempted == []
    elif interruption == "worker crashed":
        with pytest.raises(RuntimeError, match="worker died"):
            _trash_post(admin_client, "delete", [owner])
        assert attempted == workspace_ids[:1]
    else:
        assert "notice_kind=error" in _trash_post(admin_client, "delete", [owner]).headers["location"]
        assert attempted == workspace_ids

    db.expire_all()
    assert db.get(User, owner_id).plot_removal_started_at is not None
    assert "Plot removal has started" in admin_client.get("/admin/account-trash").text
    refused = _trash_post(admin_client, "restore", [owner, untouched])
    assert "cannot+be+restored" in refused.headers["location"]
    db.expire_all()
    assert db.get(User, owner_id).trashed_at is not None and not db.get(User, owner_id).is_active
    assert db.get(User, untouched.id).trashed_at is None and db.get(User, untouched.id).is_active

    monkeypatch.setattr(account_deletion, "drop_workspace", lambda workspace_id: {"bytes": 0})
    assert "notice_kind=success" in _trash_post(admin_client, "delete", [owner]).headers["location"]
    db.expire_all()
    assert db.get(User, owner_id) is None
    assert all(db.get(Workspace, workspace_id) is None for workspace_id in workspace_ids)


def test_a_trashed_account_cannot_be_switched_back_on_from_its_form(admin_client):

    db = admin_client.staff_db
    user = _account(db, email="form-cannot-revive@example.com")
    _trash_post(admin_client, "trash", [user])

    refused = admin_client.post(
        f"/admin/user/edit/{user.id}", data=_user_form(user), follow_redirects=False
    )
    assert refused.status_code not in (302, 303)
    db.expire_all()
    assert db.get(User, user.id).is_active is False


def test_a_user_edit_in_progress_rechecks_whether_the_account_was_trashed(admin_client):
    import asyncio

    from sqlalchemy.orm import Session
    from starlette.exceptions import HTTPException
    from starlette.requests import Request

    db = admin_client.staff_db
    user = _account(db, email="trashed-during-edit@example.com")
    user.is_active = False
    db.commit()
    request = Request({"type": "http", "session": {panel.ROLE_KEY: "superadmin"}})

    with Session(db.get_bind()) as editor:
        editing = editor.get(User, user.id)
        assert editing.trashed_at is None
        _trash_post(admin_client, "trash", [user])
        with pytest.raises(HTTPException) as refused:
            asyncio.run(panel.UserAdmin().on_model_change({"is_active": True}, editing, False, request))
        assert refused.value.status_code == 400
    db.expire_all()
    assert db.get(User, user.id).is_active is False


def test_the_trash_list_can_be_searched(admin_client):
    db = admin_client.staff_db
    _account(db, email="needle.trash@example.com")
    _account(db, email="haystack.trash@example.com")

    found = admin_client.get("/admin/account-trash?q=NEEDLE").text
    assert "needle.trash@example.com" in found
    assert "haystack.trash@example.com" not in found


@pytest.mark.parametrize("role", ["admin", "support"])
def test_only_a_superadmin_reaches_the_account_trash(admin_client, role):

    db = admin_client.staff_db
    user = _account(db, email="not-theirs-to-trash@example.com")
    member = create_staff(db, f"{role}-trash@example.com", role)
    use_session(admin_client, db, member.email)

    assert admin_client.get("/admin/account-trash").status_code == 403
    assert _trash_post(admin_client, "trash", [user]).status_code == 403
    assert "Account trash" not in admin_client.get("/admin/").text
    db.expire_all()
    assert db.get(User, user.id).trashed_at is None


def _grant(admin_client, group=(), single=()):
    """Submit role-wide and per-staff grants through the permissions form."""
    form = {"group": list(group), "single": [f"{permission}|{member.id}" for permission, member in single]}
    return admin_client.post("/admin/permissions", data=form, follow_redirects=False)


def test_trashing_and_deleting_are_granted_apart(admin_client):

    db = admin_client.staff_db
    member = create_staff(db, "trasher-admin@example.com", "admin")
    user = _account(db, email="half-granted@example.com")
    _grant(admin_client, single=[("trash_accounts", member)])
    use_session(admin_client, db, member.email)

    assert "notice_kind=success" in _trash_post(admin_client, "trash", [user]).headers["location"]
    refused = _trash_post(admin_client, "delete", [user])
    assert "notice_kind=error" in refused.headers["location"]
    db.expire_all()
    assert db.get(User, user.id) is not None
