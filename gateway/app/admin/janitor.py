# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""
Finds the leftovers a running deployment accumulates.

None of these are errors on their own. They are the rows that stop matching
reality over time: a workspace nobody belongs to, a key issued and never used,
an invite to someone who has since signed up. Left alone they are what turns
into a manual cleanup against the live database, which has already happened
once here with 268 orphaned workspace directories.
"""

import datetime
import uuid

from sqlalchemy import and_, or_, update
from sqlalchemy.orm import joinedload

from app import account_deletion
from app.admin import activity
from app.dependencies import STALE_KEY_DAYS
from app.models import (
    AdminAction,
    APIKey,
    Membership,
    SharedLink,
    User,
    Workspace,
    WorkspaceInvite,
    utcnow,
)

NOTICE_DAYS = 30
AUTOMATIC = "automatic"


def _aware(moment):
    """Treat a naive timestamp as UTC, which is what the columns hold."""
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def empty_workspaces(db):
    """Workspaces with no active member.

    Nobody can reach these through the app, so they are invisible until someone
    goes looking, and they still hold whatever is on disk.
    """
    active = (
        db.query(Membership.workspace_id)
        .filter(Membership.status == "active")
        .distinct()
        .subquery()
    )
    return (
        db.query(Workspace)
        .options(joinedload(Workspace.creator))
        .filter(~Workspace.id.in_(db.query(active.c.workspace_id)))
        .order_by(Workspace.slug)
        .all()
    )


def _unused_at(now):
    """Match the same unused keys in both the page query and the revocation write."""
    return and_(
        APIKey.is_active.is_(True),
        or_(
            and_(APIKey.last_used_at.is_(None), APIKey.created_at < now - datetime.timedelta(days=1)),
            APIKey.last_used_at < now - datetime.timedelta(days=STALE_KEY_DAYS),
        ),
    )


def unused_keys(db):
    """List active keys past the inactivity cutoff or never used after their first day."""
    rows = (
        db.query(APIKey)
        .options(joinedload(APIKey.owner))
        .filter(_unused_at(utcnow()))
        .populate_existing()
        .all()
    )
    return [
        (key, f"last used {key.last_used_at.date()}" if key.last_used_at else "never used")
        for key in rows
    ]


def _selected_key_ids(key_ids):
    """Return the valid UUIDs in a form selection."""
    selected = set()
    for key_id in key_ids:
        try:
            selected.add(uuid.UUID(str(key_id)))
        except ValueError:
            continue
    return selected


def _revoke_keys(db, conditions, *, automatic=False):
    """Return only keys that still matched the conditions at the time of the write."""
    statement = (
        update(APIKey)
        .where(*conditions)
        .values(is_active=False)
        .returning(APIKey.id, APIKey.name)
        .execution_options(synchronize_session=False)
    )
    try:
        revoked = [(str(key_id), name) for key_id, name in db.execute(statement)]
        if not revoked:
            return []
        if automatic:
            db.add_all(
                AdminAction(
                    admin_email=AUTOMATIC,
                    action="update",
                    model="APIKey",
                    row_id=key_id,
                    changes={"is_active": False, "revoked_from": "notice period ended"},
                )
                for key_id, _name in revoked
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    activity.evict_key_access(db, [key_id for key_id, _name in revoked])
    return revoked


def revoke_unused_keys(db, key_ids=None):
    """Switch off keys the cleanup page lists as unused, all of them or some.

    Checked against the list again here rather than trusted from the page,
    since the route is reachable without it: a key used since the page loaded
    is no longer unused and is left alone. Revoking only clears the active
    flag, so a key switched off by mistake can be switched back on.
    """
    conditions = [_unused_at(utcnow())]
    if key_ids is not None:
        conditions.append(APIKey.id.in_(_selected_key_ids(key_ids)))
    return _revoke_keys(db, conditions)


def _current_notice():
    """Match keys that still have the notice their owner last received."""
    return and_(
        APIKey.owner_notified_at.is_not(None),
        or_(APIKey.last_used_at.is_(None), APIKey.last_used_at < APIKey.owner_notified_at),
    )


def notice_is_current(key):
    """Whether the owner was warned about this key and has not used it since.

    A key used after its owner was warned has earned its keep, so the warning no
    longer counts; if it falls unused again it needs a fresh one.
    """
    notified = _aware(key.owner_notified_at)
    if notified is None:
        return False
    used = _aware(key.last_used_at)
    return used is None or used < notified


def key_standing(key, now=None):
    """Where an unused key stands, as a short phrase for the page."""
    now = now or utcnow()
    if notice_is_current(key):
        deadline = _aware(key.revoke_after)
        if deadline is not None and deadline <= now:
            return "due for revocation"
        return (
            f"owner told, revoke after {deadline.day} {deadline.strftime('%b')}"
            if deadline
            else "owner told"
        )
    used = _aware(key.last_used_at)
    return "never used" if used is None else f"last used {used.date()}"


def is_due(key, now=None):
    """Whether this key's current notice has reached its deadline."""
    now = now or utcnow()
    deadline = _aware(key.revoke_after)
    return notice_is_current(key) and deadline is not None and deadline <= now


