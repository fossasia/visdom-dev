# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

import logging
import uuid

from sqlalchemy.orm import Session

from app.models import AdminAction, AdminUser, User, utcnow

STAFF_MIN_PASSWORD = 12
STAFF_SESSION_COOKIE = "visdom_staff"


def active_staff(db, user_id):
    return db.query(AdminUser).filter_by(user_id=user_id, is_active=True).one_or_none()


def lock_user(db: Session, user_id, *conditions, skip_locked=False) -> User | None:
    """Lock and reload the account only if it still meets the caller's conditions."""
    return (
        db.query(User)
        .filter(User.id == user_id, *conditions)
        .with_for_update(skip_locked=skip_locked)
        .populate_existing()
        .one_or_none()
    )


def lock_confirmed_user(db, user_id, email):
    """Hold the dashboard account through the write that grants staff access."""
    try:
        key = uuid.UUID(str(user_id))
    except (TypeError, ValueError):
        return None
    return lock_user(
        db,
        key,
        User.email == email,
        User.is_active.is_(True),
        User.deletion_requested_at.is_(None),
        User.trashed_at.is_(None),
        User.plot_removal_started_at.is_(None),
    )


def staff_password_too_short(db, user, password):
    return len(password) < STAFF_MIN_PASSWORD and active_staff(db, user.id) is not None


def record_sign_in(db, user):
    staff = active_staff(db, user.id)
    if staff is None:
        return
    staff.last_login_at = utcnow()
    db.add(AdminAction(
        admin_id=str(staff.id),
        admin_email=staff.email,
        action="sign_in",
        model="AdminUser",
        row_id=str(staff.id),
    ))
    logging.info("staff sign-in for %s as %s", staff.email, staff.role)
