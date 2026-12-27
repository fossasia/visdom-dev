
import asyncio
import hashlib
import hmac
import ipaddress
import secrets
import socket
import time
from urllib.parse import urlparse

import dns.asyncresolver
import dns.exception
from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

DNS_TIMEOUT_SECONDS = 3.0


class DNSResolutionError(Exception):
    """DNS gave no usable answer. Unlike a rejected URL, this is worth retrying."""


def get_encryption_key() -> str:
    """Return the configured webhook encryption key."""
    key = settings.WEBHOOK_ENCRYPTION_KEY

    if not key:
        raise RuntimeError("WEBHOOK_ENCRYPTION_KEY is not configured")

    return key


def get_fernet(encryption_key: str | None = None) -> Fernet:
    """Create a Fernet instance using the configured encryption key."""
    key = encryption_key or get_encryption_key()
    return Fernet(key.encode())


def encrypt_secret(
    secret: str,
    encryption_key: str | None = None,
) -> str:
    """Encrypt a webhook secret before storing it in the database."""
    return get_fernet(encryption_key).encrypt(secret.encode()).decode()


def decrypt_secret(
    encrypted_secret: str,
    encryption_key: str | None = None,
) -> str:
    """Decrypt a stored webhook secret."""
    try:
        return get_fernet(encryption_key).decrypt(
            encrypted_secret.encode()
        ).decode()
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt webhook secret") from exc


def generate_webhook_secret() -> str:
    """Generate a cryptographically secure webhook signing secret."""
    return secrets.token_urlsafe(32)


def sign_payload(payload: bytes, secret: str, timestamp: int) -> str:
    """Generate an HMAC-SHA256 signature for a webhook payload."""
    signed_content = str(timestamp).encode() + b"." + payload

    return hmac.new(
        secret.encode(),
        signed_content,
        hashlib.sha256,
    ).hexdigest()


def verify_signature(
    payload: bytes,
    secret: str,
    timestamp: str,
    signature: str,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify webhook signature and reject stale timestamps."""
    try:
        timestamp_int = int(timestamp)
    except (TypeError, ValueError):
        return False

    if abs(int(time.time()) - timestamp_int) > tolerance_seconds:
        return False

    expected = sign_payload(payload, secret, timestamp_int)

    return hmac.compare_digest(expected, signature)


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_global and not ip.is_multicast


def _parse_webhook_url(url: str) -> tuple[str, int] | None:
    """Return the IDNA hostname and port, or None if the URL is not allowed."""
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return None

        # Empty credentials ("http://@host") are still credentials.
        if parsed.username is not None or parsed.password is not None:
            return None

        # Encode first: IDNA turns Unicode dot variants into ".".
        hostname = parsed.hostname.encode("idna").decode("ascii").rstrip(".").lower()

        if not hostname or hostname == "localhost" or hostname.endswith(".localhost"):
            return None

        return hostname, parsed.port or (443 if parsed.scheme == "https" else 80)

    except ValueError:  # includes UnicodeError
        return None


def _literal_ip(hostname: str):
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        return None


def _validate_ips(addresses: list[str]) -> list[str] | None:
    """Reject the whole answer if any address is not public."""
    validated: list[str] = []

    for address in addresses:
        ip = ipaddress.ip_address(address)

        if not _is_public(ip):
            return None

        if str(ip) not in validated:
            validated.append(str(ip))

    return validated or None


def resolve_webhook_url(url: str) -> tuple[str, int, list[str]] | None:
    """
    Resolve a webhook URL and return its hostname, port, and validated IPs.

    Used by the API routes. Delivery uses async_resolve_webhook_url.
    """
    target = _parse_webhook_url(url)

    if target is None:
        return None

    hostname, port = target

    if _literal_ip(hostname) is not None:
        ips = _validate_ips([hostname])
    else:
        try:
            answers = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
            ips = _validate_ips([answer[4][0] for answer in answers])
        except (ValueError, OSError):
            return None

    return (hostname, port, ips) if ips else None


async def async_resolve_webhook_url(
    url: str,
    semaphore: asyncio.Semaphore,
) -> tuple[str, int, list[str]] | None:
    """
    Resolve without worker threads, within DNS_TIMEOUT_SECONDS per query.

    Returns None when the URL or an address is forbidden (permanent), and
    raises DNSResolutionError when no address could be obtained (retryable).
    """
    target = _parse_webhook_url(url)

    if target is None:
        return None

    hostname, port = target

    if _literal_ip(hostname) is not None:
        ips = _validate_ips([hostname])
        return (hostname, port, ips) if ips else None

    async def query(record_type: str) -> list[str]:
        async with semaphore:
            resolver = dns.asyncresolver.Resolver()
            answer = await resolver.resolve(hostname, record_type, lifetime=DNS_TIMEOUT_SECONDS)
            return [record.address for record in answer]

    results = await asyncio.gather(query("A"), query("AAAA"), return_exceptions=True)
    addresses: list[str] = []

    for result in results:
        if isinstance(result, list):
            addresses.extend(result)
        elif not isinstance(result, (dns.exception.DNSException, OSError)):
            raise result

    if not addresses:
        raise DNSResolutionError("Webhook hostname could not be resolved")

    ips = _validate_ips(addresses)

    return (hostname, port, ips) if ips else None


def validate_webhook_url(url: str) -> bool:
    """Reject URLs targeting local or non-public network addresses."""
    return resolve_webhook_url(url) is not None