def notice_email(owner_email, keys, deadline):
    """The warning an owner gets: which keys, and the date they go."""
    lines = []
    for key in keys:
        created = f"created {key.created_at:%Y-%m-%d}" if key.created_at else "creation date unknown"
        lines.append(f"  - {key.name} ({created})")
    listed = "\n".join(lines)
    when = f"{deadline.day} {deadline.strftime('%B %Y')}"
    return (
        f"Your unused Visdom API keys will be switched off on {when}",
        (
            "Hello,\n\n"
            "These API keys on your Visdom account have not been used in a while:\n\n"
            f"{listed}\n\n"
            f"To keep accounts tidy and safe we plan to switch them off on {when}. "
            "If you still need one, using it before then keeps it active. "
            "If you do not, there is nothing you need to do.\n\n"
            "The Visdom team"
        ),
    )


def notify_owners(db, key_ids, send):
    """Warn the owners of these unused keys, one message per owner.

    A key is only marked as warned once its owner's message went out, so a
    failure to send can never lead to a key being revoked without warning.
    Lock one owner's keys at a time so duplicate requests see the saved notice
    without making other owners' keys wait for that email.
    """
    candidates = db.query(APIKey).filter(
        _unused_at(utcnow()), ~_current_notice(), APIKey.id.in_(_selected_key_ids(key_ids)),
    )
    owners = candidates.with_entities(APIKey.user_id).distinct().all()
    warned, unreachable = [], []
    for (owner_id,) in owners:
        keys = (
            candidates.filter(APIKey.user_id == owner_id)
            .options(joinedload(APIKey.owner, innerjoin=True))
            .order_by(APIKey.id)
            .with_for_update(of=APIKey)
            .populate_existing()
            .all()
        )
        if not keys:
            continue
        owner_email = keys[0].owner.email
        now = utcnow()
        deadline = now + datetime.timedelta(days=NOTICE_DAYS)
        subject, body = notice_email(owner_email, keys, deadline)
        if not send(owner_email, subject, body):
            unreachable.append(owner_email)
            db.rollback()
            continue
        for key in keys:
            key.owner_notified_at = now
            key.revoke_after = deadline
            warned.append((str(key.id), key.name))
        db.commit()
    return warned, unreachable


def revoke_due_keys(db, *, automatic=True):
    """Switch off keys whose current notice has expired. Staff actions have their own audit trail."""
    now = utcnow()
    conditions = (_unused_at(now), _current_notice(), APIKey.revoke_after <= now)
    return _revoke_keys(db, conditions, automatic=automatic)


def expired_links(db):
    """Shared links whose expiry has passed. They no longer work, so they are
    only a list of addresses somebody was once given access to."""
    now = utcnow()
    rows = (
        db.query(SharedLink)
        .options(joinedload(SharedLink.workspace))
        .filter(SharedLink.expires_at.isnot(None))
        .all()
    )
    return [link for link in rows if _aware(link.expires_at) < now]


