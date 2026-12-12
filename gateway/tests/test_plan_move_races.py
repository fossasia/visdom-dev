# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Exercise plan moves across transactions in PostgreSQL's default isolation level."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from postgres_helpers import wait_for_db_lock
from starlette.datastructures import FormData

from app import payments
from app.admin import panel
from app.models import Plan, Subscription, User, utcnow


@pytest.fixture
def plan_db(postgres_sessions, monkeypatch):
    """A paid account with both staff and billing writers on the same database."""
    monkeypatch.setattr(panel, "SessionLocal", postgres_sessions)
    user_id = uuid.uuid4()
    with postgres_sessions.begin() as db:
        db.get(Plan, "pro").stripe_price_id = "price_pro"
        db.add(User(id=user_id, email="owner@example.com", username="owner", password_hash="x", tier="pro"))
    return postgres_sessions, user_id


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


@pytest.mark.parametrize("picked", [False, True], ids=["whole-plan", "ticked"])
def test_subscription_committed_while_move_waits_is_respected(plan_db, picked):
    sessions, user_id = plan_db
    with ThreadPoolExecutor() as pool, sessions() as webhook:
        webhook.get(User, user_id, with_for_update=True)
        move = pool.submit(_move, user_id, picked)
        wait_for_db_lock(webhook, move)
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
        wait_for_db_lock(mover, webhook)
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
        wait_for_db_lock(archiver, move)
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
        wait_for_db_lock(trash, move)
        trash.commit()
        kind, _ = move.result(timeout=5)
        assert kind == "info"
        assert trash.get(User, user_id).tier == "pro"
