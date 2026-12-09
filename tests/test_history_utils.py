import math
from datetime import datetime, timedelta

import pytest

from history_tab import break_gaps, compute_stats, format_stats
from tests.conftest import make_series, make_snapshot

BASE = datetime(2026, 1, 1, 12, 0, 0)


def test_break_gaps_no_gap():
    ts = [BASE + timedelta(seconds=i) for i in range(5)]
    t, v = break_gaps(ts, [1, 2, 3, 4, 5])
    assert t == ts and v == [1, 2, 3, 4, 5]


def test_break_gaps_inserts_nan_in_gap():
    ts = [BASE + timedelta(seconds=i) for i in range(3)] + [BASE + timedelta(minutes=10)]
    t, v = break_gaps(ts, [1, 2, 3, 4])
    assert len(t) == 5
    assert math.isnan(v[3])
    assert ts[2] < t[3] < ts[3]


def test_break_gaps_short_input():
    assert break_gaps([], []) == ([], [])
    assert break_gaps([BASE], [1.0]) == ([BASE], [1.0])


def test_compute_stats():
    data = [make_snapshot(BASE, v) for v in (10, 20, 30)]
    stats = compute_stats(data)
    assert stats["cpu_percent"] == pytest.approx((10, 20, 30))
    assert stats["net_recv_kbps"] == pytest.approx((10, 20, 30))
    assert compute_stats([]) == {}


def test_format_stats():
    text = format_stats(make_series(BASE, 3, value_fn=lambda i: 10.0 * (i + 1)))
    assert "Points: 3" in text
    assert "CPU: 10.0 / 20.0 / 30.0%" in text
    assert "KB/s" in text
    assert "No records" in format_stats([])
