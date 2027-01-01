# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""
Closing an account: a request, a waiting period, then removal.

A request stops the account working straight away but removes nothing. Signing
in during the next ``GRACE_DAYS`` cancels it. After that the account goes for
good, and so do the workspaces nobody else was using, and signing in is refused:
removal may already be partway through, and an account handed back then could
be missing some of its files.

A workspace other people still use never goes with the account. Its owner, or
its only admin, has to put someone else in charge first, so a team is never
left holding a workspace nobody can run.
"""

import datetime
import hashlib
import json
import logging

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app import payments
from app.admin import activity
from app.admin.activity import FilesKept, drop_workspace
from app.admin.identity import active_staff, lock_user
from app.database import SessionLocal
from app.models import AdminAction, Membership, User, Workspace, WorkspaceInvite, utcnow
from app.retention import only_sweep

GRACE_DAYS = 30
_WORKSPACE_BATCH_SIZE = 500

_DELETION_LOCK = 7234093

_OWNER = "you own it. Make another member the owner from the Members tab."
_LAST_ADMIN = "you are its only admin. Make another member an admin from the Members tab."


def _aware(moment):
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def _others(db: Session, workspace_id, user_id) -> list[Membership]:
    return (
        db.query(Membership)
        .filter(
            Membership.workspace_id == workspace_id,
            Membership.user_id != user_id,
            Membership.status == "active",
        )
        .all()
    )


def standing(db: Session, user: User) -> dict:
    """What deleting this account would take with it, and what is in the way.

    ``leaving_with`` are the live workspaces where this account is the only
    active member. ``blockers`` are the ones with other members that this
    account is still responsible for.
    """
    rows = (
        db.query(Workspace, Membership)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .filter(
            Membership.user_id == user.id,
            Membership.status == "active",
            Workspace.trashed_at.is_(None),
        )
        .order_by(Workspace.name)
        .all()
    )
    blockers, leaving_with = [], []
    workspace_ids = [workspace.id for workspace, _mine in rows]
    other_counts = {}
    if workspace_ids:
        for offset in range(0, len(workspace_ids), _WORKSPACE_BATCH_SIZE):
            chunk = workspace_ids[offset : offset + _WORKSPACE_BATCH_SIZE]
            summaries = (
                db.query(
                    Membership.workspace_id,
                    func.count(Membership.user_id),
                    func.max(case((Membership.role == "admin", 1), else_=0)),
                )
                .filter(
                    Membership.workspace_id.in_(chunk),
                    Membership.user_id != user.id,
                    Membership.status == "active",
                )
                .group_by(Membership.workspace_id)
                .all()
            )
            for workspace_id, count, has_admin in summaries:
                other_counts[workspace_id] = (count, bool(has_admin))

    for workspace, mine in rows:
        other_count, has_admin = other_counts.get(workspace.id, (0, False))
        if not other_count:
            leaving_with.append(workspace)
        elif workspace.created_by == user.id:
            blockers.append((workspace, _OWNER))
        elif mine.role == "admin" and not has_admin:
            blockers.append((workspace, _LAST_ADMIN))
    return {"blockers": blockers, "leaving_with": leaving_with}


def delete_after(user: User) -> datetime.datetime | None:
    requested = _aware(user.deletion_requested_at)
    if requested is None:
        return None
    return requested + datetime.timedelta(days=GRACE_DAYS)


class ActiveStaff(RuntimeError):
    """Staff access must be stopped before the dashboard account can be closed."""


def _require_staff_access_stopped(db: Session, user: User) -> None:
    """Call while holding the dashboard account lock, before changing billing or access."""
    if active_staff(db, user.id) is not None:
        raise ActiveStaff(user.email)


def request(db: Session, user: User) -> datetime.datetime | None:
    """Start the waiting period and close every session the account has.

    Nothing is removed here, except that a paid plan is told not to renew, so
    the waiting period never brings another charge. The caller has already
    checked ``standing``. A session revoked since that check cannot start deletion.
    """
    user = lock_user(
        db,
        user.id,
        User.token_version == user.token_version,
        User.is_active.is_(True),
        User.trashed_at.is_(None),
        User.deletion_requested_at.is_(None),
    )
    if user is None:
        return None
    _require_staff_access_stopped(db, user)
    try:
        payments.stop_renewing(db, user)
    except (payments.PaymentsDown, payments.PaymentsOff):
        # Keep any renewals the provider stopped before the failure.
        db.commit()
        raise
    user.deletion_requested_at = utcnow()
    user.token_version = (user.token_version or 0) + 1
    deadline = delete_after(user)
    db.commit()
    return deadline


def final(user: User, now: datetime.datetime | None = None) -> bool:
    if user.plot_removal_started_at is not None:
        return True
    deadline = delete_after(user)
    return deadline is not None and deadline <= (_aware(now) or utcnow())


def cancel(user: User) -> bool:
    """Called on sign-in. Returns whether there was a request to cancel."""
    if user.deletion_requested_at is None:
        return False
    user.deletion_requested_at = None
    return True


def _due(now):
    """Eligibility shared by the sweep and its locked recheck."""
    cutoff = (now or utcnow()) - datetime.timedelta(days=GRACE_DAYS)
    return User.trashed_at.is_(None), User.deletion_requested_at <= cutoff


def due_ids(db: Session, now: datetime.datetime | None = None) -> list:
    return [row[0] for row in db.query(User.id).filter(*_due(now)).all()]


def _heir(db: Session, workspace_id, user_id):
    admins = sorted(
        (m for m in _others(db, workspace_id, user_id) if m.role == "admin"),
        key=lambda m: str(m.user_id),
    )
    return admins[0].user_id if admins else None


def erase(db: Session, user_id, now: datetime.datetime | None = None) -> dict | None:
    """Remove one account whose waiting period is over.

    The row is locked and the deadline checked again, so two workers cannot
    both remove it. An account that has picked up a blocker since the request
    is left alone and logged, rather than taking a shared workspace with it.

    The plot files of the workspaces going with it are removed first. If any
    instance does not confirm, the account stays and the next tick tries again.
    A refusal ends the transaction, so the row is not held while the remaining
    accounts are worked through.
    """
    user = lock_user(db, user_id, *_due(now), skip_locked=True)
    if user is None:
        return None
    try:
        return remove(db, user, f"asked for by the account holder {GRACE_DAYS} days earlier")
    except ActiveStaff as exc:
        logging.warning("account %s is due for deletion but %s still has staff access", user_id, exc)
    except StillNeeded as exc:
        logging.warning("account %s is due for deletion but still runs %s", user_id, exc)
    except FilesKept as exc:
        logging.warning("account %s is due for deletion but kept: %s", user_id, exc)
    except (payments.PaymentsDown, payments.PaymentsOff) as exc:
        logging.warning("account %s is due for deletion but its plan is still paid: %s", user_id, exc)
    db.commit()
    return None


class StillNeeded(RuntimeError):
    """The account still runs a workspace other people use."""


class RemovalStarted(RuntimeError):
    """An instance may already have removed plots, so restoration is closed."""


class ReviewChanged(RuntimeError):
    """The account or the workspaces to be removed changed after staff reviewed them."""


def removal_review(user: User, workspaces: list[Workspace]) -> str:
    """Compare exactly the displayed impact, including replacements with the same slug."""
    snapshot = [
        str(user.id),
        user.email,
        _aware(user.trashed_at).isoformat(),
        sorted((str(ws.id), ws.slug) for ws in workspaces),
    ]
    return hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()


def _commit_removal_state(db: Session, user: User) -> None:
    """Persist confirmed cancellations along with the account's removal status."""
    db.flush()
    payments.settle_tier(db, user)
    db.commit()


