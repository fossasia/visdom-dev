# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0
"""Existing workspace sockets must reauthenticate after their credentials change."""

import datetime
import uuid

import pytest

from app import account_deletion
from app.admin import activity, janitor
from app.models import APIKey, User, Workspace, utcnow


@pytest.mark.parametrize("scope", ["org", "workspace"])
def test_revoked_keys_disconnect_only_the_workspaces_they_cover(
    db_session, make_user, make_workspace, add_member, monkeypatch, scope
):
    """Two revoked keys for the same workspace must trigger only one disconnect."""
    owner, other = make_user(), make_user()
    mine = make_workspace(owner)
    shared = make_workspace(other)
    unrelated = make_workspace(other)
    add_member(other, shared, owner)
    keys = [
        APIKey(
            user_id=uuid.UUID(owner["id"]), scope=scope, name=name, prefix="test",
            hashed_key=name, created_at=utcnow() - datetime.timedelta(days=3),
        )
        for name in ("one", "two")
    ]
    if scope == "workspace":
        for key in keys:
            key.workspaces = [db_session.get(Workspace, uuid.UUID(shared["id"]))]
    db_session.add_all(keys)
    db_session.commit()
    closed = []

    def disconnect(slug, reason):
        assert all(not key.is_active for key in keys)
        closed.append(slug)

    monkeypatch.setattr(activity, "evict_workspace", disconnect)
    assert len(janitor.revoke_unused_keys(db_session)) == 2
    expected = [mine["slug"], shared["slug"]] if scope == "org" else [shared["slug"]]
    assert sorted(closed) == sorted(expected)
    assert unrelated["slug"] not in closed


def test_trashing_disconnects_all_workspaces_the_account_can_use(
    db_session, make_user, make_workspace, add_member, monkeypatch
):
    """Include shared workspaces where the trashed account is a member."""
    owner, other = make_user(), make_user()
    mine = make_workspace(owner)
    shared = make_workspace(other)
    make_workspace(other)
    add_member(other, shared, owner)
    user = db_session.get(User, uuid.UUID(owner["id"]))
    closed = []

    def disconnect(slug, reason):
        assert user.trashed_at is not None
        closed.append(slug)

    monkeypatch.setattr(activity, "evict_workspace", disconnect)
    assert account_deletion.trash(db_session, user.id, other["email"])
    assert sorted(closed) == sorted([mine["slug"], shared["slug"]])
