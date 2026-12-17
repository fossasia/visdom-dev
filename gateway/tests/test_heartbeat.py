# Copyright 2017-present, The Visdom Authors
import datetime

from app import heartbeat
from app.models import utcnow


def test_standing_off_when_interval_not_positive(db_session):
    assert heartbeat.standing(db_session, heartbeat.USAGE, 0) == (True, "off")
    assert heartbeat.standing(db_session, heartbeat.USAGE, -60) == (True, "off")


def test_standing_ok_at_exact_allowance_boundary(db_session):
    now = utcnow()
    heartbeat.mark(db_session, heartbeat.USAGE, now - datetime.timedelta(seconds=300))
    db_session.commit()
    assert heartbeat.standing(db_session, heartbeat.USAGE, 60, now=now) == (True, "ok")


def test_standing_stopped_one_second_past_allowance(db_session):
    now = utcnow()
    heartbeat.mark(db_session, heartbeat.USAGE, now - datetime.timedelta(seconds=301))
    db_session.commit()
    assert heartbeat.standing(db_session, heartbeat.USAGE, 60, now=now) == (
        False,
        "last ran 5 minutes ago",
    )


def test_standing_stopped_just_past_allowance_by_fraction(db_session):
    now = utcnow()
    heartbeat.mark(
        db_session, heartbeat.USAGE, now - datetime.timedelta(seconds=300.5)
    )
    db_session.commit()
    assert heartbeat.standing(db_session, heartbeat.USAGE, 60, now=now) == (
                False,
                "last ran 5 minutes ago",
    )
    

def test_standing_allowance_scales_with_interval(db_session):
    now = utcnow()
    heartbeat.mark(db_session, heartbeat.USAGE, now - datetime.timedelta(seconds=3000))
    db_session.commit()
    assert heartbeat.standing(db_session, heartbeat.USAGE, 600, now=now) == (True, "ok")
    heartbeat.mark(db_session, heartbeat.USAGE, now - datetime.timedelta(seconds=3001))
    db_session.commit()
    assert heartbeat.standing(db_session, heartbeat.USAGE, 600, now=now) == (
        False,
        "last ran 50 minutes ago",
    )


def test_standing_never_run_boundary(db_session, monkeypatch):
    now = utcnow()
    monkeypatch.setattr(heartbeat, "STARTED", now - datetime.timedelta(seconds=300))
    assert heartbeat.standing(db_session, heartbeat.USAGE, 60, now=now) == (
        True,
        "waiting for the first run",
    )
    monkeypatch.setattr(heartbeat, "STARTED", now - datetime.timedelta(seconds=301))
    assert heartbeat.standing(db_session, heartbeat.USAGE, 60, now=now) == (
        False,
        "has never run",
    )


def test_last_adds_utc_timezone_to_naive_timestamp(db_session):
    naive = datetime.datetime(2026, 12, 17, 10, 0, 0)
    heartbeat.mark(db_session, heartbeat.USAGE, naive)
    db_session.commit()
    beat = heartbeat.last(db_session, heartbeat.USAGE)
    assert beat == naive.replace(tzinfo=datetime.timezone.utc)


def test_last_unknown_name_returns_none(db_session):
    assert heartbeat.last(db_session, "no-such-job") is None
