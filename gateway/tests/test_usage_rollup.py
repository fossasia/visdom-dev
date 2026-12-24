# Copyright 2017-present, The Visdom Authors
"""Folding the instances' live counters into durable hourly rows.

Each instance's counters are cumulative since it started, so a sample is worth
only its difference from the one before. These pin the three ways that goes
wrong: differencing a sum across instances, losing the baseline on a restart,
and more than one worker folding the same tick.
"""
import datetime
import uuid

from sqlalchemy import event

from app import usage_rollup
from app.models import UsageBaseline, WorkspaceUsageHour
from app.usage import latest_storage

A = "visdom-1:8097"
B = "visdom-2:8097"
UTC = datetime.timezone.utc


def _entry(workspace_id, writes=0, broadcasts=0, stored=0, hour=None, mask=0):
    entry = {
        "workspace_id": workspace_id,
        "writes": writes,
        "broadcasts": broadcasts,
        "broadcast_bytes": 0,
        "bytes": stored,
    }
    if hour is not None:
        entry["active_hour"] = hour
        entry["active_minutes_mask"] = mask
    return entry


def _tick(db, *answers, when=None):
    return usage_rollup.sample_once(db, lambda: list(answers), when=when)


def _epoch_hour(year, month, day, hour):
    return int(datetime.datetime(year, month, day, hour, tzinfo=UTC).timestamp() // 3600)


def _rows(db):
    return db.query(WorkspaceUsageHour).all()


def _slot(writes=0, broadcasts=0, peak_bytes=0, hour=None, mask=0):
    return {
        "writes": writes,
        "broadcasts": broadcasts,
        "broadcast_bytes": 0,
        "peak_bytes": peak_bytes,
        "hour": hour,
        "mask": mask,
    }


def _capture_row_lookups(db, action):
    statements = []
    connection = db.connection()

    def capture(_conn, _cursor, statement, parameters, _context, _many):
        statements.append((statement, parameters))

    event.listen(connection, "before_cursor_execute", capture)
    try:
        result = action()
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    lookups = [
        (statement, parameters)
        for statement, parameters in statements
        if statement.lstrip().lower().startswith("select")
        and "from workspace_usage_hours" in statement.lower()
        and "max(workspace_usage_hours.hour_start)" not in statement.lower()
    ]
    return result, lookups


def _bound_workspace_hour_pairs(lookups):
    pairs = []
    for _statement, parameters in lookups:
        for index in range(0, len(parameters), 2):
            workspace_id = uuid.UUID(str(parameters[index]))
            bucket = parameters[index + 1]
            if not isinstance(bucket, datetime.datetime):
                bucket = datetime.datetime.fromisoformat(str(bucket))
            pairs.append((workspace_id, bucket.replace(tzinfo=None)))
    return pairs


def test_the_hour_bucket_is_the_top_of_the_hour():
    moment = datetime.datetime(2026, 5, 4, 13, 47, 31, 900, UTC)
    assert usage_rollup.hour_start(moment) == datetime.datetime(2026, 5, 4, 13, tzinfo=UTC)


def test_an_epoch_hour_names_the_top_of_that_hour():
    assert usage_rollup.hour_of(_epoch_hour(2026, 5, 4, 10)) == datetime.datetime(
        2026, 5, 4, 10, tzinfo=UTC
    )


def test_a_counter_is_worth_only_what_is_new():
    assert usage_rollup.counter_delta(0, 10) == 10
    assert usage_rollup.counter_delta(10, 25) == 15
    assert usage_rollup.counter_delta(10, 10) == 0


def test_one_instance_going_backwards_means_it_restarted():
    assert usage_rollup.counter_delta(500, 7) == 7


def test_a_mask_counts_the_minutes_it_marks():
    assert usage_rollup.active_minutes_from(0b1011) == 3
    assert usage_rollup.active_minutes_from((1 << 60) - 1) == 60
    assert usage_rollup.active_minutes_from(None) == 0


def test_without_postgres_the_tick_is_always_taken(db_session):
    assert usage_rollup.take_tick(db_session) is True


def test_a_workspace_seen_for_the_first_time_only_gets_a_baseline(
    client, make_user, make_workspace, db_session
):
    """There is no telling how much of a first total was banked before, so
    none of it is billed."""
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=100)]))

    assert _rows(db_session) == []
    baseline = db_session.get(UsageBaseline, {"instance": A, "workspace_id": ws})
    assert baseline.writes == 100


