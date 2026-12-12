# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Fixtures for tests that coordinate writes across PostgreSQL transactions."""

import os
import time
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app import billing
from app.database import Base


@pytest.fixture
def postgres_schema():
    """Use a fresh schema on the explicitly configured test database."""
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TEST_POSTGRES_URL to run the PostgreSQL transaction tests.")
    schema = f"visdom_test_{uuid.uuid4().hex}"
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-c search_path={schema} -c statement_timeout=10000"})
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def postgres_sessions(postgres_schema):
    """Create the tables and plans used by the gateway."""
    Base.metadata.create_all(postgres_schema)
    sessions = sessionmaker(bind=postgres_schema, autoflush=False)
    with sessions() as db:
        billing.seed_default_plans(db)
    return sessions


def wait_for_db_lock(holder, future):
    """Wait until PostgreSQL confirms that a transaction is blocked by this session."""
    blocked = text(
        "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted "
        "AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if holder.scalar(blocked):
            return
        assert not future.done(), f"Concurrent change finished before the lock was released: {future.result()}"
        time.sleep(0.01)
    pytest.fail("The concurrent change did not wait for the row lock.")
