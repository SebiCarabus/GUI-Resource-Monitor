import os
import sys
from collections import namedtuple
from datetime import datetime, timedelta

import matplotlib
import pytest

matplotlib.use("TkAgg")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models import ResourceSnapshot  # noqa: E402
from storage import MetricsStorage  # noqa: E402


def make_snapshot(ts: datetime | None = None, value: float = 10.0, **overrides) -> ResourceSnapshot:
    fields = dict(
        timestamp=ts or datetime.now(),
        cpu_percent=value,
        memory_percent=value,
        memory_used_gb=1.0,
        disk_percent=value,
        net_sent_kbps=value,
        net_recv_kbps=value,
    )
    fields.update(overrides)
    return ResourceSnapshot(**fields)


def make_series(start: datetime, count: int, step_s: float = 1.0, value_fn=lambda i: float(i % 100)):
    return [make_snapshot(start + timedelta(seconds=i * step_s), value_fn(i)) for i in range(count)]


@pytest.fixture
def storage(tmp_path):
    s = MetricsStorage(str(tmp_path / "test.db"))
    yield s
    s.close()


# ---------------------------------------------------------------- fake psutil
NetIO = namedtuple("NetIO", "bytes_sent bytes_recv")
VMem = namedtuple("VMem", "percent used")
DiskU = namedtuple("DiskU", "percent")


class FakePsutil:
    """Deterministic replacement for psutil used by the collector tests."""

    def __init__(self):
        self.cpu = 25.0
        self.mem = VMem(50.0, 8 * 1024 ** 3)
        self.disk = DiskU(70.0)
        self.net = NetIO(0, 0)
        self.fail = False

    def cpu_percent(self, interval=None):
        if self.fail:
            raise RuntimeError("sensor failure")
        return self.cpu

    def virtual_memory(self):
        return self.mem

    def disk_usage(self, _path):
        return self.disk

    def net_io_counters(self):
        return self.net


@pytest.fixture
def fake_psutil(monkeypatch):
    import collector

    fake = FakePsutil()
    monkeypatch.setattr(collector, "psutil", fake)
    return fake


# ---------------------------------------------------------------- Tk
@pytest.fixture
def tk_root():
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:  # no display available (CI)
        pytest.skip(f"Tk not available: {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def pump(root, until=lambda: False, timeout=5.0):
    """Process Tk events until `until()` is true or the timeout expires."""
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if until():
            return True
        time.sleep(0.01)
    return until()
