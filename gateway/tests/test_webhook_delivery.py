# Copyright 2017-present, The Visdom Authors
import asyncio
import gzip
import uuid
from datetime import timedelta

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base
from app.models import WebhookDelivery, WebhookDeliveryAttempt, WebhookEndpoint, utcnow
from app.routers import webhooks
from app.services import webhook_delivery as delivery_service
from app.services import webhook_security


@pytest.fixture
def delivery_environment(monkeypatch):
    monkeypatch.setattr(
        settings,
        "WEBHOOK_ENCRYPTION_KEY",
        Fernet.generate_key().decode(),
    )
    monkeypatch.setattr(webhooks, "validate_webhook_url", lambda url: True)

    async def resolve(url, semaphore):
        return httpx.URL(url).host, 443, ["93.184.216.34"]

    monkeypatch.setattr(delivery_service, "async_resolve_webhook_url", resolve)


class Stream(httpx.AsyncByteStream):
    """An unread body, as a real transport returns it."""

    def __init__(self, *chunks):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


def reply(status, body=b"", headers=None):
    return httpx.Response(status, stream=Stream(body), headers=headers)


def test_retry_delay_uses_exponential_backoff():
    assert delivery_service._retry_delay(1) == 30
    assert delivery_service._retry_delay(2) == 60
    assert delivery_service._retry_delay(3) == 120
    assert delivery_service._retry_delay(4) == 240


def test_retry_delay_has_maximum_limit():
    assert (
        delivery_service._retry_delay(10)
        == delivery_service.MAX_RETRY_SECONDS
    )


def test_enqueue_event_creates_delivery(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
):
    user = make_user()
    workspace = make_workspace(user)

    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["workspace.member_joined"],
        },
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text

    from uuid import UUID

    created = delivery_service.enqueue_event(
        db_session,
        UUID(workspace["id"]),
        "workspace.member_joined",
        {"user_id": user["id"]},
        event_id="event-test-001",
    )

    assert created == 1

    queued = (
        db_session.query(WebhookDelivery)
        .filter_by(event_id="event-test-001")
        .first()
    )

    assert queued is not None
    assert queued.status == "pending"
    assert queued.attempt_count == 0


def test_enqueue_event_ignores_duplicate_event(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
):
    user = make_user()
    workspace = make_workspace(user)

    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["workspace.member_joined"],
        },
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text

    from uuid import UUID

    workspace_id = UUID(workspace["id"])

    first = delivery_service.enqueue_event(
        db_session,
        workspace_id,
        "workspace.member_joined",
        {"user_id": user["id"]},
        event_id="duplicate-event-001",
    )

    second = delivery_service.enqueue_event(
        db_session,
        workspace_id,
        "workspace.member_joined",
        {"user_id": user["id"]},
        event_id="duplicate-event-001",
    )

    assert first == 1
    assert second == 0

    count = (
        db_session.query(WebhookDelivery)
        .filter_by(event_id="duplicate-event-001")
        .count()
    )
    assert count == 1


def test_unsupported_event_is_rejected(db_session):
    with pytest.raises(ValueError, match="Unsupported webhook event"):
        delivery_service.enqueue_event(
            db_session,
            __import__("uuid").uuid4(),
            "unknown.event",
            {},
        )


def test_event_id_longer_than_limit_is_rejected(db_session):
    with pytest.raises(ValueError, match="64 characters"):
        delivery_service.enqueue_event(
            db_session,
            __import__("uuid").uuid4(),
            "workspace.member_joined",
            {},
            event_id="x" * 65,
        )


def run_mock_delivery(monkeypatch, db_session, handler):
    """Run the delivery worker with a mocked HTTP transport."""
    original_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def mock_client(**kwargs):
        kwargs["transport"] = transport
        return original_async_client(**kwargs)

    monkeypatch.setattr(
        delivery_service.httpx,
        "AsyncClient",
        mock_client,
    )

    return asyncio.run(
        delivery_service.deliver_due_deliveries(db_session)
    )


