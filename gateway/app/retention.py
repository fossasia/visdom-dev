# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Removing the work a workspace's plan no longer keeps.

Every plan states how far back it keeps data and, until this, nothing acted on
it, so the free plan's seven days and the paid plan's ninety meant the same
thing: forever. The window belongs to the account that owns the workspace, the
same rule the storage limit follows, because the workspace is what the plan is
sold against and a member on a bigger plan should not quietly extend it.

Deleting is off by default. ``RETENTION_ENFORCE`` starts false so a deployment
runs this as a report for a while first, and what it says it would remove can be
read before anything is gone. That matters more here than anywhere else in the
product, because this is the one job whose whole purpose is destroying work.

When email is configured, notice is kept per environment. Each warning
records which environments it named and when, in ``Workspace.retention_notice``,
and an environment already past the window is removed only once a warning that
named it is at least ``RETENTION_WARN_DAYS`` old. An instance removes by
workspace and age, not by name, so a workspace is left alone for that pass
whenever anything it would remove has not had that notice yet. The pass that
sends a warning does not delete: the sweep reads the notice already stored, and
the warning is recorded afterwards, at the time that message was accepted. That
covers the first time enforcement is on, a plan, bypass or owner change that
cleared the notice (see ``app.retention_reset``), a send that failed, and an
environment that went past the window without being named. In practice the
first deploy with email holds back every removal for at least
``RETENTION_WARN_DAYS``. The message says the wait is that many days after the
notice. A
scheduled start is when enforcement may begin, not the removal date, and the
earliest removal is the later of the two. Environments that are only
approaching the window are named in the email and are not removed. Before
``RETENTION_STARTS``, and while a start is still further off than the warning
window, nothing is removed and the existing warning schedule is unchanged.
Email that is not configured does not hold removal back, so a deployment
without a relay does not keep data forever.

The instances behind the proxy share one disk, so the sweep has to reach the
instance that actually holds a workspace. Each one is asked first, in report
mode, and the one that says it holds it is the one told to remove. When every
instance answers and none holds it, the workspace is dormant and any instance
can sweep its files. When one does not answer, it may be the holder, so the
workspace waits for the next sweep.
"""

import concurrent.futures
import contextlib
import datetime
import json
import logging
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import bypass
from app import email as outbound
from app.admin.activity import RETIRE_PATH, admin_call, instance_addresses
from app.config import settings
from app.database import SessionLocal, engine
from app.models import Plan, PlatformSwitch, User, Workspace, utcnow

logger = logging.getLogger("visdom.retention")


def plan_for(db: Session, workspace: Workspace) -> Plan | None:
    """The plan of whoever owns the workspace, which is the one that applies."""
    if workspace.created_by is None:
        return None
    owner = db.query(User).filter(User.id == workspace.created_by).first()
    if owner is None:
        return None
    return db.query(Plan).filter(Plan.id == (owner.tier or "")).first()


def window_for(db: Session, workspace: Workspace) -> int | None:
    """How many days of work this workspace keeps, or None for all of it.

    All of it, too, while the owner's limits are bypassed. How long work is
    kept is one of the things a plan limits, and a promotion that lifted the
    rest while still deleting old work would not be what it said it was.
    """
    plan = plan_for(db, workspace)
    if plan is None or bypass.applies_to(db, workspace.creator):
        return None
    return plan.retention_days


def enforcing(today: datetime.date | None = None) -> bool:
    """Whether a sweep today deletes, rather than only reporting.

    ``RETENTION_STARTS`` lets deleting be switched on ahead of time, so the
    console can name the day it begins before anything is gone.
    """
    if not settings.RETENTION_ENFORCE:
        return False
    starts = settings.RETENTION_STARTS
    return starts is None or (today or utcnow().date()) >= starts


def sweepable(db: Session) -> list[Workspace]:
    """Workspaces a sweep should visit.

    A suspended or trashed workspace is left alone. Its owner cannot reach it to
    save anything, and the trash has a deletion rule of its own; taking work out
    of it while it waits would make that rule mean something else.
    """
    return (
        db.query(Workspace)
        .filter(Workspace.is_active.is_(True), Workspace.trashed_at.is_(None))
        .all()
    )


def unchanged(db: Session, workspace, days) -> bool:
    """Whether the workspace still has the owner, window and notice it was read with.

    Everything the window depends on is locked, and stays locked until the
    caller ends the transaction: the bypass switch for everyone, the owner's
    account (plan and personal bypass), then the workspace row (owner and
    notice). A change in progress either finishes before this reads or waits
    until the caller commits. The workspace lock is taken without waiting,
    because ``transfer_ownership`` locks the workspace first and then an
    account, so waiting here while holding the owner's lock could deadlock. A
    workspace that is locked, suspended or trashed is skipped for this pass.
    """
    db.query(PlatformSwitch).filter(PlatformSwitch.name == bypass.EVERYONE).with_for_update(
        read=True
    ).first()
    if workspace.created_by is not None:
        db.query(User).filter(User.id == workspace.created_by).populate_existing().with_for_update().first()
    current = (
        db.query(Workspace)
        .filter(Workspace.id == workspace.id)
        .populate_existing()
        .with_for_update(skip_locked=True)
        .first()
    )
    if current is None or not current.is_active or current.trashed_at is not None:
        return False
    if current.created_by != workspace.created_by:
        return False
    if (current.retention_notice or {}) != (workspace.retention_notice or {}):
        return False
    return window_for(db, current) == days

def ask_instance(address: str, workspace_id, days, dry_run: bool, timeout: float) -> dict | None:
    """One instance's answer about one workspace, or None if it did not give one."""
    body = json.dumps(
        {
            "workspace_id": str(workspace_id),
            "older_than_days": days,
            "dry_run": dry_run,
        }
    ).encode()
    return admin_call(address, RETIRE_PATH, body, timeout)


