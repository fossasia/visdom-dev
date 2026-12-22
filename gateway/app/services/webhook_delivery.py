import asyncio
import json
import time
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    utcnow,
)
from app.services.webhook_security import (
    decrypt_secret,
    get_encryption_key,
    resolve_webhook_url,
    sign_payload,
)
from app.services.webhook_transport import PinnedIPTransport

SUPPORTED_EVENTS = {
    "workspace.member_joined",
    "api_key.revoked",
    "usage.quota_warning",
    "plan.updated",
}

MAX_ATTEMPTS = 5
REQUEST_TIMEOUT_SECONDS = 10.0
RETRY_BASE_SECONDS = 30
MAX_RETRY_SECONDS = 3600
MAX_RESPONSE_BODY_BYTES = 4096


def enqueue_event(
    db: Session,
    workspace_id: uuid.UUID,
    event_type: str,
    payload: dict,
    event_id: str | None = None,
) -> int:
    """
    Create durable delivery jobs for active endpoints
    subscribed to the specified workspace event.

    The caller owns the surrounding transaction.
    Duplicate endpoint/event combinations are ignored.
    """

    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported webhook event: {event_type}")

    if event_id is None:
        event_id = str(uuid.uuid4())

    if len(event_id) > 64:
        raise ValueError("Event ID cannot exceed 64 characters")

    endpoints = (
        db.query(WebhookEndpoint)
        .filter(
            WebhookEndpoint.workspace_id == workspace_id,
            WebhookEndpoint.is_active.is_(True),
        )
        .all()
    )

    created = 0

    for endpoint in endpoints:
        if event_type not in (endpoint.events or []):
            continue

        delivery = WebhookDelivery(
            endpoint_id=endpoint.id,
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            status="pending",
            attempt_count=0,
            created_at=utcnow(),
        )

        try:
            with db.begin_nested():
                db.add(delivery)
                db.flush()

            created += 1

        except IntegrityError:
            # The savepoint rolls back only this duplicate insertion.
            # Other successfully queued deliveries remain intact.
            continue

    return created


def _retry_delay(attempt_number: int) -> int:
    """Calculate bounded exponential-backoff delay."""

    delay = RETRY_BASE_SECONDS * (2 ** (attempt_number - 1))

    return min(delay, MAX_RETRY_SECONDS)


def _build_request(
    delivery: WebhookDelivery,
    endpoint: WebhookEndpoint,
    secret: str,
) -> tuple[bytes, dict[str, str]]:
    """Build the signed webhook request."""

    timestamp = int(time.time())

    envelope = {
        "id": delivery.event_id,
        "type": delivery.event_type,
        "created_at": delivery.created_at.isoformat(),
        "data": delivery.payload,
    }

    body = json.dumps(
        envelope,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")

    signature = sign_payload(body, secret, timestamp)

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Visdom-Webhooks/1.0",
        "X-Webhook-Event": delivery.event_type,
        "X-Webhook-Delivery": str(delivery.id),
        "X-Webhook-Timestamp": str(timestamp),
        "X-Webhook-Signature": f"sha256={signature}",
    }

    return body, headers


async def _read_response_body(
    response: httpx.Response,
) -> str:
    """Read a bounded response body to avoid storing excessive data."""

    chunks = bytearray()

    async for chunk in response.aiter_bytes():
        remaining = MAX_RESPONSE_BODY_BYTES - len(chunks)

        if remaining <= 0:
            break

        chunks.extend(chunk[:remaining])

        if len(chunks) >= MAX_RESPONSE_BODY_BYTES:
            break

    return chunks.decode("utf-8", errors="replace")



async def _deliver_one(
    db: Session,
    delivery: WebhookDelivery,
    endpoint: WebhookEndpoint,
) -> None:
    """Attempt one delivery using a DNS-pinned HTTP transport."""

    attempt_number = delivery.attempt_count + 1
    started = time.monotonic()
    attempted_at = utcnow()

    attempt = WebhookDeliveryAttempt(
        delivery_id=delivery.id,
        attempt_number=attempt_number,
        attempted_at=attempted_at,
    )

    db.add(attempt)
    delivery.attempt_count = attempt_number

    try:
        if not endpoint.is_active:
            raise ValueError("Webhook endpoint is inactive")

        # Resolve DNS in a worker thread and validate every returned IP.
        resolved = await asyncio.to_thread(
            resolve_webhook_url,
            endpoint.url,
        )

        if resolved is None:
            raise ValueError("Webhook URL failed SSRF validation")

        hostname, _port, validated_ips = resolved

        secret = decrypt_secret(
            endpoint.secret_ciphertext,
            get_encryption_key(),
        )

        body, headers = _build_request(
            delivery,
            endpoint,
            secret,
        )

        transport = PinnedIPTransport(
            hostname,
            validated_ips,
        )

        timeout = httpx.Timeout(REQUEST_TIMEOUT_SECONDS)

        async with httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
                    async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                        async with httpx.AsyncClient(
                            transport=transport,
                            timeout=timeout,
                            follow_redirects=False,
                            trust_env=False,
                        ) as client:
                            async with client.stream(
                                "POST",
                                endpoint.url,
                                content=body,
                                headers=headers,
                            ) as response:
                                attempt.http_status = response.status_code
                                attempt.response_body = await _read_response_body(response)

                                if 200 <= response.status_code < 300:
                                    delivery.status = "delivered"
                                    delivery.delivered_at = utcnow()
                                    delivery.next_retry_at = None

                                elif attempt_number >= MAX_ATTEMPTS:
                                    delivery.status = "failed"
                                    delivery.next_retry_at = None

                                else:
                                    delivery.status = "retry"
                                    delivery.next_retry_at = (
                                        utcnow()
                                        + timedelta(
                                            seconds=_retry_delay(attempt_number)
                                        )
                                    )

    except Exception as exc:
        attempt.error = str(exc)[:2000]

        if attempt_number >= MAX_ATTEMPTS:
            delivery.status = "failed"
            delivery.next_retry_at = None
        else:
            delivery.status = "retry"
            delivery.next_retry_at = (
                utcnow()
                + timedelta(
                    seconds=_retry_delay(attempt_number)
                )
            )

    finally:
        attempt.finished_at = utcnow()
        attempt.latency_ms = int(
            (time.monotonic() - started) * 1000
        )



async def deliver_due_deliveries(
    db: Session,
    limit: int = 20,
) -> int:
    """
    Process due webhook deliveries.

    PostgreSQL row locking prevents multiple workers from
    processing the same delivery simultaneously.

    Each delivery is committed independently.
    """

    if limit < 1:
        return 0

    processed = 0

    for _ in range(limit):
        now = utcnow()

        delivery = (
            db.query(WebhookDelivery)
            .filter(
                WebhookDelivery.status.in_(["pending", "retry"]),
                or_(
                    WebhookDelivery.next_retry_at.is_(None),
                    WebhookDelivery.next_retry_at <= now,
                ),
            )
            .order_by(WebhookDelivery.created_at.asc())
            .with_for_update(skip_locked=True)
            .first()
        )

        if delivery is None:
            break

        endpoint = (
            db.query(WebhookEndpoint)
            .filter(
                WebhookEndpoint.id == delivery.endpoint_id,
            )
            .first()
        )

        if endpoint is None:
            delivery.status = "failed"
            delivery.next_retry_at = None
            db.commit()
            processed += 1
            continue

        try:
            await _deliver_one(
                db,
                delivery,
                endpoint,
            )

            db.commit()
            processed += 1

        except Exception:
            db.rollback()
            raise

    return processed