def test_the_next_sample_records_only_the_difference(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=100)]))
    _tick(db_session, (A, True, [_entry(ws, writes=130)]))

    assert _rows(db_session)[0].writes == 30


def test_a_gateway_restart_does_not_bill_history_again(
    client, make_user, make_workspace, db_session
):
    """The baseline is in the database, so a fresh process reading the same
    totals finds nothing new rather than the instance's whole lifetime."""
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=100)]))
    _tick(db_session, (A, True, [_entry(ws, writes=150)]))
    _tick(db_session, (A, True, [_entry(ws, writes=150)]))

    assert _rows(db_session)[0].writes == 50


def test_one_instance_restarting_does_not_bill_the_others_totals(
    client, make_user, make_workspace, db_session
):
    """Summed, 200 then 113 reads as a reset worth 113. Per instance it is
    only the 3 the restarted one has counted since."""
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=100)]), (B, True, [_entry(ws, writes=100)]))
    _tick(db_session, (A, True, [_entry(ws, writes=110)]), (B, True, [_entry(ws, writes=100)]))
    _tick(db_session, (A, True, [_entry(ws, writes=110)]), (B, True, [_entry(ws, writes=3)]))

    assert _rows(db_session)[0].writes == 13


def test_new_counts_from_different_instances_add_up(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=0)]), (B, True, [_entry(ws, writes=0)]))
    _tick(db_session, (A, True, [_entry(ws, writes=10)]), (B, True, [_entry(ws, writes=5)]))

    assert _rows(db_session)[0].writes == 15


def test_an_instance_that_did_not_answer_is_caught_up_when_it_does(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=100)]))
    _tick(db_session, (A, False, []))
    _tick(db_session, (A, True, [_entry(ws, writes=140)]))

    assert _rows(db_session)[0].writes == 40


def test_the_same_minute_on_two_instances_is_one_minute(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    hour = _epoch_hour(2026, 5, 4, 10)
    _tick(
        db_session,
        (A, True, [_entry(ws, hour=hour, mask=0b01)]),
        (B, True, [_entry(ws, hour=hour, mask=0b11)]),
        when=datetime.datetime(2026, 5, 4, 10, 30, tzinfo=UTC),
    )

    assert _rows(db_session)[0].active_minutes == 2


def test_active_minutes_land_on_the_hour_they_belong_to(
    client, make_user, make_workspace, db_session
):
    """A tick just after the hour turns can still carry the last hour's mask."""
    ws = make_workspace(make_user())["id"]
    _tick(
        db_session,
        (A, True, [_entry(ws, hour=_epoch_hour(2026, 5, 4, 10), mask=0b111)]),
        when=datetime.datetime(2026, 5, 4, 11, 0, 30, tzinfo=UTC),
    )

    (row,) = _rows(db_session)
    assert row.hour_start.hour == 10
    assert row.active_minutes == 3


def test_the_hour_keeps_its_highest_minute_count(
    client, make_user, make_workspace, db_session
):
    """An instance restarting mid-hour starts its mask again; that must not
    lower what the hour already has."""
    ws = make_workspace(make_user())["id"]
    hour = _epoch_hour(2026, 5, 4, 10)
    when = datetime.datetime(2026, 5, 4, 10, 30, tzinfo=UTC)
    _tick(db_session, (A, True, [_entry(ws, hour=hour, mask=0b111)]), when=when)
    _tick(db_session, (A, True, [_entry(ws, hour=hour, mask=0b1)]), when=when)

    assert _rows(db_session)[0].active_minutes == 3


def test_minutes_from_before_a_restart_are_kept(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    hour = _epoch_hour(2026, 5, 4, 10)
    when = datetime.datetime(2026, 5, 4, 10, 30, tzinfo=UTC)
    _tick(db_session, (A, True, [_entry(ws, hour=hour, mask=0b111)]), when=when)
    _tick(db_session, (A, True, [_entry(ws, hour=hour, mask=0b11000)]), when=when)

    assert _rows(db_session)[0].active_minutes == 5


def test_minutes_from_an_instance_that_stopped_answering_are_kept(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    hour = _epoch_hour(2026, 5, 4, 10)
    when = datetime.datetime(2026, 5, 4, 10, 30, tzinfo=UTC)
    _tick(db_session, (A, True, [_entry(ws, hour=hour, mask=0b1111)]), when=when)
    _tick(db_session, (B, True, [_entry(ws, hour=hour, mask=0b110000)]), when=when)

    assert _rows(db_session)[0].active_minutes == 6


def test_stored_bytes_is_the_largest_reading_not_a_sum(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, stored=900)]), (B, True, [_entry(ws, stored=500)]))
    _tick(db_session, (A, True, [_entry(ws, stored=800)]))

    assert _rows(db_session)[0].peak_bytes == 900


