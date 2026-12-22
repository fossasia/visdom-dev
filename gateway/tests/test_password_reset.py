# Copyright 2017-present, The Visdom Authors
import datetime
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException, Response
from postgres_helpers import wait_for_db_lock

from app import email as outbound
from app import password_reset
from app.models import AdminUser, PasswordReset, User, utcnow
from app.routers import auth
from app.schemas import PasswordChange, PasswordResetConfirm
from app.security import get_password_hash

AUTH = "/api/v1/auth"


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(outbound, "configured", lambda: True)
    monkeypatch.setattr(
        outbound,
        "send_later",
        lambda to, subject, body: sent.append((to, body)) if subject.startswith("Reset") else None,
    )
    return sent


def _link(body):
    return re.search(r"/reset-password#token=(\S+)", body).group(1)


def _ask(client, email):
    return client.post(f"{AUTH}/forgot-password", json={"email": email})


def _reset(client, token, password="brandnewpassword"):
    return client.post(f"{AUTH}/reset-password", json={"token": token, "password": password})


def _signs_in(client, email, password):
    return client.post(f"{AUTH}/login", data={"username": email, "password": password}).status_code == 200


def test_a_reset_link_is_emailed_and_sets_a_new_password(client, make_user, outbox):
    user = make_user()
    assert _ask(client, user["email"].upper()).status_code == 202
    assert [to for to, _ in outbox] == [user["email"]]

    assert _reset(client, _link(outbox[0][1])).status_code == 200
    assert _signs_in(client, user["email"], "brandnewpassword")
    assert not _signs_in(client, user["email"], user["password"])


def test_the_reply_is_the_same_whether_or_not_the_account_exists(client, make_user, outbox):
    user = make_user()
    known = _ask(client, user["email"])
    unknown = _ask(client, "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert len(outbox) == 1


def test_resetting_signs_out_every_session(client, make_user, outbox):
    user = make_user()
    _ask(client, user["email"])
    _reset(client, _link(outbox[0][1]))
    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 401


def test_a_link_works_once(client, make_user, outbox):
    user = make_user()
    _ask(client, user["email"])
    token = _link(outbox[0][1])
    assert _reset(client, token).status_code == 200
    assert _reset(client, token, "yetanotherpassword").status_code == 400
    assert _signs_in(client, user["email"], "brandnewpassword")


def test_a_link_older_than_an_hour_is_refused(client, db_session, make_user):
    make_user(email="late@example.com")
    user = db_session.query(User).filter(User.email == "late@example.com").one()
    stale = password_reset.issue(db_session, user, now=utcnow() - datetime.timedelta(minutes=61))
    fresh = password_reset.issue(db_session, user, now=utcnow() - datetime.timedelta(minutes=59))
    assert _reset(client, stale).status_code == 400
    assert _reset(client, fresh).status_code == 200


def test_using_one_link_spends_the_others(client, make_user, outbox):
    user = make_user()
    _ask(client, user["email"])
    _ask(client, user["email"])
    first, second = (_link(body) for _, body in outbox)
    assert _reset(client, second).status_code == 200
    assert _reset(client, first).status_code == 400


def test_only_a_few_links_are_sent_an_hour(client, make_user, outbox):
    user = make_user()
    for _ in range(password_reset.PER_HOUR + 2):
        assert _ask(client, user["email"]).status_code == 202
    assert len(outbox) == password_reset.PER_HOUR


def test_only_a_hash_of_the_token_is_stored(client, db_session, make_user, outbox):
    user = make_user()
    _ask(client, user["email"])
    token = _link(outbox[0][1])
    stored = db_session.query(PasswordReset).one()
    assert token not in stored.token_hash
    assert len(stored.token_hash) == 64


def test_a_suspended_account_is_not_sent_a_link(client, db_session, make_user, outbox):
    user = make_user()
    record = db_session.query(User).filter(User.email == user["email"]).one()
    record.is_active = False
    db_session.commit()
    assert _ask(client, user["email"]).status_code == 202
    assert outbox == []


def test_without_email_the_reply_says_so_and_nothing_is_issued(client, db_session, make_user, monkeypatch):
    user = make_user()
    monkeypatch.setattr(outbound, "configured", lambda: False)
    reply = _ask(client, user["email"])
    assert reply.json()["email_enabled"] is False
    assert db_session.query(PasswordReset).count() == 0


def test_a_made_up_token_is_refused(client):
    assert _reset(client, "not-a-real-token").status_code == 400


def test_a_short_new_password_is_refused(client, make_user, outbox):
    user = make_user()
    _ask(client, user["email"])
    assert _reset(client, _link(outbox[0][1]), "abc").status_code == 422


def test_a_staff_reset_can_retry_with_twelve_characters(client, db_session, make_user, outbox):
    account = make_user()
    _ask(client, account["email"])
    token = _link(outbox[0][1])
    user = db_session.query(User).filter_by(email=account["email"]).one()
    db_session.add(AdminUser(user_id=user.id, email=user.email, role="support"))
    db_session.commit()

    refused = _reset(client, token, "a" * 11)
    assert refused.status_code == 422
    assert "at least 12 characters" in refused.json()["detail"]
    assert db_session.query(PasswordReset).one().used_at is None
    assert _signs_in(client, user.email, account["password"])

    assert _reset(client, token, "a" * 12).status_code == 200
    assert _signs_in(client, user.email, "a" * 12)
    used = _reset(client, token, "a" * 11)
    assert used.status_code == 400
    assert "invalid or has expired" in used.json()["detail"]


@pytest.mark.parametrize("stopped_staff", [False, True], ids=["ordinary", "staff-access-ended"])
def test_the_dashboard_minimum_applies_without_staff_access(client, db_session, make_user, outbox, stopped_staff):
    account = make_user()
    _ask(client, account["email"])
    if stopped_staff:
        user = db_session.query(User).filter_by(email=account["email"]).one()
        db_session.add(AdminUser(user_id=user.id, email=user.email, role="support", is_active=False))
        db_session.commit()
    assert _reset(client, _link(outbox[0][1]), "a" * 6).status_code == 200


@pytest.mark.parametrize(("operation", "refusal_status"), [("reset", 422), ("change", 400)], ids=["reset", "change"])
def test_password_policy_after_waiting_for_staff_access(postgres_sessions, operation, refusal_status):
    with postgres_sessions() as db:
        user = User(email="member@example.org", username="member", password_hash=get_password_hash("original-password"))
        db.add(user)
        db.commit()
        user_id = user.id
        token = password_reset.issue(db, user)

    def submit():
        with postgres_sessions() as db:
            if operation == "reset":
                return auth.reset_password(PasswordResetConfirm(token=token, password="a" * 11), db)
            body = PasswordChange(current_password="original-password", new_password="a" * 11)
            return auth.change_password(body, Response(), db, db.get(User, user_id))

    with ThreadPoolExecutor() as pool, postgres_sessions() as grant:
        user = grant.get(User, user_id, with_for_update=True)
        grant.add(AdminUser(user_id=user.id, email=user.email, role="support"))
        grant.flush()
        pending = pool.submit(submit)
        wait_for_db_lock(grant, pending)
        grant.commit()
        with pytest.raises(HTTPException) as refused:
            pending.result(timeout=5)
    assert refused.value.status_code == refusal_status
    assert "at least 12 characters" in refused.value.detail
    with postgres_sessions() as db:
        assert db.get(User, user_id).token_version == 0
        assert db.query(PasswordReset).one().used_at is None
        assert password_reset.redeem(db, token, "a" * 12) is not None
