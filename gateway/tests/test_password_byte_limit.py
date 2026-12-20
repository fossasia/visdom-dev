# Copyright 2017-present, The Visdom Authors
import pytest

from app.security import MAX_PASSWORD_BYTES, get_password_hash, password_fits, verify_password

AUTH = "/api/v1/auth"
WORKSPACES = "/api/v1/workspaces"

AT_LIMIT = "a" * 72
OVER_LIMIT = "a" * 73
MULTIBYTE_OVER_LIMIT = "é" * 37


def test_the_limit_is_bcrypts_72_bytes():
    assert MAX_PASSWORD_BYTES == 72


def test_a_lone_surrogate_does_not_fit_instead_of_crashing():
    assert password_fits("\ud800abc") is False


def test_the_limit_counts_bytes_not_characters():
    assert password_fits(AT_LIMIT)
    assert not password_fits(OVER_LIMIT)
    assert len(MULTIBYTE_OVER_LIMIT) < MAX_PASSWORD_BYTES
    assert not password_fits(MULTIBYTE_OVER_LIMIT)


def test_a_password_of_exactly_the_limit_hashes_and_verifies():
    assert verify_password(AT_LIMIT, get_password_hash(AT_LIMIT))


def test_an_unhashable_password_never_matches():
    assert verify_password(OVER_LIMIT, get_password_hash("securepassword")) is False


@pytest.mark.parametrize("password", [OVER_LIMIT, MULTIBYTE_OVER_LIMIT], ids=["ascii", "multibyte"])
def test_registration_refuses_an_over_long_password(client, password):
    refused = client.post(f"{AUTH}/register", json={"email": "long@example.com", "password": password})
    assert refused.status_code == 422
    message = refused.json()["detail"][0]["msg"]
    assert message.startswith("Password must be at most 72 bytes")


def test_registration_accepts_a_password_of_exactly_the_limit(client):
    accepted = client.post(f"{AUTH}/register", json={"email": "edge@example.com", "password": AT_LIMIT})
    assert accepted.status_code == 201
    signed_in = client.post(f"{AUTH}/login", data={"username": "edge@example.com", "password": AT_LIMIT})
    assert signed_in.status_code == 200


@pytest.mark.parametrize("password", [OVER_LIMIT, MULTIBYTE_OVER_LIMIT], ids=["ascii", "multibyte"])
def test_signing_in_with_an_over_long_password_looks_like_any_wrong_password(client, make_user, password):
    user = make_user()
    known = client.post(f"{AUTH}/login", data={"username": user["email"], "password": password})
    unknown = client.post(f"{AUTH}/login", data={"username": "nobody@example.com", "password": password})
    assert known.status_code == unknown.status_code == 401
    assert known.json() == unknown.json()


def test_changing_to_an_over_long_password_is_refused(client, make_user):
    user = make_user()
    refused = client.post(
        f"{AUTH}/change-password",
        json={"current_password": user["password"], "new_password": OVER_LIMIT},
        headers=user["headers"],
    )
    assert refused.status_code == 422
    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 200


def test_an_over_long_current_password_is_reported_as_incorrect(client, make_user):
    user = make_user()
    refused = client.post(
        f"{AUTH}/change-password",
        json={"current_password": OVER_LIMIT, "new_password": "a-better-password"},
        headers=user["headers"],
    )
    assert refused.status_code == 400


def test_resetting_to_an_over_long_password_is_refused(client):
    refused = client.post(f"{AUTH}/reset-password", json={"token": "anything", "password": OVER_LIMIT})
    assert refused.status_code == 422


def test_deleting_the_account_with_an_over_long_password_is_refused_as_incorrect(client, make_user):
    user = make_user()
    refused = client.post(f"{AUTH}/me/deletion", json={"password": OVER_LIMIT}, headers=user["headers"])
    assert refused.status_code == 400


def test_a_shared_link_password_over_the_limit_is_refused(client, make_user, make_workspace):
    owner = make_user()
    workspace = make_workspace(owner)
    refused = client.post(
        f"{WORKSPACES}/{workspace['id']}/share", json={"password": OVER_LIMIT}, headers=owner["headers"]
    )
    assert refused.status_code == 422
    accepted = client.post(
        f"{WORKSPACES}/{workspace['id']}/share", json={"password": AT_LIMIT}, headers=owner["headers"]
    )
    assert accepted.status_code == 201