def test_storage_reads_the_latest_reading_within_the_hour(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, stored=900)]))
    _tick(db_session, (A, True, [_entry(ws, stored=100)]))

    row = _rows(db_session)[0]
    assert row.peak_bytes == 900
    assert latest_storage(db_session, [row.workspace_id]) == {row.workspace_id: 100}


def test_different_hours_are_different_rows(client, make_user, make_workspace, db_session):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, writes=0)]))
    _tick(
        db_session,
        (A, True, [_entry(ws, writes=4)]),
        when=datetime.datetime(2026, 5, 4, 10, 30, tzinfo=UTC),
    )
    _tick(
        db_session,
        (A, True, [_entry(ws, writes=9)]),
        when=datetime.datetime(2026, 5, 4, 11, 5, tzinfo=UTC),
    )

    assert sorted(row.writes for row in _rows(db_session)) == [4, 5]


def test_a_workspace_the_database_does_not_know_is_skipped(db_session):
    """The instances report from disk, which can outlive the row."""
    _tick(db_session, (A, True, [_entry("not-a-uuid", writes=5)]))
    _tick(db_session, (A, True, [_entry("not-a-uuid", writes=9)]))
    assert _rows(db_session) == []


def test_a_tick_that_reaches_nobody_records_nothing(db_session):
    def unreachable():
        raise OSError("no instance answered")

    assert usage_rollup.sample_once(db_session, unreachable) == 0
    assert db_session.query(UsageBaseline).count() == 0


def test_a_row_with_unreadable_numbers_is_skipped_and_the_rest_still_count(
    client, make_user, make_workspace, db_session
):
    good = make_workspace(make_user())["id"]
    bad = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(good, writes=1), _entry(bad, writes=1)]))
    _tick(
        db_session,
        (
            A,
            True,
            [
                _entry(good, writes=6),
                {**_entry(bad), "writes": "lots"},
                {**_entry(bad), "bytes": -5},
                {**_entry(bad), "broadcasts": float("inf")},
                {**_entry(bad), "active_hour": 10**12, "active_minutes_mask": 1},
                {**_entry(bad), "active_hour": 5, "active_minutes_mask": 1 << 61},
                {"workspace_id": ["not", "a", "string"]},
                "not a row",
            ],
        ),
    )

    rows = _rows(db_session)
    assert [(str(row.workspace_id), row.writes) for row in rows] == [(good, 5)]
    baseline = db_session.get(UsageBaseline, {"instance": A, "workspace_id": bad})
    assert baseline.writes == 1