def prepare_queued_delivery(
    client,
    db_session,
    user,
    workspace,
):
    """Create an endpoint and queue one webhook event."""
    from uuid import UUID

    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["workspace.member_joined"],
        },
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text

    created = delivery_service.enqueue_event(
        db_session,
        UUID(workspace["id"]),
        "workspace.member_joined",
        {"user_id": user["id"]},
        event_id="http-delivery-test",
    )
    assert created == 1

    return db_session.query(WebhookDelivery).filter_by(
        event_id="http-delivery-test"
    ).first()


def test_successful_http_delivery(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
    monkeypatch,
):
    user = make_user()
    workspace = make_workspace(user)

    delivery = prepare_queued_delivery(
        client, db_session, user, workspace
    )

    captured = {}

    def handler(request):
        captured["body"] = request.content
        captured["headers"] = dict(request.headers)
        return reply(200, b"received")

    processed = run_mock_delivery(
        monkeypatch, db_session, handler
    )

    db_session.refresh(delivery)

    assert processed == 1
    assert delivery.status == "delivered"
    assert delivery.attempt_count == 1
    assert delivery.delivered_at is not None
    assert delivery.next_retry_at is None

    assert captured["headers"]["x-webhook-event"] == (
        "workspace.member_joined"
    )
    assert captured["headers"]["x-webhook-delivery"] == str(delivery.id)

    attempts = db_session.query(WebhookDeliveryAttempt).filter_by(
        delivery_id=delivery.id
    ).all()

    assert len(attempts) == 1
    assert attempts[0].http_status == 200
    assert attempts[0].finished_at is not None
    assert attempts[0].latency_ms is not None

    signature = captured["headers"]["x-webhook-signature"]
    timestamp = captured["headers"]["x-webhook-timestamp"]

    secret = webhook_security.decrypt_secret(
        db_session.query(
            __import__("app.models", fromlist=["WebhookEndpoint"])
            .WebhookEndpoint.secret_ciphertext
        )
        .filter_by(id=delivery.endpoint_id)
        .scalar(),
        settings.WEBHOOK_ENCRYPTION_KEY,
    )

    assert signature.startswith("sha256=")
    assert webhook_security.verify_signature(
        captured["body"],
        secret,
        timestamp,
        signature.removeprefix("sha256="),
    )


def test_failed_http_delivery_schedules_retry(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
    monkeypatch,
):
    user = make_user()
    workspace = make_workspace(user)

    delivery = prepare_queued_delivery(
        client, db_session, user, workspace
    )

    def handler(request):
        return reply(503, b"temporarily unavailable")

    processed = run_mock_delivery(
        monkeypatch, db_session, handler
    )

    db_session.refresh(delivery)

    assert processed == 1
    assert delivery.status == "retry"
    assert delivery.attempt_count == 1
    assert delivery.next_retry_at is not None

    attempt = db_session.query(WebhookDeliveryAttempt).filter_by(
        delivery_id=delivery.id
    ).one()

    assert attempt.http_status == 503
    assert attempt.response_body == "temporarily unavailable"
    assert attempt.finished_at is not None

def test_delivery_stops_after_maximum_attempts(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
    monkeypatch,
):
    user = make_user()
    workspace = make_workspace(user)

    delivery = prepare_queued_delivery(
        client, db_session, user, workspace
    )

    original_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(
        lambda request: reply(503, b"server unavailable")
    )

    def mock_client(**kwargs):
        kwargs["transport"] = transport
        return original_async_client(**kwargs)

    monkeypatch.setattr(
        delivery_service.httpx,
        "AsyncClient",
        mock_client,
    )

    async def run_all_attempts():
        for attempt_number in range(1, delivery_service.MAX_ATTEMPTS + 1):
            if attempt_number > 1:
                db_session.refresh(delivery)
                delivery.next_retry_at = (
                    utcnow() - timedelta(seconds=1)
                )
                db_session.commit()

            await delivery_service.deliver_due_deliveries(db_session)

    asyncio.run(run_all_attempts())

    db_session.refresh(delivery)

    assert delivery.status == "failed"
    assert delivery.attempt_count == delivery_service.MAX_ATTEMPTS
    assert delivery.next_retry_at is None

    attempts = (
        db_session.query(WebhookDeliveryAttempt)
        .filter_by(delivery_id=delivery.id)
        .all()
    )

    assert len(attempts) == delivery_service.MAX_ATTEMPTS
    assert all(attempt.http_status == 503 for attempt in attempts)