def _holder(answers: list[tuple[str, dict]]) -> str | None:
    """The address of the instance holding the workspace, if one does."""
    for address, answer in answers:
        if answer.get("loaded"):
            return address
    return None


def sweep_workspace(
    workspace: Workspace,
    days,
    enforce: bool,
    ask=ask_instance,
    timeout=None,
    unnoticed=None,
    db=None,
) -> dict:
    """Report, and optionally remove, one workspace's expired environments.

    ``unnoticed`` maps the expired list to the environments in it that have
    not had their notice. The instance call removes everything past the window
    at once, so when that list is not empty nothing is removed this pass and
    the result names them under ``held``.

    ``db``, when given, is used to recheck the owner, plan and bypass under row
    locks that stay held until the removal call returns; if anything changed,
    the workspace is skipped for this pass.
    """
    timeout = settings.RETENTION_TIMEOUT if timeout is None else timeout
    addresses = instance_addresses()
    answers = []
    for address in addresses:
        answer = ask(address, workspace.id, days, True, timeout)
        if answer is not None:
            answers.append((address, answer))

    expired = sorted({eid for _address, answer in answers for eid in answer.get("envs", [])})
    result = {
        "workspace": workspace.slug,
        "days": days,
        "expired": expired,
        "removed": 0,
        "enforced": bool(enforce),
    }
    if not expired or not enforce:
        return result
    held = unnoticed(expired) if unnoticed is not None else []
    if held:
        result["held"] = held
        logger.info("retention: %s held, %d env(s) not warned long enough", workspace.slug, len(held))
        return result

    target = _holder(answers)
    if target is None and len(answers) == len(addresses):
        target = addresses[0] if addresses else None
    if target is None:
        logger.warning("retention: %s skipped, an instance did not answer", workspace.slug)
        return result
    if db is None:
        done = ask(target, workspace.id, days, False, timeout)
    else:
        # The locks taken by unchanged() are held across the removal call, so a
        # plan, bypass or owner change waits for it instead of slipping in
        # between the check and the removal. Always end the transaction.
        try:
            if not unchanged(db, workspace, days):
                logger.info("retention: %s skipped, it changed during the sweep", workspace.slug)
                return result
            done = ask(target, workspace.id, days, False, timeout)
        finally:
            db.commit()
    result["removed"] = (done or {}).get("removed", 0)
    return result


