import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    utcnow,
)
from app.services.webhook_security import (
    async_resolve_webhook_url,
    decrypt_secret,
    get_encryption_key,
    get_fernet,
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
RETRY_BASE_SECONDS = 30
MAX_RETRY_SECONDS = 3600
MAX_RESPONSE_BODY_BYTES = 4096
DNS_CONCURRENCY = 10
# Must exceed the maximum configured request deadline (60 seconds), with room
# for claim/commit and finalization overhead before the worker releases the lease.
LEASE_SECONDS = 120


class PermanentDeliveryError(Exception):
    """A failure that another attempt cannot fix."""


@dataclass(frozen=True)
class _Job:
    """Plain copy of a claimed delivery, so network I/O never touches the database."""

    id: uuid.UUID
    attempt_id: uuid.UUID
    attempt_number: int
    event_id: str
    event_type: str
    created_at: datetime
    payload: dict
    url: str
    is_active: bool
    secret_ciphertext: str


@dataclass
class _Result:
    http_status: int | None = None
    response_body: str | None = None
    error: str | None = None
    permanent: bool = False


def _begin_sqlite_transaction(db: Session) -> None:
    """
    pysqlite does not send BEGIN before SAVEPOINT, so releasing the outermost
    savepoint would commit behind the caller's back. Start the real transaction;
    the caller's commit or rollback still ends it.
    """
    if db.get_bind().dialect.name != "sqlite":
        return

    connection = db.connection()

    if not connection.connection.dbapi_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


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

    _begin_sqlite_transaction(db)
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
    job: _Job,
    secret: str,
) -> tuple[bytes, dict[str, str]]:
    """Build the signed webhook request."""

    timestamp = int(time.time())

    envelope = {
        "id": job.event_id,
        "type": job.event_type,
        "created_at": job.created_at.isoformat(),
        "data": job.payload,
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
        # The preview is read raw, so ask for an uncompressed body.
        "Accept-Encoding": "identity",
        "X-Webhook-Event": job.event_type,
        "X-Webhook-Delivery": str(job.id),
        "X-Webhook-Timestamp": str(timestamp),
        "X-Webhook-Signature": f"sha256={signature}",
    }

    return body, headers


async def _read_response_body(
    response: httpx.Response,
) -> str:
    """
    Return at most MAX_RESPONSE_BODY_BYTES of the body as sent on the wire.

    aiter_raw() never decompresses, so a compression bomb cannot expand.
    NUL bytes are removed because PostgreSQL TEXT cannot hold them.
    """
    chunks = bytearray()

    async for chunk in response.aiter_raw():
        chunks.extend(chunk[: MAX_RESPONSE_BODY_BYTES - len(chunks)])

        if len(chunks) >= MAX_RESPONSE_BODY_BYTES:
            break

    return chunks.replace(b"\x00", b"").decode("utf-8", errors="replace")


async def _send(job: _Job, semaphore: asyncio.Semaphore, result: _Result) -> None:
    """Resolve, sign and POST. The caller bounds the total time."""
    if not job.is_active:
        raise PermanentDeliveryError("Webhook endpoint is inactive")

    resolved = await async_resolve_webhook_url(job.url, semaphore)

    if resolved is None:
        raise PermanentDeliveryError("Webhook URL failed SSRF validation")

    hostname, _port, validated_ips = resolved

    # A missing or malformed server key is an operator error and stays retryable.
    key = get_encryption_key()
    get_fernet(key)

    try:
        secret = decrypt_secret(job.secret_ciphertext, key)
    except ValueError as exc:
        raise PermanentDeliveryError(str(exc)) from exc

    body, headers = _build_request(job, secret)

    async with httpx.AsyncClient(
        transport=PinnedIPTransport(hostname, validated_ips),
        timeout=httpx.Timeout(settings.WEBHOOK_REQUEST_TIMEOUT_SECONDS),
        follow_redirects=False,
        trust_env=False,
    ) as client:
        async with client.stream("POST", job.url, content=body, headers=headers) as response:
            result.http_status = response.status_code
            result.response_body = await _read_response_body(response)


async def _attempt(job: _Job, semaphore: asyncio.Semaphore) -> _Result:
    result = _Result()

    try:
        # One deadline covering DNS, connect, TLS, request and response.
        async with asyncio.timeout(settings.WEBHOOK_REQUEST_TIMEOUT_SECONDS):
            await _send(job, semaphore, result)
    except Exception as exc:
        result.error = (str(exc) or type(exc).__name__).replace("\x00", "")[:2000]
        result.permanent = isinstance(exc, PermanentDeliveryError)

    return result