def test_accepting_workspace_invite_enqueues_member_joined(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
):
    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    endpoint_response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["workspace.member_joined"],
        },
        headers=owner["headers"],
    )
    assert endpoint_response.status_code == 201, endpoint_response.text

    invited = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members",
        json={
            "email": invitee["email"],
            "role": "member",
        },
        headers=owner["headers"],
    )
    assert invited.status_code == 201, invited.text

    accepted = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members/me/accept",
        headers=invitee["headers"],
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "active"

    delivery = (
        db_session.query(WebhookDelivery)
        .filter_by(
            endpoint_id=__import__("uuid").UUID(endpoint_response.json()["id"]),
            event_type="workspace.member_joined",
        )
        .first()
    )

    assert delivery is not None
    assert delivery.status == "pending"
    assert delivery.payload["workspace_id"] == workspace["id"]
    assert delivery.payload["user_id"] == invitee["id"]
    assert delivery.payload["role"] == "member"

def test_approving_shared_link_request_enqueues_member_joined(
    client,
    db_session,
    make_user,
    make_workspace,
    delivery_environment,
):
    from uuid import UUID

    from app.models import Membership, WebhookDelivery

    owner = make_user()
    invitee = make_user()
    workspace = make_workspace(owner)

    endpoint_response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json={
            "url": "https://example.com/webhook",
            "events": ["workspace.member_joined"],
        },
        headers=owner["headers"],
    )
    assert endpoint_response.status_code == 201, endpoint_response.text

    membership = Membership(
        user_id=UUID(invitee["id"]),
        workspace_id=UUID(workspace["id"]),
        role="member",
        status="pending_approval",
    )
    db_session.add(membership)
    db_session.commit()

    approved = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members/{invitee['id']}/approve",
        headers=owner["headers"],
    )

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "active"

    delivery = (
        db_session.query(WebhookDelivery)
        .filter_by(
            endpoint_id=UUID(endpoint_response.json()["id"]),
            event_type="workspace.member_joined",
        )
        .first()
    )

    assert delivery is not None
    assert delivery.status == "pending"
    assert delivery.payload["workspace_id"] == workspace["id"]
    assert delivery.payload["user_id"] == invitee["id"]
    assert delivery.payload["role"] == "member"


@pytest.fixture
def queued(client, db_session, make_user, make_workspace, delivery_environment):
    user = make_user()
    return prepare_queued_delivery(client, db_session, user, make_workspace(user))


def attempts_of(db_session, delivery):
    return (
        db_session.query(WebhookDeliveryAttempt)
        .filter_by(delivery_id=delivery.id)
        .order_by(WebhookDeliveryAttempt.attempt_number)
        .all()
    )


def test_response_body_is_capped_and_nul_free(monkeypatch, db_session, queued):
    run_mock_delivery(monkeypatch, db_session, lambda request: reply(200, b"\x00ok" + b"a" * 10000))

    body = attempts_of(db_session, queued)[0].response_body
    assert body == "ok" + "a" * (delivery_service.MAX_RESPONSE_BODY_BYTES - 3)


def test_compressed_response_is_not_decompressed(monkeypatch, db_session, queued):
    bomb = gzip.compress(b"a" * 10_000_000)
    seen = {}

    def handler(request):
        seen["accept"] = request.headers["accept-encoding"]
        return reply(200, bomb, {"Content-Encoding": "gzip"})

    run_mock_delivery(monkeypatch, db_session, handler)

    assert seen["accept"] == "identity"
    assert "aaaa" not in attempts_of(db_session, queued)[0].response_body
    db_session.refresh(queued)
    assert queued.status == "delivered"


def test_broken_body_after_success_status_is_not_resent(monkeypatch, db_session, queued):
    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise httpx.ReadError("connection dropped")
            yield b""

    run_mock_delivery(monkeypatch, db_session, lambda request: httpx.Response(200, stream=Broken()))

    db_session.refresh(queued)
    assert queued.status == "delivered"


