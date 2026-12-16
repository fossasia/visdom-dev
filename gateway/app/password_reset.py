# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Single-use links for choosing a new password.

Only a SHA-256 of each token is stored, so a copy of the table cannot be turned
into working links. A link lasts an hour and is spent by its first use. Using
one also spends every other link the account still holds and signs out all of
its sessions. An account is sent at most a few links an hour, so the form
cannot be used to flood someone's inbox.
"""

import datetime
import hashlib
import secrets

from app.admin.identity import lock_user, staff_password_too_short
from app.models import PasswordReset, User, utcnow
from app.security import get_password_hash

LINK_MINUTES = 60
PER_HOUR = 3


class StaffPasswordTooShort(ValueError):
    """The link is usable, but the new password is too short for this staff account."""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db, user: User, now: datetime.datetime | None = None) -> str | None:
    """A new token for ``user``, or None when they have had ``PER_HOUR`` this hour."""
    now = now or utcnow()
    db.query(User.id).filter(User.id == user.id).with_for_update().first()
    db.query(PasswordReset).filter(PasswordReset.expires_at < now - datetime.timedelta(days=1)).delete(
        synchronize_session=False
    )
    recent = (
        db.query(PasswordReset)
        .filter(PasswordReset.user_id == user.id, PasswordReset.created_at > now - datetime.timedelta(hours=1))
        .count()
    )
    if recent >= PER_HOUR:
        db.commit()
        return None
    token = secrets.token_urlsafe(32)
    db.add(
        PasswordReset(
            user_id=user.id,
            token_hash=_digest(token),
            created_at=now,
            expires_at=now + datetime.timedelta(minutes=LINK_MINUTES),
        )
    )
    db.commit()
    return token


def spend_all(db, user: User, now: datetime.datetime | None = None) -> None:
    """Mark every link this account still holds as used, without committing."""
    db.query(PasswordReset).filter(
        PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None)
    ).update({PasswordReset.used_at: now or utcnow()}, synchronize_session=False)


def redeem(db, token: str, password: str, now: datetime.datetime | None = None) -> User | None:
    """Set ``password`` on the account ``token`` belongs to, or None if the link is no good.

    The account lock serializes password selection with staff access changes.
    A StaffPasswordTooShort refusal leaves the link available for another try.
    """
    reset = db.query(PasswordReset.id, PasswordReset.user_id).filter_by(token_hash=_digest(token)).one_or_none()
    if reset is None:
        return None
    user = lock_user(db, reset.user_id, User.is_active.is_(True))
    if user is None:
        return None
    now = now or utcnow()
    available = db.query(PasswordReset).filter(
        PasswordReset.id == reset.id, PasswordReset.used_at.is_(None), PasswordReset.expires_at > now
    )
    if staff_password_too_short(db, user, password):
        if available.first() is None:
            return None
        raise StaffPasswordTooShort
    if available.update({PasswordReset.used_at: now}, synchronize_session=False) != 1:
        return None
    user.password_hash = get_password_hash(password)
    user.token_version = (user.token_version or 0) + 1
    spend_all(db, user, now)
    db.commit()
    return user
