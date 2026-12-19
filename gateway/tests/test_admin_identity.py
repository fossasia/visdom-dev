# Copyright 2017-present, The Visdom Authors

import uuid

from staff_accounts import create_staff

from app.admin.identity import (
    active_staff,
    lock_confirmed_user,
    record_sign_in,
    staff_password_too_short,
)
from app.models import AdminAction, User, utcnow


def make_staff(db, email="staff@example.com"):
    member = create_staff(db, email, "admin")
    user = db.query(User).filter_by(email=email).one()
    return user, member


def test_active_staff_returns_active_member(db_session):
    user, member = make_staff(db_session)

    assert active_staff(db_session, user.id).id == member.id


def test_active_staff_returns_none_for_inactive_or_unknown(db_session):
    user, member = make_staff(db_session)
    member.is_active = False
    db_session.commit()

    assert active_staff(db_session, user.id) is None
    assert active_staff(db_session, uuid.uuid4()) is None


def test_lock_confirmed_user_returns_matching_active_user(db_session):
    user, _ = make_staff(db_session)

    locked = lock_confirmed_user(db_session, str(user.id), user.email)

    assert locked.id == user.id


def test_lock_confirmed_user_rejects_bad_id_and_wrong_email(db_session):
    user, _ = make_staff(db_session)

    assert lock_confirmed_user(db_session, "not-a-uuid", user.email) is None
    assert lock_confirmed_user(db_session, user.id, "other@example.com") is None


def test_lock_confirmed_user_rejects_inactive_and_removed_users(db_session):
    user, _ = make_staff(db_session)
    user.is_active = False
    db_session.commit()
    assert lock_confirmed_user(db_session, user.id, user.email) is None

    user.is_active = True
    user.deletion_requested_at = utcnow()
    db_session.commit()
    assert lock_confirmed_user(db_session, user.id, user.email) is None


def test_staff_password_too_short_only_applies_to_staff(db_session):
    user, _ = make_staff(db_session)
    plain = User(email="plain@example.com", username="plain", password_hash="x")
    db_session.add(plain)
    db_session.commit()

    assert staff_password_too_short(db_session, user, "short") is True
    assert staff_password_too_short(db_session, user, "a-long-password") is False
    assert staff_password_too_short(db_session, plain, "short") is False


def test_record_sign_in_writes_audit_row_for_staff(db_session):
    user, member = make_staff(db_session)

    record_sign_in(db_session, user)
    db_session.commit()

    assert member.last_login_at is not None
    action = db_session.query(AdminAction).one()
    assert action.action == "sign_in"
    assert action.model == "AdminUser"
    assert action.admin_email == member.email


def test_record_sign_in_ignores_non_staff(db_session):
    plain = User(email="plain@example.com", username="plain", password_hash="x")
    db_session.add(plain)
    db_session.commit()

    record_sign_in(db_session, plain)
    db_session.commit()

    assert db_session.query(AdminAction).count() == 0


def test_lock_confirmed_user_rejects_trashed_user(db_session):
    user, _ = make_staff(db_session)
    user.trashed_at = utcnow()
    db_session.commit()
    assert lock_confirmed_user(db_session, user.id, user.email) is None


def test_lock_confirmed_user_rejects_plot_removal_user(db_session):
    user, _ = make_staff(db_session)
    user.plot_removal_started_at = utcnow()
    db_session.commit()
    assert lock_confirmed_user(db_session, user.id, user.email) is None


def test_staff_password_length_boundary(db_session):
    user, _ = make_staff(db_session)
    assert staff_password_too_short(db_session, user, "a" * 11) is True
    assert staff_password_too_short(db_session, user, "a" * 12) is False