def test_a_reading_keeps_good_numbers_as_numbers():
    checked = usage_rollup.reading(
        {"workspace_id": "w", "writes": "7", "bytes": None, "active_hour": 3}
    )
    assert checked == {
        "workspace_id": "w",
        "writes": 7,
        "broadcasts": 0,
        "broadcast_bytes": 0,
        "bytes": 0,
        "active_hour": 3,
        "active_minutes_mask": 0,
    }


def test_a_workspace_emptied_out_drops_to_zero_storage(
    client, make_user, make_workspace, db_session
):
    ws = make_workspace(make_user())["id"]
    _tick(db_session, (A, True, [_entry(ws, stored=900)]), when=datetime.datetime(2026, 5, 4, 10, tzinfo=UTC))
    _tick(db_session, (A, True, [_entry(ws, stored=0)]), when=datetime.datetime(2026, 5, 4, 11, tzinfo=UTC))
    _tick(db_session, (A, True, [_entry(ws, stored=0)]), when=datetime.datetime(2026, 5, 4, 12, tzinfo=UTC))

    workspace_id = _rows(db_session)[0].workspace_id
    assert latest_storage(db_session, [workspace_id]) == {workspace_id: 0}
    assert len(_rows(db_session)) == 2


def test_existing_and_missing_rollup_rows_keep_exact_totals_across_samples(
    client, make_user, make_workspace, db_session
):
    first = make_workspace(make_user())["id"]
    second = make_workspace(make_user())["id"]
    when = datetime.datetime(2026, 5, 4, 14, tzinfo=UTC)
    hour = _epoch_hour(2026, 5, 4, 13)
    db_session.add(
        WorkspaceUsageHour(
            workspace_id=uuid.UUID(first),
            hour_start=when,
            active_minutes=1,
            writes=7,
            broadcasts=2,
            broadcast_bytes=3,
            peak_bytes=80,
            current_bytes=70,
            minutes_mask=0b1,
        )
    )
    db_session.commit()

    for writes, broadcasts, first_bytes, second_bytes in (
        (100, 10, 100, 200),
        (110, 15, 120, 240),
        (110, 15, 120, 240),
    ):
        _tick(
            db_session,
            (
                A,
                True,
                [
                    _entry(first, writes=writes, broadcasts=broadcasts, stored=first_bytes, hour=hour, mask=0b11),
                    _entry(
                        second,
                        writes=writes * 2,
                        broadcasts=broadcasts * 2,
                        stored=second_bytes,
                        hour=hour,
                        mask=0b1,
                    ),
                ],
            ),
            when=when,
        )

    rows = {(str(row.workspace_id), row.hour_start.hour): row for row in _rows(db_session)}
    assert set(rows) == {(first, 14), (first, 13), (second, 14), (second, 13)}
    first_primary, first_activity = rows[(first, 14)], rows[(first, 13)]
    second_primary, second_activity = rows[(second, 14)], rows[(second, 13)]
    assert (first_primary.writes, first_primary.broadcasts) == (17, 7)
    assert (first_primary.peak_bytes, first_primary.current_bytes) == (120, 120)
    assert (first_primary.minutes_mask, first_primary.active_minutes) == (0b1, 1)
    assert (first_activity.minutes_mask, first_activity.active_minutes) == (0b11, 2)
    assert (second_primary.writes, second_primary.broadcasts) == (20, 10)
    assert (second_primary.peak_bytes, second_primary.current_bytes) == (240, 240)
    assert (second_activity.minutes_mask, second_activity.active_minutes) == (0b1, 1)