def answered_invites(db):
    """Email invites whose recipient already has a membership for that invitation."""
    return (
        db.query(WorkspaceInvite)
        .options(joinedload(WorkspaceInvite.workspace))
        .join(User, User.email == WorkspaceInvite.email)
        .join(
            Membership,
            and_(Membership.user_id == User.id, Membership.workspace_id == WorkspaceInvite.workspace_id),
        )
        .filter(Membership.status.in_(("pending_acceptance", "active")))
        .order_by(WorkspaceInvite.created_at)
        .all()
    )


def _slug(row):
    """Name the row's workspace even when its record is missing."""
    return row.workspace.slug if row.workspace else "unknown"


def link_summary(link):
    """Describe an expired link for staff and its deletion audit entry."""
    return {
        "workspace": _slug(link),
        "issued_to": link.invite_email or "anyone",
        "expired": _aware(link.expires_at).date().isoformat(),
    }


def invite_summary(invite):
    """Identify the invite recipient and workspace after the row is gone."""
    return {"workspace": _slug(invite), "email": invite.email}


def _delete_listed(db, rows, ids, describe):
    """Delete the listed selection and return the details staff will see in the audit trail."""
    wanted = None if ids is None else {str(row_id) for row_id in ids}
    removed = []
    for row in rows:
        if wanted is None or str(row.id) in wanted:
            removed.append((str(row.id), describe(row)))
            db.delete(row)
    db.commit()
    return removed


def delete_expired_links(db, link_ids=None):
    """Delete shared links past their expiry: the ones named, or every one.

    Which links have expired is worked out again rather than taken from the
    page, so a link whose expiry was pushed back since it loaded is kept.
    Returns ``(id, summary)`` for each one removed, for the audit trail.
    """
    return _delete_listed(db, expired_links(db), link_ids, link_summary)


def delete_answered_invites(db, invite_ids=None):
    """Remove selected email invites after their recipient has a matching membership."""
    return _delete_listed(db, answered_invites(db), invite_ids, invite_summary)


def leaving_accounts(db):
    """Accounts that asked to be deleted, soonest first."""
    return (
        db.query(User)
        .filter(User.deletion_requested_at.isnot(None), User.trashed_at.is_(None))
        .order_by(User.deletion_requested_at)
        .all()
    )


def findings(db):
    """Everything worth a look, as sections the page can render in order."""
    return [
        {
            "title": "Accounts waiting to be deleted",
            "note": (
                f"Removed {account_deletion.GRACE_DAYS} days after asking, with any "
                "workspace nobody else uses. Signing in cancels it."
            ),
            "rows": [
                f"{user.email} - deleted on {account_deletion.delete_after(user).date()}"
                for user in leaving_accounts(db)
            ],
        },
        {
            "title": "Workspaces with no active member",
            "note": "Unreachable through the app, and still holding whatever is on disk.",
            "rows": [
                f"{ws.slug} (created by {ws.creator.email if ws.creator else 'unknown'})"
                for ws in empty_workspaces(db)
            ],
        },
        {
            "title": "Keys nobody is using",
            "note": (
                f"Active keys never used, or unused for {STALE_KEY_DAYS} days. Once an "
                "owner has been told, the key is switched off by itself when its date passes."
            ),
            "rows": [
                f"{key.name} ({key.owner.email if key.owner else 'unknown'}) - {why}"
                for key, why in unused_keys(db)
            ],
            "manage": {"section": "keys", "label": "Manage these keys"},
        },
        {
            "title": "Shared links past their expiry",
            "note": "These no longer grant anything.",
            "rows": [
                f"{_slug(link)} - {link.invite_email or 'anyone'}, expired {_aware(link.expires_at).date()}"
                for link in expired_links(db)
            ],
            "manage": {"section": "links", "label": "Manage these links"},
        },
        {
            "title": "Invites to people who already signed up",
            "note": "These recipients already have a membership in the invited workspace.",
            "rows": [f"{invite.email} for {_slug(invite)}" for invite in answered_invites(db)],
            "manage": {"section": "invites", "label": "Manage these invites"},
        },
    ]
