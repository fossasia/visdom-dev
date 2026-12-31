# Copyright 2017-present, The Visdom Authors

RESOLVE = "/api/v1/visdom/resolve"
KEYS = "/api/v1/keys"


def test_api_key_cannot_resolve_workspace_after_owner_is_removed(client, make_user, make_workspace, add_member):
    owner = make_user()
    member = make_user()
    workspace = make_workspace(owner)

    add_member(owner, workspace, member)

    created = client.post(
        KEYS,
        json={"name": "member-key"},
        headers=member["headers"],
    )
    assert created.status_code == 201, created.text

    raw_key = created.json()["raw_key"]
    payload = {"workspace_slug": workspace["slug"]}

    allowed = client.post(
        RESOLVE,
        json=payload,
        headers={"X-API-KEY": raw_key},
    )
    assert allowed.status_code == 200, allowed.text

    removed = client.delete(
        f"/api/v1/workspaces/{workspace['id']}/members/{member['id']}",
        headers=owner["headers"],
    )
    assert removed.status_code == 204

    rejected = client.post(
        RESOLVE,
        json=payload,
        headers={"X-API-KEY": raw_key},
    )
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "This API key's owner is not a member of this workspace."
