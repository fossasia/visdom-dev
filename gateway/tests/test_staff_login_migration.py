# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Check existing staff records across an upgrade from either migration history."""

import os
import uuid
from pathlib import Path

import bcrypt
import pytest
from alembic.config import Config
from sqlalchemy import inspect, text

from alembic import command
from app.config import settings


@pytest.mark.parametrize("previous", ["f5a892e41cb7", "a2946b7c802f"], ids=["account-trash", "staff-login"])
def test_staff_login_upgrade_and_rollback(postgres_schema, monkeypatch, previous):
    with postgres_schema.connect() as db:
        schema = db.scalar(text("select current_schema()"))
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    monkeypatch.setattr(settings, "DATABASE_URL", os.environ["TEST_POSTGRES_URL"])
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, previous)

    add_staff = text("INSERT INTO admin_users (id, email, password_hash) VALUES (:id, :email, :hash)")
    old_hash = bcrypt.hashpw(b"existing-console-password", bcrypt.gensalt(rounds=4)).decode()
    with postgres_schema.begin() as db:
        db.execute(add_staff, {"id": uuid.uuid4(), "email": "existing@example.org", "hash": old_hash})
        if previous == "a2946b7c802f":
            db.execute(add_staff, {"id": uuid.uuid4(), "email": "early-link@example.org", "hash": None})

    command.upgrade(config, "head")
    with postgres_schema.begin() as db:
        columns = {col["name"] for col in inspect(db).get_columns("users")}
        assert {"active_before_trash", "plot_removal_started_at"} <= columns
        existing = text("SELECT user_id, password_hash FROM admin_users WHERE email='existing@example.org'")
        staff = db.execute(existing).one()
        assert staff.user_id is None and staff.password_hash == old_hash
        if previous == "a2946b7c802f":
            early = db.scalar(text("SELECT password_hash FROM admin_users WHERE email='early-link@example.org'"))
            assert not bcrypt.checkpw(b"existing-console-password", early.encode())
        db.execute(add_staff, {"id": uuid.uuid4(), "email": "new@example.org", "hash": None})

    command.downgrade(config, "b7f2e4a9c613")
    with postgres_schema.connect() as db:
        hashes = dict(db.execute(text("SELECT email, password_hash FROM admin_users")).tuples().all())
        assert hashes["existing@example.org"] == old_hash
        new_hash = hashes["new@example.org"].encode()
        assert not bcrypt.checkpw(b"existing-console-password", new_hash)