@pytest.mark.parametrize("cause", ["inactive", "ssrf", "decrypt"])
def test_permanent_errors_fail_at_once(monkeypatch, db_session, queued, cause):
    if cause == "inactive":
        queued.endpoint.is_active = False
    elif cause == "decrypt":
        queued.endpoint.secret_ciphertext = "not-a-token"
    else:

        async def rejected(url, semaphore):
            return None

        monkeypatch.setattr(delivery_service, "async_resolve_webhook_url", rejected)
    db_session.commit()

    run_mock_delivery(monkeypatch, db_session, lambda request: pytest.fail("must not send"))

    db_session.refresh(queued)
    assert (queued.status, queued.attempt_count, queued.next_retry_at) == ("failed", 1, None)


@pytest.mark.parametrize("cause", ["dns", "key"])
def test_transient_errors_are_retried(monkeypatch, db_session, queued, cause):
    if cause == "key":
        monkeypatch.setattr(settings, "WEBHOOK_ENCRYPTION_KEY", "malformed")
    else:

        async def unavailable(url, semaphore):
            raise webhook_security.DNSResolutionError("timeout")

        monkeypatch.setattr(delivery_service, "async_resolve_webhook_url", unavailable)

    run_mock_delivery(monkeypatch, db_session, lambda request: pytest.fail("must not send"))

    db_session.refresh(queued)
    assert queued.status == "retry"


def test_deadline_covers_dns(monkeypatch, db_session, queued):
    async def stalled(url, semaphore):
        await asyncio.sleep(5)

    monkeypatch.setattr(delivery_service, "async_resolve_webhook_url", stalled)
    monkeypatch.setattr(delivery_service, "REQUEST_TIMEOUT_SECONDS", 0.05)

    run_mock_delivery(monkeypatch, db_session, lambda request: reply(200))

    db_session.refresh(queued)
    assert queued.status == "retry"
    assert attempts_of(db_session, queued)[0].error == "TimeoutError"


def test_no_transaction_is_open_during_network_io(monkeypatch, db_session, queued):
    seen = {}

    def handler(request):
        seen["open"] = db_session.in_transaction()
        return reply(200)

    run_mock_delivery(monkeypatch, db_session, handler)

    assert seen == {"open": False}


@pytest.mark.parametrize(
    ("attempts", "expected"), [(1, ("delivered", 2)), (delivery_service.MAX_ATTEMPTS, ("failed", 5))]
)
def test_expired_lease_is_recovered(monkeypatch, db_session, queued, attempts, expected):
    queued.status = "processing"
    queued.attempt_count = attempts
    queued.next_retry_at = utcnow() - timedelta(seconds=1)
    db_session.add(WebhookDeliveryAttempt(delivery_id=queued.id, attempt_number=attempts))
    db_session.commit()

    run_mock_delivery(monkeypatch, db_session, lambda request: reply(200))

    db_session.refresh(queued)
    assert (queued.status, queued.attempt_count) == expected
    assert attempts_of(db_session, queued)[0].error == "Delivery lease expired"


def test_live_lease_is_not_taken(monkeypatch, db_session, queued):
    queued.status = "processing"
    queued.next_retry_at = utcnow() + timedelta(seconds=30)
    db_session.commit()

    processed = run_mock_delivery(monkeypatch, db_session, lambda request: pytest.fail("must not send"))

    assert processed == 0


def test_stale_worker_cannot_overwrite_a_newer_lease(db_session, queued):
    stale = delivery_service._claim_next(db_session)
    db_session.refresh(queued)
    queued.next_retry_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    current = delivery_service._claim_next(db_session)

    delivery_service._finalize(db_session, stale, delivery_service._Result(http_status=200), 1)

    db_session.refresh(queued)
    assert (queued.status, queued.attempt_count) == ("processing", current.attempt_number)


def test_enqueue_respects_caller_rollback_on_sqlite(tmp_path):
    """The shared fixtures already send BEGIN, so this needs its own database."""
    engine = create_engine(f"sqlite:///{tmp_path / 'savepoint.db'}")
    Base.metadata.create_all(engine)
    workspace_id = uuid.uuid4()
    with Session(engine) as db:
        db.add(
            WebhookEndpoint(
                workspace_id=workspace_id,
                url="https://example.com/webhook",
                secret_ciphertext="x",
                events=["plan.updated"],
            )
        )
        db.commit()

        assert delivery_service.enqueue_event(db, workspace_id, "plan.updated", {}) == 1
        db.rollback()

        assert db.query(WebhookDelivery).count() == 0
    engine.dispose()