def sweep(db: Session, enforce: bool | None = None, ask=ask_instance) -> dict:
    """Visit every workspace, reporting and optionally removing what has aged out.

    An account on a plan that keeps everything is skipped without asking any
    instance, which is most of the cost of this when the paid plans are the ones
    with work in them.

    The database is read first and its transaction ended before any instance
    is asked, so a sweep that waits on slow instances holds nothing open.

    With email configured, a workspace is only enforced once ``unnoticed``
    finds every environment it would remove named in a warning old enough.
    The notice is the one loaded here, so a warning sent later in the same pass
    cannot authorize this removal.
    """
    enforce = enforcing() if enforce is None else enforce
    now = utcnow()
    due = []
    for workspace in sweepable(db):
        days = window_for(db, workspace)
        if days:
            due.append(
                (
                    SimpleNamespace(
                        id=workspace.id,
                        slug=workspace.slug,
                        created_by=workspace.created_by,
                        retention_notice=dict(workspace.retention_notice or {}),
                    ),
                    days,
                )
            )
    db.commit()

    summary = {"visited": 0, "with_expired": 0, "removed": 0, "workspaces": []}
    for workspace, days in due:
        summary["visited"] += 1
        notice = workspace.retention_notice
        result = sweep_workspace(
            workspace,
            days,
            enforce,
            ask=ask,
            unnoticed=lambda envs, notice=notice: unnoticed(notice, envs, now),
            db=db,
        )
        if not result["expired"]:
            continue
        summary["with_expired"] += 1
        summary["removed"] += result["removed"]
        summary["workspaces"].append(result)
        logger.info(
            "retention: %s keeps %s days, %d env(s) past it, %d removed",
            result["workspace"],
            days,
            len(result["expired"]),
            result["removed"],
        )
    return summary


_SWEEP_LOCK = 7234092


@contextlib.contextmanager
def only_sweep(bind=None, key=_SWEEP_LOCK):
    bind = bind or engine
    if bind.dialect.name != "postgresql":
        yield True
        return
    with bind.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        mine = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar())
        try:
            yield mine
        finally:
            if mine:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})


def _moment(value) -> datetime.datetime | None:
    """``value`` as an aware datetime, reading ISO strings and taking naive ones as UTC."""
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value


def unnoticed(notice: dict | None, envs, now: datetime.datetime | None = None) -> list:
    """The environments in ``envs`` that may not be removed yet for want of notice.

    With email configured, an environment may go only once a warning that named
    it was sent at least ``RETENTION_WARN_DAYS`` earlier. One with no entry in
    ``notice`` was never named, or its notice was cleared by a plan, bypass or
    owner change. Email that is not configured holds nothing back, so
    enforcement keeps working without a relay.
    """
    if not outbound.configured():
        return []
    now = now or utcnow()
    grace = datetime.timedelta(days=max(settings.RETENTION_WARN_DAYS, 1))
    notice = notice or {}
    held = []
    for env in envs:
        named = _moment(notice.get(env))
        if named is None or now - named < grace:
            held.append(env)
    return held


def sweep_once(ask=ask_instance) -> dict | None:
    """Remove what an earlier warning covered, then warn about the next window.

    Removal runs first and reads the notice already stored, so the message
    this pass sends cannot authorize deleting in this pass. An overdue
    environment therefore stays until a warning naming it has had
    ``RETENTION_WARN_DAYS`` of notice. The warning afterwards is the one the
    owner reads before a later pass removes that work. With email
    unconfigured, removal is unchanged and no warning is sent.
    """
    with only_sweep() as mine:
        if not mine:
            return None
        db = SessionLocal()
        try:
            summary = sweep(db, ask=ask)
            try:
                warn_owners(db, ask=ask)
            except Exception:
                logger.exception("retention: warning owners failed")
                db.rollback()
            return summary
        finally:
            db.close()


