from urllib.parse import parse_qs, urlparse

from app.models import EmailVerificationToken, Membership, User, WorkspaceInvite

AUTH = "/api/v1/auth"


def test_registration_is_unverified_and_verification_attaches_pending_invites(
    client, make_user, make_workspace, db_session, monkeypatch
):
    sent = []
    monkeypatch.setattr(
        "app.routers.auth.outbound.send_email_verification_email",
        lambda to, url, minutes: sent.append((to, url)),
    )
    owner = make_user()
    workspace = make_workspace(owner)
    email = "new-member@example.com"
    invited = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members",
        json={"email": email, "role": "member"},
        headers=owner["headers"],
    )
    assert invited.status_code == 201

    registered = client.post(
        f"{AUTH}/register", json={"email": email, "password": "securepassword"}
    )
    assert registered.status_code == 201
    user = db_session.query(User).filter(User.email == email).one()
    assert user.email_verified is False
    assert db_session.query(WorkspaceInvite).filter_by(email=email).count() == 1
    assert db_session.query(Membership).filter_by(user_id=user.id).count() == 0
    assert sent[-1][0] == email
    token = parse_qs(urlparse(sent[-1][1]).query)["token"][0]
    hashes = [row[0] for row in db_session.query(EmailVerificationToken.token_hash).all()]
    assert all(token != value for value in hashes)

    logged_in = client.post(
        f"{AUTH}/login", data={"username": email, "password": "securepassword"}
    )
    headers = {"Authorization": f"Bearer {logged_in.json()['access_token']}"}
    blocked = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members/me/accept", headers=headers
    )
    assert blocked.status_code == 403

    verified = client.post(f"{AUTH}/verify-email", json={"token": token})
    assert verified.status_code == 200
    assert db_session.query(User).get(user.id).email_verified is True
    assert db_session.query(WorkspaceInvite).filter_by(email=email).count() == 0
    assert db_session.query(Membership).filter_by(user_id=user.id).one().status == "pending_acceptance"

    accepted = client.post(
        f"/api/v1/workspaces/{workspace['id']}/members/me/accept", headers=headers
    )
    assert accepted.status_code == 200

    used_again = client.post(f"{AUTH}/verify-email", json={"token": token})
    assert used_again.status_code == 400


def test_verification_resend_is_rate_limited(client, make_user, db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.routers.auth.outbound.send_email_verification_email",
        lambda to, url, minutes: sent.append(url),
    )
    # Registration is unverified; use the raw registration response only to get
    # a session after logging in.
    email = "resend@example.com"
    password = "securepassword"
    assert client.post(f"{AUTH}/register", json={"email": email, "password": password}).status_code == 201
    login = client.post(f"{AUTH}/login", data={"username": email, "password": password})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    for _ in range(4):
        assert client.post(f"{AUTH}/verify-email/resend", headers=headers).status_code == 200
    limited = client.post(f"{AUTH}/verify-email/resend", headers=headers)
    assert limited.status_code == 429
    assert len(sent) == 5
