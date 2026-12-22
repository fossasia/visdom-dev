# Copyright 2017-present, The Visdom Authors
import asyncio
from datetime import timedelta

import httpx
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.models import WebhookDelivery, WebhookDeliveryAttempt, utcnow
from app.services import webhook_delivery as delivery_service
from app.services import webhook_security


@pytest.fixture
def delivery_environment(monkeypatch):
    monkeypatch.setattr(
        settings,
        "WEBHOOK_ENCRYPTION_KEY",
        Fernet.generate_key().decode(),
    )
    monkeypatch.setattr(
        delivery_service,
        "resolve_webhook_url",
        lambda url: (
            httpx.URL(url).host,
            httpx.URL(url).port,
            ["93.184.216.34"],
        ),
    )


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
        return httpx.Response(200, text="received")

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
        return httpx.Response(503, text="temporarily unavailable")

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
        lambda request: httpx.Response(503, text="server unavailable")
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
