import dataclasses
from datetime import datetime

import pytest

from models import RecourceSnapshot, ResourceSnapshot
from tests.conftest import make_snapshot


def test_snapshot_is_immutable():
    snap = make_snapshot()
    with pytest.raises(dataclasses.FrozenInstanceError):
        snap.cpu_percent = 99


def test_snapshot_uses_slots_no_dict():
    assert not hasattr(make_snapshot(), "__dict__")


def test_old_alias_still_works():
    assert RecourceSnapshot is ResourceSnapshot


def test_equality():
    ts = datetime(2026, 1, 1, 12, 0, 0)
    assert make_snapshot(ts, 5) == make_snapshot(ts, 5)
    assert make_snapshot(ts, 5) != make_snapshot(ts, 6)