def _prepare_removal(db: Session, user: User, reviewed: str | None) -> list[Workspace]:
    """Check workspace ownership and stop billing while the account is locked."""
    _require_staff_access_stopped(db, user)
    state = standing(db, user)
    if state["blockers"]:
        raise StillNeeded(", ".join(ws.slug for ws, _ in state["blockers"]))
    if reviewed is not None and (
        user.trashed_at is None or reviewed != removal_review(user, state["leaving_with"])
    ):
        raise ReviewChanged(user.email)
    try:
        payments.end_now(db, user)
    except (payments.PaymentsDown, payments.PaymentsOff):
        _commit_removal_state(db, user)
        raise
    return state["leaving_with"]


def remove(
    db: Session,
    user: User,
    reason: str,
    staff_id=None,
    staff_email=None,
    *,
    reviewed: str | None = None,
) -> dict | None:
    """Remove an account and the workspaces only it uses, for good.

    Staff reviews must still match after each lock acquisition. Account holder
    requests follow the grace period without a staff review.

    Refused with ``StillNeeded`` while the account is responsible for a
    workspace other people use, with ``FilesKept`` when an instance did not
    confirm that the plot files are gone, and with ``payments.PaymentsDown``
    when a paid plan could not be cancelled. Either way the account and its rows
    stay. The first plot removal attempt is recorded before any instance is
    contacted. A worker can then safely retry, even if the previous one died
    before recording an answer. Returns None if another worker finished first.
    """
    workspaces = _prepare_removal(db, user, reviewed)
    if workspaces and user.plot_removal_started_at is None:
        user_id = user.id
        user.plot_removal_started_at = utcnow()
        _commit_removal_state(db, user)
        # Restoration is now closed. Reacquire the lock before touching any files.
        user = lock_user(db, user_id)
        if user is None:
            return None
        workspaces = _prepare_removal(db, user, reviewed)

    freed = 0
    try:
        for workspace in workspaces:
            freed += drop_workspace(workspace.id)["bytes"]
    except FilesKept:
        _commit_removal_state(db, user)
        raise

    removed = []
    for workspace in workspaces:
        db.query(WorkspaceInvite).filter(WorkspaceInvite.workspace_id == workspace.id).delete(
            synchronize_session=False
        )
        removed.append(workspace.slug)
        db.delete(workspace)
    db.flush()

    for workspace in db.query(Workspace).filter(Workspace.created_by == user.id).all():
        workspace.created_by = (
            _heir(db, workspace.id, user.id) if workspace.trashed_at is None else None
        )
    db.query(WorkspaceInvite).filter(WorkspaceInvite.invited_by == user.id).update(
        {WorkspaceInvite.invited_by: None}, synchronize_session=False
    )

    row_id = str(user.id)
    db.add(
        AdminAction(
            admin_id=staff_id,
            admin_email=staff_email,
            action="delete",
            model="User",
            row_id=row_id,
            changes={
                "reason": reason,
                "email": user.email,
                "username": user.username,
                "workspaces_removed": removed,
                "bytes_freed": freed,
            },
        )
    )
    db.delete(user)
    db.commit()
    return {"user_id": row_id, "workspaces_removed": removed}


