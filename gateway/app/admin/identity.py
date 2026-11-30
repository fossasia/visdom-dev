# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

import logging
import uuid

from app.models import AdminAction, AdminUser, User, utcnow

STAFF_MIN_PASSWORD = 12


def active_staff(db, user_id):
    return db.query(AdminUser).filter_by(user_id=user_id, is_active=True).one_or_none()


def lock_user(db, user_id):
    return db.query(User).filter_by(id=user_id).with_for_update().populate_existing().one_or_none()


def confirmed_user(db, user_id, email, lock=False):
    try:
        key = uuid.UUID(str(user_id))
    except (TypeError, ValueError):
        return None
    user = lock_user(db, key) if lock else db.get(User, key)
    if user and user.email == email and user.is_active and not user.deletion_requested_at and not user.trashed_at:
        return user
    return None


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
