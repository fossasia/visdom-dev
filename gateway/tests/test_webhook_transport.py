import asyncio

import httpcore
import pytest

from app.services.webhook_transport import PinnedIPBackend


class FakeBackend:
    def __init__(self):
        self.calls = []

    async def connect_tcp(
        self,
        host,
        port,
        timeout=None,
        local_address=None,
        socket_options=None,
    ):
        self.calls.append((host, port))
        return "connected"

    async def connect_unix_socket(self, *args, **kwargs):
        raise AssertionError("Unix sockets must not be used")

    async def sleep(self, seconds):
        pass


def test_backend_connects_to_pinned_ip():
    backend = PinnedIPBackend(
        "example.com",
        ["93.184.216.34"],
    )
    fake = FakeBackend()
    backend._backend = fake

    result = asyncio.run(
        backend.connect_tcp("example.com", 443)
    )

    assert result == "connected"
    assert fake.calls == [("93.184.216.34", 443)]


def test_backend_rejects_different_hostname():
    backend = PinnedIPBackend(
        "example.com",
        ["93.184.216.34"],
    )

    with pytest.raises(OSError):
        asyncio.run(
            backend.connect_tcp("attacker.example", 443)
        )


def test_backend_rejects_private_ip():
    with pytest.raises(ValueError):
        PinnedIPBackend(
            "example.com",
            ["127.0.0.1"],
        )


def test_backend_rejects_empty_ip_list():
    with pytest.raises(ValueError):
        PinnedIPBackend("example.com", [])


def test_backend_falls_back_to_next_pinned_ip():
    backend = PinnedIPBackend(
        "example.com",
        ["93.184.216.34", "1.1.1.1"],
    )

    class FailingFirstBackend:
        def __init__(self):
            self.calls = []

        async def connect_tcp(
            self,
            host,
            port,
            timeout=None,
            local_address=None,
            socket_options=None,
        ):
            self.calls.append(host)

            if len(self.calls) == 1:
                raise httpcore.ConnectError("First IP unavailable")

            return "connected"

        async def connect_unix_socket(self, *args, **kwargs):
            raise AssertionError("Unix sockets are not permitted")

        async def sleep(self, seconds):
            pass

    fake = FailingFirstBackend()
    backend._backend = fake

    result = asyncio.run(
        backend.connect_tcp("example.com", 443)
    )

    assert result == "connected"
    assert fake.calls == ["93.184.216.34", "1.1.1.1"]
