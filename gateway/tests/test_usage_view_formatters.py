# Copyright 2017-present, The Visdom Authors
from app.admin.usage_view import _share, format_bytes, format_minutes, format_uptime


def test_format_bytes():
    assert format_bytes(None) == "0 B"
    assert format_bytes(-5) == "0 B"
    assert format_bytes(0) == "0 B"
    assert format_bytes(1023) == "1023 B"
    assert format_bytes(1024) == "1.0 KB"
    assert format_bytes(1536) == "1.5 KB"
    assert format_bytes(100 * 1024) == "100 KB"
    assert format_bytes(5 * 1024**4) == "5.0 TB"
    # Values beyond the largest unit stay in TB instead of overflowing.
    assert format_bytes(2048 * 1024**4) == "2048 TB"


def test_format_minutes():
    assert format_minutes(None) == "0m"
    assert format_minutes(-10) == "0m"
    assert format_minutes(0) == "0m"
    assert format_minutes(59) == "59m"
    assert format_minutes(60) == "1h"
    assert format_minutes(61) == "1h 1m"
    assert format_minutes(60000) == "1,000h"


def test_format_uptime():
    assert format_uptime(None) is None
    assert format_uptime(0) == "0h"
    assert format_uptime(3599) == "0h"
    assert format_uptime(3600) == "1h"
    assert format_uptime(86400) == "1d 0h"
    assert format_uptime(90000) == "1d 1h"


def test_share():
    assert _share(0, 100) == 0
    assert _share(50, 100) == 50
    assert _share(1, 3) == 33
    assert _share(2, 3) == 67
    assert _share(10, 0) is None
    assert _share(10, None) is None