_SOONEST = 0.01


def expiring(
    workspace: Workspace, older_than_days: float, ask=ask_instance, timeout=None, complete=False
) -> list | None:
    """Environments older than the given age, from whichever instances answer.

    None when no instance answered, so the console can say it does not know
    rather than that nothing is going. With ``complete``, also None when any
    instance did not answer, for a caller that must not act on a partial list.
    """
    addresses = instance_addresses()
    if not addresses:
        return None
    timeout = settings.VISDOM_ACTIVITY_TIMEOUT if timeout is None else timeout
    days = max(older_than_days, _SOONEST)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(addresses)) as pool:
        answers = list(pool.map(lambda a: ask(a, workspace.id, days, True, timeout), addresses))
    answered = [answer for answer in answers if answer is not None]
    if not answered or (complete and len(answered) < len(answers)):
        return None
    return sorted({eid for answer in answered for eid in answer.get("envs", [])})


def notice(db: Session, workspace: Workspace, ask=ask_instance, today: datetime.date | None = None) -> dict:
    """What a member should be told about how long this workspace keeps work.

    ``state`` is one of ``forever`` (the plan keeps everything), ``not_enforced``
    (the plan has a window but nothing is deleted yet), ``scheduled`` (deleting
    starts on ``starts_on``) or ``active``. ``expiring`` lists what goes next:
    on the start day when scheduled, within ``warn_days`` when active.
    """
    today = today or utcnow().date()
    plan = plan_for(db, workspace)
    days = window_for(db, workspace)
    result = {
        "plan": plan.name if plan is not None else None,
        "days": days,
        "state": "forever",
        "starts_on": None,
        "warn_days": settings.RETENTION_WARN_DAYS,
        "expiring": None,
    }
    if not days:
        return result
    if not settings.RETENTION_ENFORCE:
        result["state"] = "not_enforced"
        return result

    starts = settings.RETENTION_STARTS
    if starts is not None and today < starts:
        result["state"] = "scheduled"
        result["starts_on"] = starts
        ahead = (starts - today).days
    else:
        result["state"] = "active"
        ahead = settings.RETENTION_WARN_DAYS
    if workspace.is_active:
        result["expiring"] = expiring(workspace, days - ahead, ask=ask)
    return result


