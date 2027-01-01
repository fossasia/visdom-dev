import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

import app.routers.webhooks as webhook_router
import app.services.webhook_security as webhook_security
from app.schemas.webhook import WebhookUpdate

WEBHOOK_URL = "https://example.com/webhook"
WEBHOOK_PAYLOAD = {
    "url": WEBHOOK_URL,
    "description": "Test webhook",
    "events": ["workspace.member_joined"],
}

@pytest.fixture(autouse=True)
def webhook_encryption_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(
        webhook_security,
        "get_encryption_key",
        lambda: key,
    )

def create_endpoint(client, admin, workspace, monkeypatch):
    monkeypatch.setattr(
        webhook_router,
        "validate_webhook_url",
        lambda url: True,
    )

    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json=WEBHOOK_PAYLOAD,
        headers=admin["headers"],
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_can_create_update_and_delete_webhook(
    client, make_user, make_workspace, monkeypatch
):
    admin = make_user()
    workspace = make_workspace(admin)

    endpoint = create_endpoint(
        client, admin, workspace, monkeypatch
    )

    assert endpoint["url"] == WEBHOOK_URL
    assert endpoint["secret"]
    listed = client.get(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        headers=admin["headers"]
    )
    assert listed.status_code == 200
    assert listed.json()[0]["url"] == WEBHOOK_URL

    endpoint_id = endpoint["id"]
    base_url = (
        f"/api/v1/workspaces/{workspace['id']}/webhooks"
        f"/{endpoint_id}"
    )

    updated = client.patch(
        base_url,
        json={"description": "Updated webhook"},
        headers=admin["headers"],
    )

    assert updated.status_code == 200
    assert updated.json()["description"] == "Updated webhook"

    deleted = client.delete(
        base_url,
        headers=admin["headers"],
    )

    assert deleted.status_code == 204


def test_member_can_list_but_cannot_modify_webhooks(
    client, make_user, make_workspace, add_member, monkeypatch
):
    admin = make_user()
    member = make_user()
    workspace = make_workspace(admin)

    endpoint = create_endpoint(
        client, admin, workspace, monkeypatch
    )

    add_member(admin, workspace, member)

    base_url = f"/api/v1/workspaces/{workspace['id']}/webhooks"
    endpoint_url = f"{base_url}/{endpoint['id']}"

    listed = client.get(
        base_url,
        headers=member["headers"],
    )
    assert listed.status_code == 200
    listed_endpoint = listed.json()[0]
    assert listed_endpoint["id"] == endpoint["id"]
    assert listed_endpoint["url"] is None

    created = client.post(
        base_url,
        json=WEBHOOK_PAYLOAD,
        headers=member["headers"],
    )
    assert created.status_code == 403

    updated = client.patch(
        endpoint_url,
        json={"description": "Unauthorized update"},
        headers=member["headers"],
    )
    assert updated.status_code == 403

    deleted = client.delete(
        endpoint_url,
        headers=member["headers"],
    )
    assert deleted.status_code == 403


def test_non_member_cannot_access_workspace_webhooks(
    client, make_user, make_workspace
):
    admin = make_user()
    outsider = make_user()
    workspace = make_workspace(admin)

    response = client.get(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        headers=outsider["headers"],
    )

    assert response.status_code == 404


def test_endpoint_from_another_workspace_cannot_be_modified_or_deleted(
    client, make_user, make_workspace, monkeypatch
):
    admin_one = make_user()
    admin_two = make_user()

    workspace_one = make_workspace(admin_one)
    workspace_two = make_workspace(admin_two)

    endpoint = create_endpoint(
        client, admin_one, workspace_one, monkeypatch
    )

    foreign_endpoint_url = (
        f"/api/v1/workspaces/{workspace_two['id']}/webhooks"
        f"/{endpoint['id']}"
    )

    updated = client.patch(
        foreign_endpoint_url,
        json={"description": "Cross-workspace modification"},
        headers=admin_two["headers"],
    )
    assert updated.status_code == 404

    deleted = client.delete(
        foreign_endpoint_url,
        headers=admin_two["headers"],
    )
    assert deleted.status_code == 404


def test_invalid_webhook_url_is_rejected(
    client, make_user, make_workspace, monkeypatch
):
    admin = make_user()
    workspace = make_workspace(admin)

    monkeypatch.setattr(
        webhook_router,
        "validate_webhook_url",
        lambda url: False,
    )

    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/webhooks",
        json=WEBHOOK_PAYLOAD,
        headers=admin["headers"],
    )

    assert response.status_code == 400


@pytest.mark.parametrize("field", ["url", "events", "is_active"])
def test_update_rejects_explicit_null(field):
    with pytest.raises(ValidationError):
        WebhookUpdate(**{field: None})


def test_update_allows_null_description():
    assert WebhookUpdate(description=None).model_dump(exclude_unset=True) == {"description": None}
