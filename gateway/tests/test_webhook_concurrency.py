# Copyright 2017-present, The Visdom Authors
"""Locking and storage behaviour that SQLite cannot show."""

import asyncio
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import HTTPException
from postgres_helpers import wait_for_db_lock

from app.models import (
    Membership,
    User,
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    Workspace,
)
from app.routers.workspaces import approve_member
from app.services import webhook_delivery as delivery_service


def seed(db, deliveries):
    owner = User(email="owner@example.com", username="owner", password_hash="x", tier="enterprise")
    db.add(owner)
    db.flush()
    workspace = Workspace(name="w", slug="w", created_by=owner.id)
    db.add(workspace)
    db.flush()
    db.add(Membership(user_id=owner.id, workspace_id=workspace.id, role="admin"))
    endpoint = WebhookEndpoint(
        workspace_id=workspace.id,
        url="https://example.com/",
        secret_ciphertext="x",
        events=["workspace.member_joined"],
    )
    db.add(endpoint)
    db.flush()
    for number in range(deliveries):
        db.add(
            WebhookDelivery(
                endpoint_id=endpoint.id, event_id=str(number), event_type="workspace.member_joined", payload={}
            )
        )
    db.commit()
    return owner, workspace


def test_two_workers_claim_different_deliveries(postgres_sessions):
    with postgres_sessions() as db:
        seed(db, 2)

    with postgres_sessions() as holder, postgres_sessions() as other:
        locked = holder.query(WebhookDelivery).filter_by(event_id="0").with_for_update().one()

        job = delivery_service._claim_next(other)

        assert job.event_id == "1"
        assert job.id != locked.id
        assert delivery_service._claim_next(other) is None


def test_nul_free_preview_is_stored(postgres_sessions):
    with postgres_sessions() as db:
        seed(db, 1)
        job = delivery_service._claim_next(db)
        response = httpx.Response(200, stream=httpx.ByteStream(b"o\x00k"))
        body = asyncio.run(delivery_service._read_response_body(response))
        delivery_service._finalize(db, job, delivery_service._Result(http_status=200, response_body=body), 1)

        assert db.query(WebhookDeliveryAttempt).one().response_body == "ok"


def test_concurrent_approvals_queue_one_event(postgres_sessions):
    with postgres_sessions() as db:
        owner, workspace = seed(db, 0)
        joiner = User(email="joiner@example.com", username="joiner", password_hash="x")
        db.add(joiner)
        db.flush()
        db.add(Membership(user_id=joiner.id, workspace_id=workspace.id, status="pending_approval"))
        db.commit()
        owner_id, workspace_id, joiner_id = owner.id, workspace.id, joiner.id

    def approve():
        with postgres_sessions() as db:
            try:
                approve_member(workspace_id, joiner_id, db.get(User, owner_id), db)
            except HTTPException as exc:
                return exc.status_code
            return 200

    with postgres_sessions() as holder, ThreadPoolExecutor(1) as pool:
        membership = (
            holder.query(Membership).filter_by(user_id=joiner_id, workspace_id=workspace_id).with_for_update().one()
        )
        future = pool.submit(approve)
        wait_for_db_lock(holder, future)
        membership.status = "active"
        holder.commit()

        assert future.result(timeout=10) == 400

    with postgres_sessions() as db:
        assert db.query(WebhookDelivery).count() == 0