def trash(db: Session, user_id, by: str | None) -> str | None:
    """Put an account in the trash and return its email if it was moved.

    Nothing is removed. The account can no longer sign in, its sessions are
    closed and its API keys stop working, until someone restores it. Unlike a
    deletion the holder asked for, signing in does not undo this.
    """
    user = lock_user(db, user_id, User.trashed_at.is_(None), User.plot_removal_started_at.is_(None))
    if user is None:
        return None
    _require_staff_access_stopped(db, user)
    email = user.email
    user.trashed_at = utcnow()
    user.trashed_by = by
    user.active_before_trash = user.is_active
    user.is_active = False
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    activity.evict_account_access(db, user_id)
    return email


def lock_trashed(db: Session, user_id) -> User | None:
    """Confirm the account is still in the trash and hold it until commit."""
    return lock_user(db, user_id, User.trashed_at.isnot(None))


def restore(db: Session, user_id) -> str | None:
    """Restore the previous status and grace period until plot removal starts."""
    user = lock_trashed(db, user_id)
    if user is None:
        return None
    if user.plot_removal_started_at is not None:
        raise RemovalStarted(user.email)
    email = user.email
    requested = _aware(user.deletion_requested_at)
    if requested is not None:
        paused_at = max(requested, _aware(user.trashed_at))
        user.deletion_requested_at = requested + (utcnow() - paused_at)
    user.trashed_at = None
    user.trashed_by = None
    # Older trash entries have no record of whether the account was suspended.
    user.is_active = user.active_before_trash is True
    user.active_before_trash = None
    db.commit()
    return email


def erase_due(db: Session, now: datetime.datetime | None = None) -> int:
    erased = 0
    for user_id in due_ids(db, now):
        try:
            if erase(db, user_id, now) is not None:
                erased += 1
        except Exception:
            logging.exception("could not delete account %s", user_id)
            db.rollback()
    return erased


def erase_once() -> int | None:
    with only_sweep(key=_DELETION_LOCK) as mine:
        if not mine:
            return None
        db = SessionLocal()
        try:
            return erase_due(db)
        finally:
            db.close()
