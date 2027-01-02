# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Exercise concurrent invite acceptance in PostgreSQL's default isolation level."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from postgres_helpers import wait_for_db_lock

from app.models import Membership, User, Workspace, utcnow
from app.routers import workspaces
from app.usage import invites_waiting, members_used


@pytest.fixture
def pending_invite(postgres_sessions):
    """A workspace with one owner and one pending member invite."""
    owner_id = uuid.uuid4()
    invitee_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    with postgres_sessions.begin() as db:
        db.add(User(id=owner_id, email="owner@example.com", username="owner", password_hash="x", tier="enterprise"))
        db.add(User(id=invitee_id, email="invitee@example.com", username="invitee", password_hash="x", tier="free"))
        db.flush()
        db.add(Workspace(id=workspace_id, name="Race", slug="race-ws", created_by=owner_id))
        db.flush()
        db.add(Membership(user_id=owner_id, workspace_id=workspace_id, role="admin", status="active"))
        db.add(
            Membership(
                user_id=invitee_id,
                workspace_id=workspace_id,
                role="member",
                status="pending_acceptance",
                invited_at=utcnow(),
            )
        )
    return postgres_sessions, owner_id, invitee_id, workspace_id


def _accept_in_new_session(sessions, workspace_id, user_id):
    with sessions() as db:
        user = db.get(User, user_id)
        try:
            return workspaces.accept_invite(workspace_id, current_user=user, db=db)
        except HTTPException as exc:
            return exc


def test_concurrent_accept_creates_one_membership_and_one_seat(pending_invite, monkeypatch):
    sessions, owner_id, invitee_id, workspace_id = pending_invite
    real_refuse_if_full = workspaces.refuse_if_full
    concurrent = []

    with ThreadPoolExecutor(max_workers=1) as pool, sessions() as first_db:
        def start_second_while_locked(db, owner_user):
            if db is first_db:
                future = pool.submit(_accept_in_new_session, sessions, workspace_id, invitee_id)
                concurrent.append(future)
                wait_for_db_lock(db, future)
            return real_refuse_if_full(db, owner_user)

        monkeypatch.setattr(workspaces, "refuse_if_full", start_second_while_locked)
        first_user = first_db.get(User, invitee_id)
        first_result = workspaces.accept_invite(workspace_id, current_user=first_user, db=first_db)
        assert len(concurrent) == 1
        second_result = concurrent[0].result(timeout=5)

    assert first_result.status == "active"
    assert isinstance(second_result, HTTPException)
    assert second_result.status_code == 400
    assert second_result.detail == "There's no pending invite for you to accept in this workspace."

    # A subsequent retry after both finish returns the same already-accepted response.
    retry_result = _accept_in_new_session(sessions, workspace_id, invitee_id)
    assert isinstance(retry_result, HTTPException)
    assert retry_result.status_code == 400
    assert retry_result.detail == "There's no pending invite for you to accept in this workspace."

    with sessions() as checker:
        memberships = (
            checker.query(Membership)
            .filter(Membership.workspace_id == workspace_id, Membership.user_id == invitee_id)
            .all()
        )
        assert len(memberships) == 1
        assert memberships[0].status == "active"
        owner = checker.get(User, owner_id)
        assert members_used(checker, owner) == 1
        assert invites_waiting(checker, owner) == 0
