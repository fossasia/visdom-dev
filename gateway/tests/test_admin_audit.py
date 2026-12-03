# Copyright 2017-present, The Visdom Authors
"""The staff audit backend records useful changes without exposing secrets."""

import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.admin import audit
from app.database import SessionLocal
from app.models import AdminAction


def _backend():
    return audit.StaffAuditBackend(SessionLocal, "admin_id", "admin_email")


def _entry(**overrides):
    values = {
        "action": "update",
        "identity": "Workspace",
        "pk": uuid.uuid4(),
        "timestamp": datetime(2026, 12, 3, tzinfo=timezone.utc),
        "changes": {"name": "New name"},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _request(audit_before=None, **session):
    state = SimpleNamespace()
    if audit_before is not None:
        state.audit_before = audit_before
    return SimpleNamespace(state=state, session=session)


def _capture_base_log(monkeypatch):
    calls = []

    async def base_log(self, entry, request):
        calls.append((entry, request))

    monkeypatch.setattr(audit.DBAuditBackend, "log", base_log)
    return calls


def test_update_keeps_only_changed_fields_and_safe_previous_values(monkeypatch):
    calls = _capture_base_log(monkeypatch)
    backend = _backend()
    entry = _entry(
        changes={
            "name": "Updated workspace",
            "is_active": True,
            "password_hash": "new-hash",
        }
    )
    request = _request(
        {"name": "Old workspace", "is_active": True, "password_hash": "old-hash"}
    )

    asyncio.run(backend.log(entry, request))

    assert entry.changes == {
        "name": "Updated workspace",
        "password_hash": "new-hash",
        "was": {"name": "Old workspace"},
    }
    assert calls == [(entry, request)]


def test_update_with_no_changed_fields_is_not_written(monkeypatch):
    calls = _capture_base_log(monkeypatch)
    entry = _entry(changes={"name": "Same name", "is_active": True})
    request = _request({"name": "Same name", "is_active": True})

    asyncio.run(_backend().log(entry, request))

    assert calls == []


@pytest.mark.parametrize("action", ["create", "delete"])
def test_non_update_actions_are_forwarded_without_diffing(monkeypatch, action):
    calls = _capture_base_log(monkeypatch)
    entry = _entry(action=action, changes={"name": "New name"})
    request = _request({"name": "Old name"})

    asyncio.run(_backend().log(entry, request))

    assert entry.changes == {"name": "New name"}
    assert calls == [(entry, request)]


def test_update_without_a_previous_snapshot_is_forwarded_unchanged(monkeypatch):
    calls = _capture_base_log(monkeypatch)
    entry = _entry(changes={"name": "New name"})
    request = _request()

    asyncio.run(_backend().log(entry, request))

    assert entry.changes == {"name": "New name"}
    assert calls == [(entry, request)]


def test_get_actor_reads_the_configured_session_key():
    backend = audit.StaffAuditBackend(SessionLocal, "admin_user", "admin_email")
    request = _request(
        admin_user="staff-123",
        admin_id="wrong-staff",
        admin_email="staff@example.com",
    )

    assert asyncio.run(backend.get_actor(request)) == "staff-123"


def test_build_row_attributes_actor_and_serialises_changes():
    actor = uuid.uuid4()
    row_id = uuid.uuid4()
    timestamp = datetime(2026, 12, 3, tzinfo=timezone.utc)
    entry = _entry(
        identity="Workspace",
        pk=row_id,
        timestamp=timestamp,
        changes={
            "name": "Updated",
            "password_hash": "must-not-be-stored",
            "metadata": {"api_token": "also-secret", "visible": "yes"},
        },
    )
    request = _request(admin_id=str(actor), admin_email="staff@example.com")

    row = _backend().build_row(entry, actor, request)

    assert isinstance(row, AdminAction)
    assert row.admin_id == str(actor)
    assert row.admin_email == "staff@example.com"
    assert row.action == "update"
    assert row.model == "Workspace"
    assert row.row_id == str(row_id)
    assert row.created_at == timestamp
    assert row.changes == {
        "name": "Updated",
        "password_hash": "[redacted]",
        "metadata": {"api_token": "[redacted]", "visible": "yes"},
    }


def test_build_row_allows_missing_actor_and_row_id():
    entry = _entry(pk=None, changes=None)
    request = _request(admin_email=None)

    row = _backend().build_row(entry, None, request)

    assert row.admin_id is None
    assert row.admin_email is None
    assert row.row_id is None
    assert row.changes is None


@pytest.mark.parametrize(
    "key",
    ["password", "password_hash", "hashed_key", "refresh_token", "client_secret"],
)
def test_secret_field_names_are_detected_case_insensitively(key):
    assert audit._is_secret(key)
    assert audit._is_secret(key.upper())


def test_plain_serialisation_handles_nested_values_and_non_json_types():
    identifier = uuid.uuid4()
    created_at = datetime(2026, 12, 3, tzinfo=timezone.utc)
    value = {
        "id": identifier,
        "created_at": created_at,
        "items": (1, "two", {"access_token": "hidden", "label": "visible"}),
        "none": None,
        "enabled": True,
    }

    result = audit._plain(value)

    assert result == {
        "id": str(identifier),
        "created_at": str(created_at),
        "items": [1, "two", {"access_token": "[redacted]", "label": "visible"}],
        "none": None,
        "enabled": True,
    }


def test_serialisable_returns_none_for_empty_changes():
    assert audit._serialisable(None) is None
    assert audit._serialisable({}) is None


def test_remember_captures_previous_values_for_an_update():
    model = SimpleNamespace(name="Old name", is_active=True, role="support")
    request = SimpleNamespace(state=SimpleNamespace())

    audit.remember(request, {"name": "New name", "is_active": False}, model, False)

    assert request.state.audit_before == {"name": "Old name", "is_active": True}


def test_remember_marks_created_records_as_having_no_previous_values():
    request = SimpleNamespace(state=SimpleNamespace())

    audit.remember(request, {"name": "New name"}, SimpleNamespace(name="New name"), True)

    assert request.state.audit_before is None


def test_remember_ignores_requests_without_state():
    audit.remember(SimpleNamespace(), {"name": "New name"}, SimpleNamespace(name="Old name"), False)