def test_rollup_rows_are_preloaded_in_one_batched_query(
    client, make_user, make_workspace, db_session
):
    workspace_ids = [
        make_workspace(make_user())["id"]
        for _ in range(4)
    ]
    when = datetime.datetime(2026, 5, 4, 13, tzinfo=UTC)
    existing = WorkspaceUsageHour(
        workspace_id=uuid.UUID(workspace_ids[1]),
        hour_start=when,
        writes=9,
        broadcasts=0,
        broadcast_bytes=0,
        active_minutes=0,
        peak_bytes=0,
        current_bytes=0,
        minutes_mask=0,
    )
    db_session.add(existing)
    db_session.commit()
    totals = {workspace_id: _slot(writes=1) for workspace_id in workspace_ids}

    folded, lookups = _capture_row_lookups(
        db_session, lambda: usage_rollup.record(db_session, totals, when=when)
    )

    assert folded == 4
    assert len(lookups) == 1
    statement, _parameters = lookups[0]
    assert "workspace_usage_hours.workspace_id, workspace_usage_hours.hour_start" in statement.lower()
    assert " in (values " in statement.lower()
    expected_pairs = {
        (uuid.UUID(workspace_id), when.replace(tzinfo=None))
        for workspace_id in workspace_ids
    }
    bound_pairs = _bound_workspace_hour_pairs(lookups)
    assert len(bound_pairs) == len(set(bound_pairs))
    assert set(bound_pairs) == expected_pairs

    db_session.flush()
    rows = db_session.query(WorkspaceUsageHour).all()
    assert len(rows) == 4
    assert db_session.get(
        WorkspaceUsageHour, (uuid.UUID(workspace_ids[1]), when)
    ) is existing
    assert existing.writes == 10


def test_rollup_row_preload_chunks_large_candidate_sets(
    client, make_user, make_workspace, db_session, monkeypatch
):
    workspace_ids = [
        make_workspace(make_user())["id"]
        for _ in range(5)
    ]
    when = datetime.datetime(2026, 5, 4, 13, tzinfo=UTC)
    existing_rows = [
        WorkspaceUsageHour(
            workspace_id=uuid.UUID(workspace_id),
            hour_start=when,
            writes=initial_writes,
            broadcasts=0,
            broadcast_bytes=0,
            active_minutes=0,
            peak_bytes=0,
            current_bytes=0,
            minutes_mask=0,
        )
        for workspace_id, initial_writes in (
            (workspace_ids[0], 10),
            (workspace_ids[4], 20),
        )
    ]
    db_session.add_all(existing_rows)
    db_session.commit()
    totals = {workspace_id: _slot(writes=1) for workspace_id in workspace_ids}
    monkeypatch.setattr(usage_rollup, "_ROW_LOOKUP_BATCH_SIZE", 2)

    folded, lookups = _capture_row_lookups(
        db_session, lambda: usage_rollup.record(db_session, totals, when=when)
    )

    assert folded == 5
    assert all(
        "(workspace_usage_hours.workspace_id, workspace_usage_hours.hour_start) in"
        in statement.lower()
        for statement, _parameters in lookups
    )
    assert [len(parameters) for _statement, parameters in lookups] == [4, 4, 2]
    expected_pairs = {
        (uuid.UUID(workspace_id), when.replace(tzinfo=None))
        for workspace_id in workspace_ids
    }
    bound_pairs = _bound_workspace_hour_pairs(lookups)
    assert len(bound_pairs) == len(set(bound_pairs))
    assert set(bound_pairs) == expected_pairs

    db_session.flush()
    rows = db_session.query(WorkspaceUsageHour).all()
    assert len(rows) == 5
    for workspace_id, existing in zip(
        (workspace_ids[0], workspace_ids[4]), existing_rows, strict=True
    ):
        assert db_session.get(
            WorkspaceUsageHour, (uuid.UUID(workspace_id), when)
        ) is existing
        assert existing.writes == (11 if workspace_id == workspace_ids[0] else 21)


def test_record_skips_rollup_lookup_when_no_rows_are_candidates(
    client, make_user, make_workspace, db_session
):
    workspace_id = make_workspace(make_user())["id"]

    folded, lookups = _capture_row_lookups(
        db_session,
        lambda: usage_rollup.record(db_session, {workspace_id: _slot()}),
    )

    assert folded == 0
    assert lookups == []
