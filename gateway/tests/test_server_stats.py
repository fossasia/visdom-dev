# Copyright 2017-present, The Visdom Authors
from unittest.mock import mock_open, patch

from app.admin import server_stats


def test_memory_reads_total_and_used_bytes():
    meminfo = "MemTotal:       16384000 kB\nMemFree:         1024000 kB\nMemAvailable:    8192000 kB\n"
    with patch("builtins.open", mock_open(read_data=meminfo)) as mocked_open:
        assert server_stats._memory() == {
            "total": 16384000 * 1024,
            "used": (16384000 - 8192000) * 1024,
        }
    mocked_open.assert_called_once_with("/proc/meminfo")


def test_memory_missing_available_returns_none():
    with patch("builtins.open", mock_open(read_data="MemTotal:       16384000 kB\n")):
        assert server_stats._memory() is None


def test_memory_garbled_numbers_return_none():
    meminfo = "MemTotal:       not-a-number kB\nMemAvailable:    8192000 kB\n"
    with patch("builtins.open", mock_open(read_data=meminfo)):
        assert server_stats._memory() is None


def test_memory_unreadable_file_returns_none():
    with patch("builtins.open", side_effect=OSError("no procfs")):
        assert server_stats._memory() is None


def test_uptime_reads_first_value():
    with patch("builtins.open", mock_open(read_data="12345.67 89012.34\n")) as mocked_open:
        assert server_stats._uptime() == 12345.67
    mocked_open.assert_called_once_with("/proc/uptime")


def test_uptime_empty_or_garbled_returns_none():
    with patch("builtins.open", mock_open(read_data="")):
        assert server_stats._uptime() is None
    with patch("builtins.open", mock_open(read_data="not-a-number\n")):
        assert server_stats._uptime() is None
    with patch("builtins.open", side_effect=OSError("no procfs")):
        assert server_stats._uptime() is None


def test_load_reads_one_minute_average():
    with patch("app.admin.server_stats.os.getloadavg", return_value=(1.5, 1.0, 0.5), create=True):
        assert server_stats._load() == 1.5


def test_load_unavailable_returns_none():
    with patch("app.admin.server_stats.os.getloadavg", side_effect=OSError("no loadavg"), create=True):
        assert server_stats._load() is None
    with patch("app.admin.server_stats.os.getloadavg", side_effect=AttributeError("no loadavg"), create=True):
        assert server_stats._load() is None


def test_snapshot_degrades_to_none_readings():
    with (
        patch.object(server_stats, "_load", return_value=None),
        patch.object(server_stats, "_memory", return_value=None),
        patch.object(server_stats, "_disk", return_value=None),
        patch.object(server_stats, "_uptime", return_value=None),
    ):
        snapshot = server_stats.snapshot()
    assert snapshot["load"] is None
    assert snapshot["memory"] is None
    assert snapshot["disk"] is None
    assert snapshot["uptime_seconds"] is None
    assert snapshot["cpus"] >= 1
