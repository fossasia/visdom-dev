# Copyright 2017-present, The Visdom Authors
import asyncio
import socket

import dns.exception
import pytest
from cryptography.fernet import Fernet

from app.config import settings
from app.routers import webhooks
from app.services import webhook_security

WEBHOOKS = "/api/v1/workspaces/{}/webhooks"


@pytest.fixture
def webhook_environment(monkeypatch):
    monkeypatch.setattr(
        settings,
        "WEBHOOK_ENCRYPTION_KEY",
        Fernet.generate_key().decode(),
    )
    # Avoid external DNS/network dependency in API tests.
    monkeypatch.setattr(webhooks, "validate_webhook_url", lambda url: True)


def create_payload():
    return {
        "url": "https://example.com/webhook",
        "description": "Test endpoint",
        "events": ["workspace.member_joined", "api_key.revoked"],
    }


def test_create_webhook_endpoint(
    client, make_user, make_workspace, webhook_environment
):
    user = make_user()
    workspace = make_workspace(user)

    response = client.post(
        WEBHOOKS.format(workspace["id"]),
        json=create_payload(),
        headers=user["headers"],
    )

    assert response.status_code == 201, response.text
    data = response.json()
    assert data["workspace_id"] == workspace["id"]
    assert data["url"] == "https://example.com/webhook"
    assert data["events"] == ["workspace.member_joined", "api_key.revoked"]
    assert data["is_active"] is True
    assert data["secret"]


def test_list_webhooks_does_not_expose_secret(
    client, make_user, make_workspace, webhook_environment
):
    user = make_user()
    workspace = make_workspace(user)

    created = client.post(
        WEBHOOKS.format(workspace["id"]),
        json=create_payload(),
        headers=user["headers"],
    )
    assert created.status_code == 201, created.text

    response = client.get(
        WEBHOOKS.format(workspace["id"]),
        headers=user["headers"],
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert "secret" not in response.json()[0]
    assert "secret_ciphertext" not in response.json()[0]


def test_webhook_access_requires_authentication(
    client, make_user, make_workspace
):
    user = make_user()
    workspace = make_workspace(user)
    url = WEBHOOKS.format(workspace["id"])

    assert client.get(url).status_code == 401
    assert client.post(url, json=create_payload()).status_code == 401


def test_non_member_cannot_access_workspace_webhooks(
    client, make_user, make_workspace
):
    owner = make_user()
    outsider = make_user()
    workspace = make_workspace(owner)

    response = client.get(
        WEBHOOKS.format(workspace["id"]),
        headers=outsider["headers"],
    )

    assert response.status_code == 404


def test_workspace_member_cannot_create_webhook(
    client, make_user, make_workspace, add_member, webhook_environment
):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)
    add_member(owner, workspace, member)

    response = client.post(
        WEBHOOKS.format(workspace["id"]),
        json=create_payload(),
        headers=member["headers"],
    )

    assert response.status_code == 403


def test_invalid_webhook_url_is_rejected(
    client, make_user, make_workspace, webhook_environment, monkeypatch
):
    user = make_user()
    workspace = make_workspace(user)
    monkeypatch.setattr(webhooks, "validate_webhook_url", lambda url: False)

    response = client.post(
        WEBHOOKS.format(workspace["id"]),
        json=create_payload(),
        headers=user["headers"],
    )

    assert response.status_code == 400


def test_resolver_accepts_public_ip(monkeypatch):
    monkeypatch.setattr(
        webhook_security.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            )
        ],
    )

    result = webhook_security.resolve_webhook_url(
        "https://example.com/webhook"
    )

    assert result == (
        "example.com",
        443,
        ["93.184.216.34"],
    )


def test_resolver_rejects_private_ip(monkeypatch):
    monkeypatch.setattr(
        webhook_security.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1", 443),
            )
        ],
    )

    assert (
        webhook_security.resolve_webhook_url(
            "https://example.com/webhook"
        )
        is None
    )


def test_resolver_rejects_mixed_public_and_private_ips(monkeypatch):
    monkeypatch.setattr(
        webhook_security.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            ),
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("10.0.0.5", 443),
            ),
        ],
    )

    assert (
        webhook_security.resolve_webhook_url(
            "https://example.com/webhook"
        )
        is None
    )


def test_resolver_rejects_localhost():
    assert (
        webhook_security.resolve_webhook_url(
            "http://localhost/webhook"
        )
        is None
    )


def test_resolver_accepts_public_literal_ip():
    result = webhook_security.resolve_webhook_url(
        "https://93.184.216.34/webhook"
    )

    assert result == (
        "93.184.216.34",
        443,
        ["93.184.216.34"],
    )


def test_resolver_rejects_dns_failure(monkeypatch):
    def fail_dns(*args, **kwargs):
        raise socket.gaierror("DNS lookup failed")

    monkeypatch.setattr(
        webhook_security.socket,
        "getaddrinfo",
        fail_dns,
    )

    assert (
        webhook_security.resolve_webhook_url(
            "https://example.com/webhook"
        )
        is None
    )


def resolve_async(url):
    async def run():
        return await webhook_security.async_resolve_webhook_url(url, asyncio.Semaphore(2))

    return asyncio.run(run())


def fake_dns(monkeypatch, records):
    class Record:
        def __init__(self, address):
            self.address = address

    class Resolver:
        async def resolve(self, hostname, record_type, lifetime):
            if record_type not in records:
                raise dns.exception.Timeout()
            return [Record(address) for address in records[record_type]]

    monkeypatch.setattr(webhook_security.dns.asyncresolver, "Resolver", Resolver)


@pytest.mark.parametrize(
    "url",
    ["https://@8.8.8.8/hook", "https://:@8.8.8.8/hook", "http://localhost\u3002/hook", "http://a.localhost\uff0e/"],
)
def test_forbidden_urls_are_rejected(url):
    assert resolve_async(url) is None
    assert webhook_security.resolve_webhook_url(url) is None


def test_async_resolver_accepts_public_answers(monkeypatch):
    fake_dns(monkeypatch, {"A": ["93.184.216.34"]})

    assert resolve_async("https://example.com/") == ("example.com", 443, ["93.184.216.34"])


def test_async_resolver_rejects_any_private_answer(monkeypatch):
    fake_dns(monkeypatch, {"A": ["93.184.216.34"], "AAAA": ["::1"]})

    assert resolve_async("https://example.com/") is None


def test_async_resolver_raises_on_dns_failure(monkeypatch):
    fake_dns(monkeypatch, {})

    with pytest.raises(webhook_security.DNSResolutionError):
        resolve_async("https://example.com/")
