# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Shared filters and calendar dates for the three staff account tables."""

from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlencode

from markupsafe import Markup
from sqlalchemy import func, or_, select
from starlette.exceptions import HTTPException

from app.models import User

RECENT = ("Today", "Yesterday", *(f"{n} days ago" for n in range(2, 7)), "A week ago")
EXACT_DAYS = {"today": 0, "yesterday": 1, **{f"day_{n}": n for n in range(2, 8)}}
DATE_OPTIONS = {
    **{key: RECENT[n] for key, n in EXACT_DAYS.items()},
    "week": "Within a week",
    "older_week": "Over a week ago",
    "month": "Within 30 days",
    "older_month": "Over 30 days ago",
}
COLUMNS = {
    "email": User.email,
    "username": User.username,
    "tier": User.tier,
    "created_at": User.created_at,
    "last_login_at": User.last_login_at,
}
PLAN_CHOICES = select(User.tier).where(User.tier.isnot(None)).distinct().order_by(User.tier)


def account_date(value: datetime | None, today: date, empty=""):
    """Use the same UTC calendar boundaries as the filters, including in SQLite."""
    if value is None:
        return empty
    moment = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    days = (today - moment.date()).days
    label = RECENT[days] if 0 <= days < len(RECENT) else moment.date().isoformat()
    return Markup('<time datetime="{}" title="{}">{}</time>').format(
        moment.isoformat(), moment.strftime("%Y-%m-%d %H:%M UTC"), label
    )


def search_accounts(stmt, term):
    wanted = term.strip().lower()
    return stmt.filter(
        or_(
            func.lower(User.email).contains(wanted, autoescape=True),
            func.lower(User.username).contains(wanted, autoescape=True),
        )
    )


def _by_date(stmt, column, period, today):
    if not period:
        return stmt
    if period == "never" and column is User.last_login_at:
        return stmt.filter(column.is_(None))
    if period not in DATE_OPTIONS:
        raise HTTPException(400, "Invalid account date filter.")
    midnight = datetime.combine(today, time.min, tzinfo=timezone.utc)
    if period in EXACT_DAYS:
        start = midnight - timedelta(days=EXACT_DAYS[period])
        return stmt.filter(column >= start, column < start + timedelta(days=1))
    start = midnight - timedelta(days=7 if period.endswith("week") else 30)
    if period.startswith("older_"):
        return stmt.filter(column < start)
    return stmt.filter(column >= start, column < midnight + timedelta(days=1))


class AccountFilters:
    """The two lists on Account trash keep separate query parameters."""

    date_options = DATE_OPTIONS

    def __init__(self, params, section, today):
        self.section = section
        self.today = today
        self.prefix = "trash_" if section == "trash" else ""
        self.search_key = "search" if section == "users" else self.prefix + "q"
        self.search = params.get(self.search_key, "").strip()
        self.plan = params.get(self.prefix + "plan", "")
        self.joined = params.get(self.prefix + "joined", "")
        self.last_login = params.get(self.prefix + "last_login", "")
        default = {"users": "created_at", "trash": "trashed_at", "accounts": "email"}[section]
        self.sort_by = params.get(self.prefix + "sortBy") or default
        self.columns = {**COLUMNS, "trashed_at": User.trashed_at} if section == "trash" else COLUMNS
        if self.sort_by not in self.columns:
            raise HTTPException(400, "Invalid sortBy parameter")
        direction = "desc" if section != "accounts" and not params.get(self.prefix + "sortBy") else "asc"
        self.sort = params.get(self.prefix + "sort", direction)
        if self.sort not in ("asc", "desc"):
            raise HTTPException(400, "Invalid sort direction.")

        keys = {"plan", "joined", "last_login", "sortBy", "sort", "page"}
        if section == "users":
            keys.update(("search", "pageSize"))
        else:
            keys.add("q")
            keys |= {"trash_" + k for k in keys}
        self.query = {k: v for k, v in params.items() if k in keys and v}
        fields = {self.prefix + k for k in ("plan", "joined", "last_login", "page")}
        fields.add(self.search_key)
        self.keep = {k: v for k, v in self.query.items() if k not in fields}
        self.filtered = bool(self.search or self.plan or self.joined or self.last_login)

    def page(self, count, size):
        # A bulk move may have emptied the last page since the previous request.
        try:
            number = int(self.query.get(self.prefix + "page", 1))
        except ValueError as exc:
            raise HTTPException(400, "Invalid account page.") from exc
        return max(1, min(number, (count + size - 1) // size))

    def clear_link(self):
        return "?" + urlencode(self.keep) + "#" + self.section

    def apply(self, stmt):
        if self.plan:
            stmt = stmt.filter(User.tier == self.plan)
        stmt = _by_date(stmt, User.created_at, self.joined, self.today)
        return _by_date(stmt, User.last_login_at, self.last_login, self.today)

    def order(self, stmt):
        column = self.columns[self.sort_by]
        ordering = column.desc() if self.sort == "desc" else column.asc()
        return stmt.order_by(ordering.nulls_last(), User.id)

    def link(self, **changes):
        query = {**self.query, **{self.prefix + k: v for k, v in changes.items()}}
        return "?" + urlencode(query) + "#" + self.section

    def sort_link(self, key):
        direction = "desc" if key in ("created_at", "last_login_at", "trashed_at") else "asc"
        if self.sort_by == key:
            direction = "asc" if self.sort == "desc" else "desc"
        return self.link(sortBy=key, sort=direction, page=1)
