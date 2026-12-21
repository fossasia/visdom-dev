
import hashlib
import hmac
import ipaddress
import secrets
import socket
import time
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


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


def resolve_webhook_url(url: str) -> tuple[str, int, list[str]] | None:
    """
    Resolve a webhook URL and return its hostname, port, and validated IPs.

    Every returned address must be globally routable. The delivery transport
    must connect to one of these exact addresses rather than resolving the
    hostname again.
    """
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return None

        if not parsed.hostname or parsed.username or parsed.password:
            return None

        hostname = parsed.hostname.rstrip(".").lower()

        if (
            not hostname
            or hostname == "localhost"
            or hostname.endswith(".localhost")
        ):
            return None

        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        # Handle literal IP addresses without performing another DNS lookup.
        try:
            literal_ip = ipaddress.ip_address(hostname)

            if not literal_ip.is_global:
                return None

            return hostname, port, [str(literal_ip)]

        except ValueError:
            pass

        addresses = socket.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )

        if not addresses:
            return None

        validated_ips = []

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if not ip.is_global:
                return None

            normalized_ip = str(ip)

            if normalized_ip not in validated_ips:
                validated_ips.append(normalized_ip)

        if not validated_ips:
            return None

        return hostname, port, validated_ips

    except (ValueError, OSError):
        return None


def validate_webhook_url(url: str) -> bool:
    """Reject URLs targeting local or non-public network addresses."""
    return resolve_webhook_url(url) is not None
