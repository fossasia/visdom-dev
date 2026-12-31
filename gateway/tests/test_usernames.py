# Copyright 2017-present, The Visdom Authors
import re

AUTH = "/api/v1/auth"
USERNAME_PATTERN = re.compile(r"^[a-z0-9_-]{3,30}$")


def test_register_generates_username(client):
    response = client.post(
        f"{AUTH}/register", json={"email": "hello@example.com", "password": "securepassword"}
    )
    assert response.status_code == 201
    username = response.json()["username"]
    assert USERNAME_PATTERN.match(username)
    assert username.startswith("hello-")


def test_register_with_chosen_username(client, make_user):
    user = make_user(username="my-cool-name")
    assert user["username"] == "my-cool-name"

    taken = client.post(
        f"{AUTH}/register",
        json={"email": "other@example.com", "password": "securepassword", "username": "my-cool-name"},
    )
    assert taken.status_code == 400
    assert taken.json()["detail"] == "This username is already taken."

    invalid = client.post(
        f"{AUTH}/register",
        json={"email": "third@example.com", "password": "securepassword", "username": "ab"},
    )
    assert invalid.status_code == 422


def test_username_availability(client, make_user):
    make_user(username="taken-name")

    taken = client.get(f"{AUTH}/username-availability", params={"username": "taken-name"})
    assert taken.json() == {"available": False}

    case_insensitive = client.get(
        f"{AUTH}/username-availability", params={"username": "TAKEN-NAME"}
    )
    assert case_insensitive.json() == {"available": False}

    free = client.get(f"{AUTH}/username-availability", params={"username": "totally-free-name"})
    assert free.json() == {"available": True}

    invalid = client.get(f"{AUTH}/username-availability", params={"username": "x!"})
    assert invalid.json() == {"available": False}


def test_generate_username_suggestion(client):
    seeded = client.get(f"{AUTH}/generate-username", params={"seed": "Alice Smith"})
    assert seeded.status_code == 200
    assert seeded.json()["username"].startswith("alice-smith-")
    assert USERNAME_PATTERN.match(seeded.json()["username"])

    unseeded = client.get(f"{AUTH}/generate-username")
    assert unseeded.status_code == 200
    assert USERNAME_PATTERN.match(unseeded.json()["username"])


def test_update_username(client, make_user):
    user = make_user()
    other = make_user(username="occupied-name")

    renamed = client.patch(
        f"{AUTH}/me/username", json={"username": "brand-new-name"}, headers=user["headers"]
    )
    assert renamed.status_code == 200
    assert renamed.json()["username"] == "brand-new-name"
    assert client.get(f"{AUTH}/me", headers=user["headers"]).json()["username"] == "brand-new-name"

    resubmitted = client.patch(
        f"{AUTH}/me/username", json={"username": "brand-new-name"}, headers=user["headers"]
    )
    assert resubmitted.status_code == 200

    collision = client.patch(
        f"{AUTH}/me/username", json={"username": other["username"]}, headers=user["headers"]
    )
    assert collision.status_code == 400
    assert collision.json()["detail"] == "This username is already taken."

    case_collision = client.patch(
        f"{AUTH}/me/username",
        json={"username": other["username"].upper()},
        headers=user["headers"],
    )
    assert case_collision.status_code == 400

    mixed_case = client.patch(
        f"{AUTH}/me/username", json={"username": "Vedansh-Saini"}, headers=user["headers"]
    )
    assert mixed_case.status_code == 200
    assert mixed_case.json()["username"] == "Vedansh-Saini"

    recased = client.patch(
        f"{AUTH}/me/username", json={"username": "VEDANSH-SAINI"}, headers=user["headers"]
    )
    assert recased.status_code == 200
    assert recased.json()["username"] == "VEDANSH-SAINI"

    invalid = client.patch(
        f"{AUTH}/me/username", json={"username": "no spaces allowed"}, headers=user["headers"]
    )
    assert invalid.status_code == 422

    anonymous = client.patch(f"{AUTH}/me/username", json={"username": "someone-else"})
    assert anonymous.status_code == 401


def test_normalize_username_strips_whitespace_preserving_case():
    from app.username import normalize_username

    assert normalize_username("  Aman-Rane  ") == "Aman-Rane"
    assert normalize_username("\taman\n") == "aman"
    assert normalize_username("aman") == "aman"


def test_canonical_username_case_folds_for_uniqueness():
    from app.username import canonical_username

    assert canonical_username("  Aman-RANE ") == "aman-rane"
    assert canonical_username("AMAN") == canonical_username("aman")


def test_is_valid_username_format():
    from app.username import is_valid_username_format

    assert is_valid_username_format("aman")
    assert is_valid_username_format("abc")
    assert is_valid_username_format("Aman_Rane-28")
    assert is_valid_username_format("a" * 30)
    assert not is_valid_username_format("ab")
    assert not is_valid_username_format("a" * 31)
    assert not is_valid_username_format("no spaces")
    assert not is_valid_username_format("bad!name")
    assert not is_valid_username_format("")
    assert not is_valid_username_format("aman\n")


def test_slugify_seed():
    from app.username import _slugify_seed

    assert _slugify_seed("Alice Smith!") == "alice-smith"
    assert _slugify_seed("  --Aman__Rane--  ") == "aman-rane"
    assert _slugify_seed("!!!") == ""
    assert len(_slugify_seed("a" * 40)) == 20


def test_random_candidate_shape():
    from app.username import _random_candidate, is_valid_username_format

    seeded = _random_candidate("Alice Smith")
    assert seeded.startswith("alice-smith-")
    assert is_valid_username_format(seeded)

    # Seeds that slugify to fewer than 3 chars fall back to a generated name:
    # adjective-noun-number, never a suffixed version of the short seed.
    for seed in (None, "", "!!!", "ab"):
        candidate = _random_candidate(seed)
        assert is_valid_username_format(candidate)
        assert re.fullmatch(r"[a-z]+-[a-z]+-\d{3}", candidate), candidate
