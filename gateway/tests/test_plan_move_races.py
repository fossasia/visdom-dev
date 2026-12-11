# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Exercise plan moves across transactions in PostgreSQL's default isolation level."""

import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema
from starlette.datastructures import FormData

from app import billing, payments
from app.admin import panel
from app.database import Base
from app.models import Plan, Subscription, User, utcnow


@pytest.fixture
def plan_db(monkeypatch):
    """Give each test its own schema on an explicitly provided test database."""
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TEST_POSTGRES_URL to run the PostgreSQL plan move tests.")
    schema = f"plan_moves_{uuid.uuid4().hex}"
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-c search_path={schema} -c statement_timeout=10000"})
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine, autoflush=False)
        monkeypatch.setattr(panel, "SessionLocal", sessions)
        user_id = uuid.uuid4()
        with sessions() as db:
            billing.seed_default_plans(db)
            db.get(Plan, "pro").stripe_price_id = "price_pro"
            db.add(User(id=user_id, email="owner@example.com", username="owner", password_hash="x", tier="pro"))
            db.commit()
        yield sessions, user_id
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


def _move(user_id, picked):
    """Submit either staff move for the same account."""
    form = {"to_plan": "enterprise"}
    if picked:
        form.update(intent="move_picked", row_ids=str(user_id))
    else:
        form["from_plan"] = "pro"
    request = SimpleNamespace(session={panel.ROLE_KEY: "superadmin"})
    return panel.PlanMovesView()._move(request, FormData(form))


def _subscription(user_id):
    return {
        "id": "sub_one",
        "customer": "cus_one",
        "metadata": {"user_id": str(user_id)},
        "status": "active",
        "items": {"data": [{"price": {"id": "price_pro"}}]},
    }


def _wait_for_lock(holder, future):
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


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
def test_subscription_committed_while_move_waits_is_respected(plan_db, picked):
    sessions, user_id = plan_db
    with ThreadPoolExecutor() as pool, sessions() as webhook:
        webhook.get(User, user_id, with_for_update=True)
        move = pool.submit(_move, user_id, picked)
        _wait_for_lock(webhook, move)
        payments.record(webhook, _subscription(user_id))
        kind, message = move.result(timeout=5)
        assert kind == "info" and "Skipped 1 account" in message
        assert webhook.get(User, user_id).tier == "pro"


@pytest.mark.parametrize("known_customer", [False, True], ids=["metadata", "customer"])
def test_subscription_writer_locks_the_owner_before_settling_the_tier(plan_db, known_customer):
    sessions, user_id = plan_db
    with sessions.begin() as db:
        if known_customer:
            db.get(User, user_id).stripe_customer_id = "cus_one"
        db.add(Subscription(id="sub_one", user_id=user_id, plan_id="pro", price_id="price_pro", status="paused"))

    def resume():
        with sessions() as db:
            payments.record(db, _subscription(user_id))

    with ThreadPoolExecutor() as pool, sessions() as mover:
        user = mover.get(User, user_id, with_for_update=True)
        webhook = pool.submit(resume)
        _wait_for_lock(mover, webhook)
        user.tier = "enterprise"
        mover.commit()
        webhook.result(timeout=5)
        assert mover.get(User, user_id).tier == "pro"


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
def test_destination_archived_while_move_waits_is_refused(plan_db, picked):
    sessions, user_id = plan_db
    with ThreadPoolExecutor() as pool, sessions() as archiver:
        archiver.get(Plan, "enterprise").archived_at = utcnow()
        archiver.flush()
        move = pool.submit(_move, user_id, picked)
        _wait_for_lock(archiver, move)
        archiver.commit()
        kind, message = move.result(timeout=5)
        assert kind == "error" and "archived" in message
        assert archiver.get(User, user_id).tier == "pro"


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
def test_account_trashed_while_move_waits_keeps_its_tier(plan_db, picked):
    sessions, user_id = plan_db
    with ThreadPoolExecutor() as pool, sessions() as trash:
        trash.get(User, user_id).trashed_at = utcnow()
        trash.flush()
        move = pool.submit(_move, user_id, picked)
        _wait_for_lock(trash, move)
        trash.commit()
        kind, _ = move.result(timeout=5)
        assert kind == "info"
        assert trash.get(User, user_id).tier == "pro"
