# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Staff grants and account closures must agree on the account's current state."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Barrier

import pytest
from postgres_helpers import wait_for_db_lock
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app import account_deletion
from app.admin import panel
from app.models import AdminUser, Membership, User, Workspace
from app.routers import auth
from app.routers import workspaces as workspaces_router
from app.schemas import AccountDeletionRequest, PasswordChange
from app.schemas.workspace import OwnerTransfer
from app.security import get_password_hash


def _operator():
    return Request({"type": "http", "session": {panel.ROLE_KEY: "superadmin"}})


@pytest.fixture(params=["new", "returning"])
def candidate(postgres_sessions, request):
    with postgres_sessions.begin() as db:
        user = User(email="colleague@example.org", username="colleague", password_hash="unused")
        db.add(user)
        db.flush()
        staff_id = None
        if request.param == "returning":
            member = AdminUser(user_id=user.id, email=user.email, role="support", is_active=False)
            db.add(member)
            db.flush()
            staff_id = member.id
        return user.id, staff_id


def _grant(candidate, sessions):
    user_id, staff_id = candidate
    view = panel.AdminUserAdmin()
    view.session_maker = sessions
    if staff_id is None:
        form = {"email": "colleague@example.org", "user_id": str(user_id), "role": "support"}
        return asyncio.run(view.insert_model(_operator(), form))
    return asyncio.run(view.update_model(_operator(), str(staff_id), {"is_active": True}))


def _close(action, user_id, sessions):
    if action == "suspend":
        view = panel.UserAdmin()
        view.session_maker = sessions
        return asyncio.run(view.update_model(_operator(), str(user_id), {"is_active": False}))
    with sessions() as db:
        if action == "trash":
            return account_deletion.trash(db, user_id, "operator@example.org")
        return account_deletion.request(db, db.get(User, user_id))


def _overlap(sessions, first, second):
    """Start the second write while the first is ready to commit, and verify it waits."""
    first_sessions = sessionmaker(bind=sessions.kw["bind"], autoflush=False)
    with ThreadPoolExecutor() as pool:
        pending = None

        @event.listens_for(first_sessions, "before_commit", once=True)
        def start_second(holder):
            nonlocal pending
            pending = pool.submit(second, sessions)
            wait_for_db_lock(holder, pending)

        first(first_sessions)
        return pending.result(timeout=5)


@pytest.mark.parametrize("action", ["deletion", "trash", "suspend"])
def test_staff_grant_waits_for_account_closure(postgres_sessions, candidate, action):
    user_id, staff_id = candidate
    with pytest.raises(HTTPException, match="No active dashboard account"):
        _overlap(postgres_sessions, partial(_close, action, user_id), partial(_grant, candidate))
    with postgres_sessions() as db:
        user = db.get(User, user_id)
        assert not user.is_active or user.deletion_requested_at is not None
        staff = db.query(AdminUser).filter_by(user_id=user_id).one_or_none()
        if staff_id is None:
            assert staff is None
        else:
            assert staff.id == staff_id and not staff.is_active


@pytest.mark.parametrize("action", ["deletion", "trash", "suspend"])
def test_account_closure_waits_for_staff_grant(postgres_sessions, candidate, action):
    user_id, _ = candidate
    refused = HTTPException if action == "suspend" else account_deletion.ActiveStaff
    with pytest.raises(refused):
        _overlap(postgres_sessions, partial(_grant, candidate), partial(_close, action, user_id))
    with postgres_sessions() as db:
        user = db.get(User, user_id)
        assert user.is_active and user.trashed_at is None and user.deletion_requested_at is None
        assert user.token_version == 0 and db.query(AdminUser).filter_by(user_id=user_id).one().is_active


def test_deletion_checks_the_session_that_submitted_the_password(postgres_sessions):
    password = "original-password"
    with postgres_sessions.begin() as db:
        user = User(email="owner@example.org", username="owner", password_hash=get_password_hash(password))
        db.add(user)
        db.flush()
        user_id = user.id

    def change_password(sessions):
        with sessions() as db:
            change = PasswordChange(current_password=password, new_password="updated-password")
            return auth.change_password(change, Response(), db, db.get(User, user_id))

    def request_deletion(sessions):
        with sessions() as db:
            body = AccountDeletionRequest(password=password)
            return auth.request_account_deletion(body, Response(), db, db.get(User, user_id))

    with pytest.raises(HTTPException) as refused:
        _overlap(postgres_sessions, change_password, request_deletion)
    assert refused.value.status_code == 409
    with postgres_sessions() as db:
        user = db.get(User, user_id)
        assert user.token_version == 1 and user.deletion_requested_at is None


def test_two_staff_edits_leave_a_superadmin_who_can_sign_in(postgres_sessions, monkeypatch):
    with postgres_sessions.begin() as db:
        admins = []
        for name in ("one", "two"):
            user = User(email=f"{name}@example.org", username=name, password_hash="unused")
            db.add(user)
            db.flush()
            member = AdminUser(user_id=user.id, email=user.email, role="superadmin")
            db.add(member)
            db.flush()
            admins.append(member.id)

    together = Barrier(2, timeout=5)
    check = panel._other_active_superadmins

    def check_together(db, member):
        together.wait()
        return check(db, member)

    monkeypatch.setattr(panel, "_other_active_superadmins", check_together)

    def stop(member):
        view = panel.AdminUserAdmin()
        view.session_maker = postgres_sessions
        try:
            asyncio.run(view.update_model(_operator(), str(member), {"is_active": False}))
        except HTTPException as exc:
            assert "last superadmin" in exc.detail
            return False
        return True

    with ThreadPoolExecutor() as pool:
        assert sorted(pool.map(stop, admins)) == [False, True]
    with postgres_sessions() as db:
        assert db.query(AdminUser).filter_by(role="superadmin", is_active=True).count() == 1


@pytest.mark.parametrize("action", ["deletion", "trash", "suspend"])
def test_ownership_transfer_waits_for_account_closure(postgres_sessions, action):
    with postgres_sessions.begin() as db:
        owner = User(email="owner@example.org", username="owner", password_hash="unused")
        member = User(email="member@example.org", username="member", password_hash="unused", tier="pro")
        db.add_all([owner, member])
        db.flush()
        workspace = Workspace(name="Shared", slug="shared-ws", created_by=owner.id)
        db.add(workspace)
        db.flush()
        db.add_all(
            [
                Membership(user_id=owner.id, workspace_id=workspace.id, role="admin", status="active"),
                Membership(user_id=member.id, workspace_id=workspace.id, role="member", status="active"),
            ]
        )
        owner_id, member_id, workspace_id = owner.id, member.id, workspace.id

    def transfer(sessions):
        with sessions() as db:
            return workspaces_router.transfer_ownership(
                workspace_id,
                OwnerTransfer(user_id=member_id),
                db.get(User, owner_id),
                db,
            )

    with pytest.raises(HTTPException) as refused:
        _overlap(postgres_sessions, partial(_close, action, member_id), transfer)
    assert refused.value.status_code == 409
    with postgres_sessions() as db:
        assert db.get(Workspace, workspace_id).created_by == owner_id
