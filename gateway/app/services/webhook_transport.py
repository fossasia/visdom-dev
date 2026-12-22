import ipaddress
from collections.abc import Iterable

import httpcore
import httpx
from httpcore._backends.auto import AutoBackend


def _normalize_hostname(hostname: str) -> str:
    """Normalize hostnames to lowercase ASCII IDNA form."""
    return hostname.rstrip(".").encode("idna").decode("ascii").lower()

class PinnedIPBackend(httpcore.AsyncNetworkBackend):
    """Connect to a validated IP while preserving the original TLS hostname."""

    def __init__(self, hostname: str, pinned_ips: Iterable[str]):
        self.hostname = _normalize_hostname(hostname)
        self.pinned_ips = tuple(
            str(ipaddress.ip_address(ip)) for ip in pinned_ips
        )

        if not self.pinned_ips:
            raise ValueError("At least one validated IP is required")

        if any(
            not ipaddress.ip_address(ip).is_global
            for ip in self.pinned_ips
        ):
            raise ValueError("Only globally routable IPs can be pinned")

        self._backend = AutoBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ):
        requested_host = _normalize_hostname(host)

        if requested_host != self.hostname:
            raise OSError("Connection hostname does not match pinned host")

        last_error = None

        for pinned_ip in self.pinned_ips:
            try:
                return await self._backend.connect_tcp(
                    pinned_ip,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (
                OSError,
                httpcore.ConnectError,
                httpcore.ConnectTimeout,
            ) as exc:
                last_error = exc

        raise OSError("Could not connect to any validated webhook IP") from last_error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options=None,
    ):
        raise OSError("Unix socket connections are not permitted")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class PinnedIPTransport(httpx.AsyncHTTPTransport):
    """HTTPX transport that pins TCP connections to validated IPs."""

    def __init__(
        self,
        hostname: str,
        pinned_ips: Iterable[str],
        *,
        verify=True,
        trust_env: bool = False,
    ):
        if trust_env:
            raise ValueError("Environment proxies are not permitted")

        backend = PinnedIPBackend(hostname, pinned_ips)

        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=verify),
            max_connections=1,
            max_keepalive_connections=0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=backend,
        )

    async def handle_async_request(self, request: httpx.Request):
        if (
            _normalize_hostname(request.url.host)
            != self._pool._network_backend.hostname
        ):
            raise httpx.ConnectError("Request hostname does not match pinned host")

        return await super().handle_async_request(request)
