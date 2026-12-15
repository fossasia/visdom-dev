# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0
"""The unused-key job starts with the gateway and retries a missed sweep."""

import asyncio
import contextlib
import datetime
import threading

import pytest
from sqlalchemy.orm import sessionmaker

from app import main, usage_rollup
from app.models import AdminAction, APIKey, User, utcnow


@pytest.mark.parametrize("hours", [0, 24])
def test_key_revocation_runs_only_when_enabled(monkeypatch, hours):
    """The gateway lifespan must respect the configured revocation interval."""
    started = []

    async def record(interval):
        started.append(interval)

    for setting in ("USAGE_SAMPLE_SECONDS", "RETENTION_SWEEP_HOURS", "ACCOUNT_DELETION_HOURS", "INVITE_EXPIRY_DAYS"):
        monkeypatch.setattr(main.settings, setting, 0)
    monkeypatch.setattr(main.settings, "KEY_REVOKE_HOURS", hours)
    monkeypatch.setattr(main, "_revoke_due_keys_forever", record)

    async def start_gateway():
        async with main.lifespan(main.app):
            await asyncio.sleep(0)

    asyncio.run(start_gateway())
    assert started == ([hours] if hours else [])


def test_revocation_job_retries_early_and_commits_off_the_event_loop(monkeypatch, db_session):
    """Drive the real sweep through a busy lock, a failed checkout, and a successful retry."""
    sessions = sessionmaker(bind=db_session.get_bind().engine)
    now = utcnow()
    with sessions() as db:
        owner = User(username="key-owner", email="owner@example.org", password_hash="unused")
        key = APIKey(
            owner=owner, name="unused", prefix="test", hashed_key="unused-hash",
            created_at=now - datetime.timedelta(days=60),
            owner_notified_at=now - datetime.timedelta(days=31),
            revoke_after=now - datetime.timedelta(days=1),
        )
        db.add(key)
        db.commit()
        key_id = key.id

    loop_thread = threading.get_ident()
    session_threads, lock_keys, delays = [], [], []

    @contextlib.contextmanager
    def tracked_session():
        session_threads.append(threading.get_ident())
        try:
            with sessions() as db:
                yield db
        finally:
            session_threads.append(threading.get_ident())

    def take_lock(db, key):
        assert threading.get_ident() != loop_thread
        lock_keys.append(key)
        if len(lock_keys) == 2:
            raise RuntimeError("database temporarily unavailable")
        return len(lock_keys) > 1

    async def wait(seconds):
        delays.append(seconds)
        if len(delays) == 4:
            raise asyncio.CancelledError

    monkeypatch.setattr(main, "SessionLocal", tracked_session)
    monkeypatch.setattr(main.usage_rollup, "take_tick", take_lock)
    monkeypatch.setattr(main.asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._revoke_due_keys_forever(24))

    assert delays == [main.FIRST_TICK_SECONDS] * 3 + [24 * 3600]
    assert lock_keys == [main._KEY_REVOCATION_LOCK] * 3
    assert main._KEY_REVOCATION_LOCK != usage_rollup._TICK_LOCK
    assert len(session_threads) == 6 and loop_thread not in session_threads
    with sessions() as db:
        assert db.get(APIKey, key_id).is_active is False
        assert db.query(AdminAction).filter_by(row_id=str(key_id)).one().admin_email == "automatic"