def warn_owners(
    db: Session,
    ask=ask_instance,
    now: datetime.datetime | None = None,
    clock=None,
) -> int:
    """Email each owner whose workspace has work about to be removed, and keep notice current.

    The console banner only reaches someone who opens the console. An email
    goes out when the list of what goes next has an environment no earlier
    warning named, and at most once per ``RETENTION_WARN_DAYS`` per workspace,
    so a daily sweep does not repeat it. Environments already named keep the
    date they were first named. An environment that has left the list, because
    it was used again or already removed, loses its notice, so it gets a fresh
    one if it ages out again. While deleting is still scheduled, nobody is
    emailed until the start day is within ``RETENTION_WARN_DAYS``, so a far-off
    start does not mean an email every few days until then.

    Only a message the relay took counts as a warning, so with email not set
    up, or a failed send, the next sweep tries again. The stored time is the
    handoff for that workspace, not the start of the batch. A failure while
    building or sending one message is logged and the rest of the batch still
    runs. Notice is written only if the owner, the plan window, and the notice
    are still what was read before the send, so a reset during delivery is not
    overwritten. A workspace is skipped when any instance did not answer, since
    the list of what goes would be incomplete. As in ``sweep``, the database is
    read first and the transaction ended before any instance is asked. Returns
    how many warnings were recorded.
    """
    if not outbound.configured() or not settings.RETENTION_ENFORCE:
        return 0
    clock = _warning_clock(now, clock)
    moment = clock()
    today = moment.date()
    starts = settings.RETENTION_STARTS
    if starts is not None and today < starts:
        ahead = (starts - today).days
        if ahead > settings.RETENTION_WARN_DAYS:
            return 0
        starts_on = starts
    else:
        ahead = settings.RETENTION_WARN_DAYS
        starts_on = None
    gap = datetime.timedelta(days=max(settings.RETENTION_WARN_DAYS, 1))

    due = []
    for workspace in sweepable(db):
        owner = workspace.creator
        if owner is None or not owner.email:
            continue
        days = window_for(db, workspace)
        if not days:
            continue
        due.append(
            (
                SimpleNamespace(
                    id=workspace.id,
                    name=workspace.name,
                    created_by=workspace.created_by,
                    retention_warned_at=workspace.retention_warned_at,
                    retention_notice=workspace.retention_notice,
                ),
                owner.email,
                days,
            )
        )
    db.commit()

    grace_days = max(settings.RETENTION_WARN_DAYS, 1)
    sent = 0
    for workspace, email, days in due:
        try:
            envs = expiring(workspace, days - ahead, ask=ask, complete=True)
            if envs is None:
                continue
            notice = dict(workspace.retention_notice or {})
            kept = {env: when for env, when in notice.items() if env in envs}
            new = [env for env in envs if env not in kept]
            last = _moment(workspace.retention_warned_at)
            if new and (last is None or clock() - last >= gap):
                delivered = outbound.send_retention_warning_email(
                    email,
                    workspace.name,
                    days,
                    new,
                    starts_on,
                    settings.FRONTEND_URL,
                    grace_days,
                    earlier=sorted(kept),
                )
                if not delivered:
                    # What left the list loses its notice even though nothing
                    # new was named, or a stale date could authorize removal.
                    if kept != notice:
                        _store_notice(db, workspace, days, kept, workspace.retention_warned_at)
                    continue
                handed = clock()
                kept.update({env: handed.isoformat() for env in new})
                if _store_notice(db, workspace, days, kept, handed):
                    sent += 1
            elif kept != notice:
                _store_notice(db, workspace, days, kept, workspace.retention_warned_at)
        except Exception:
            logger.exception("retention: warning %s failed", workspace.id)
            db.rollback()
    return sent


def _warning_clock(now, clock):
    """The clock for one warning pass.

    ``clock`` is read at the start and again after each accepted send, so a
    slow batch does not date every message from when the pass began. ``now``
    is a fixed clock for a test that does not need it to move.
    """
    if clock is not None:
        return clock
    if now is not None:
        return lambda: now
    return utcnow


def _same_warning(left, right) -> bool:
    """True when both warning times are missing or name the same moment, naive read as UTC."""
    if left is None or right is None:
        return left is None and right is None
    if left.tzinfo is None:
        left = left.replace(tzinfo=datetime.timezone.utc)
    if right.tzinfo is None:
        right = right.replace(tzinfo=datetime.timezone.utc)
    return left == right


def _store_notice(db: Session, workspace, days: int, notice: dict, warned_at) -> bool:
    """Store ``notice`` and ``warned_at`` unless the row no longer matches what was read.

    The owner, the plan window, the last warning time and the notice are the
    ones read before the relay was called. A transfer or a plan change commits
    its own reset while the send is in flight; writing over that reset would
    treat the old message as notice for the new situation.
    """
    row = db.query(Workspace).filter(Workspace.id == workspace.id).with_for_update().one_or_none()
    if (
        row is None
        or row.created_by != workspace.created_by
        or not _same_warning(row.retention_warned_at, workspace.retention_warned_at)
        or (row.retention_notice or {}) != (workspace.retention_notice or {})
        or window_for(db, row) != days
    ):
        # End the lock without writing. Rollback would also undo a reset that
        # was committed on this same session, which is how the tests, and a
        # request sharing the gateway session, observe it.
        db.commit()
        return False
    row.retention_warned_at = warned_at
    row.retention_notice = notice or None
    db.commit()
    return True