def _claim_next(db: Session) -> _Job | None:
    """
    Lease one due delivery and commit, releasing all locks before any I/O.

    While status is "processing", next_retry_at is the lease expiry.
    attempt_count only ever increases, so it identifies the current lease.
    """
    while True:
        now = utcnow()
        due = (
            WebhookDelivery.status.in_(["pending", "retry", "processing"]),
            or_(WebhookDelivery.next_retry_at.is_(None), WebhookDelivery.next_retry_at <= now),
        )
        delivery = (
            db.query(WebhookDelivery)
            .filter(*due)
            .order_by(WebhookDelivery.created_at.asc())
            .with_for_update(skip_locked=True)
            .populate_existing()
            .first()
        )

        if delivery is None:
            db.commit()
            return None

        previous = delivery.attempt_count
        endpoint = db.get(WebhookEndpoint, delivery.endpoint_id, populate_existing=True)
        exhausted = endpoint is None or previous >= MAX_ATTEMPTS

        # Conditional, so databases without row locks cannot claim a job twice.
        claimed = db.execute(
            update(WebhookDelivery)
            .where(WebhookDelivery.id == delivery.id, WebhookDelivery.attempt_count == previous, *due)
            .values(
                status="failed" if exhausted else "processing",
                attempt_count=previous if exhausted else previous + 1,
                next_retry_at=None if exhausted else now + timedelta(seconds=LEASE_SECONDS),
            )
            .execution_options(synchronize_session=False)
        ).rowcount

        if not claimed:
            db.commit()  # Nothing changed; just end the transaction.
            continue

        # Close an attempt abandoned by a worker that died mid-delivery.
        db.execute(
            update(WebhookDeliveryAttempt)
            .where(
                WebhookDeliveryAttempt.delivery_id == delivery.id,
                WebhookDeliveryAttempt.finished_at.is_(None),
            )
            .values(finished_at=now, error="Delivery lease expired")
            .execution_options(synchronize_session=False)
        )

        if exhausted:
            db.commit()
            continue

        attempt = WebhookDeliveryAttempt(
            id=uuid.uuid4(),
            delivery_id=delivery.id,
            attempt_number=previous + 1,
            attempted_at=now,
        )
        db.add(attempt)

        # Copy before commit: expired objects would reopen a transaction.
        job = _Job(
            id=delivery.id,
            attempt_id=attempt.id,
            attempt_number=previous + 1,
            event_id=delivery.event_id,
            event_type=delivery.event_type,
            created_at=delivery.created_at,
            payload=delivery.payload,
            url=endpoint.url,
            is_active=endpoint.is_active,
            secret_ciphertext=endpoint.secret_ciphertext,
        )
        db.commit()
        return job


def _finalize(db: Session, job: _Job, result: _Result, latency_ms: int) -> None:
    """Record the outcome, unless the lease was taken over or the row deleted."""
    now = utcnow()
    delivered = result.http_status is not None and 200 <= result.http_status < 300

    if delivered:
        values = {"status": "delivered", "delivered_at": now, "next_retry_at": None}
    elif result.permanent or job.attempt_number >= MAX_ATTEMPTS:
        values = {"status": "failed", "next_retry_at": None}
    else:
        delay = timedelta(seconds=_retry_delay(job.attempt_number))
        values = {"status": "retry", "next_retry_at": now + delay}

    owned = db.execute(
        update(WebhookDelivery)
        .where(
            WebhookDelivery.id == job.id,
            WebhookDelivery.status == "processing",
            WebhookDelivery.attempt_count == job.attempt_number,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    ).rowcount

    if not owned:
        db.commit()  # Nothing changed; just end the transaction.
        return

    db.execute(
        update(WebhookDeliveryAttempt)
        .where(WebhookDeliveryAttempt.id == job.attempt_id)
        .values(
            finished_at=now,
            latency_ms=latency_ms,
            http_status=result.http_status,
            response_body=result.response_body,
            error=result.error,
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()


async def deliver_due_deliveries(
    db: Session,
    limit: int = 20,
) -> int:
    """
    Process due webhook deliveries: claim, send, then finalize.

    Delivery is at least once: a worker that dies after sending but before
    finalizing leaves a lease that expires and is sent again.
    """
    semaphore = asyncio.Semaphore(DNS_CONCURRENCY)
    processed = 0

    for _ in range(max(limit, 0)):
        job = _claim_next(db)

        if job is None:
            break

        started = time.monotonic()
        result = await _attempt(job, semaphore)
        _finalize(db, job, result, int((time.monotonic() - started) * 1000))
        processed += 1

    return processed
