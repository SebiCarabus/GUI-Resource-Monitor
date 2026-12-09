import time

import pytest

from collector import ResourceCollector
from storage import StorageError
from tests.conftest import NetIO


class FailingStorage:
    def __init__(self):
        self.fail = True
        self.saved = []

    def insert_batch(self, batch):
        if self.fail:
            raise StorageError("disk full")
        self.saved.extend(batch)


class RecordingStorage:
    def __init__(self):
        self.batches = []

    def insert_batch(self, batch):
        self.batches.append(list(batch))


# ---------------------------------------------------------------- unit
@pytest.mark.parametrize("kwargs", [{"interval": 0}, {"max_history": 0}, {"batch_size": 0}])
def test_invalid_arguments(fake_psutil, kwargs):
    with pytest.raises(ValueError):
        ResourceCollector(**kwargs)


def test_collect_once_reads_all_metrics(fake_psutil):
    c = ResourceCollector()
    snap = c._collect_once()
    assert snap.cpu_percent == 25.0
    assert snap.memory_percent == 50.0
    assert snap.memory_used_gb == 8.0
    assert snap.disk_percent == 70.0


def test_network_speed_computed_from_delta(fake_psutil, monkeypatch):
    import collector as collector_mod

    clock = iter([100.0, 102.0])  # __init__ reads once, _collect_once reads once -> 2 s
    monkeypatch.setattr(collector_mod.time, "monotonic", lambda: next(clock))
    c = ResourceCollector()
    fake_psutil.net = NetIO(bytes_sent=2048 * 2, bytes_recv=10240 * 2)
    snap = c._collect_once()
    assert snap.net_sent_kbps == pytest.approx(2.0)
    assert snap.net_recv_kbps == pytest.approx(10.0)


def test_network_counter_reset_never_negative(fake_psutil):
    fake_psutil.net = NetIO(10_000_000, 10_000_000)
    c = ResourceCollector()
    fake_psutil.net = NetIO(0, 0)  # counters reset
    snap = c._collect_once()
    assert snap.net_sent_kbps == 0
    assert snap.net_recv_kbps == 0


def test_history_is_bounded(fake_psutil):
    c = ResourceCollector(max_history=5)
    for _ in range(20):
        c._tick()
    assert len(c.get_history()) == 5
    assert c.max_history == 5
    assert c.snapshot_count == 20


def test_latest_and_empty_history(fake_psutil):
    c = ResourceCollector()
    assert c.get_latest() is None
    assert c.get_history() == []
    c._tick()
    assert c.get_latest() == c.get_history()[-1]


def test_batches_written_when_buffer_full(fake_psutil):
    st = RecordingStorage()
    c = ResourceCollector(storage=st, batch_size=3)
    for _ in range(7):
        c._tick()
    assert [len(b) for b in st.batches] == [3, 3]
    assert c.pending_writes == 1
    c.stop()  # stop flushes the rest
    assert [len(b) for b in st.batches] == [3, 3, 1]
    assert c.pending_writes == 0


def test_collection_error_does_not_crash(fake_psutil):
    c = ResourceCollector()
    fake_psutil.fail = True
    c._tick()
    assert c.error_count == 1
    assert "sensor failure" in c.last_error
    assert c.get_history() == []
    fake_psutil.fail = False
    c._tick()
    assert len(c.get_history()) == 1


def test_db_failure_keeps_data_and_retries(fake_psutil):
    st = FailingStorage()
    c = ResourceCollector(storage=st, batch_size=2)
    for _ in range(4):
        c._tick()
    assert c.pending_writes == 4
    assert "disk full" in c.last_error
    st.fail = False
    c._flush_buffer()
    assert len(st.saved) == 4
    assert c.pending_writes == 0


def test_pending_buffer_is_capped(fake_psutil, monkeypatch):
    monkeypatch.setattr(ResourceCollector, "MAX_PENDING", 10)
    c = ResourceCollector(storage=FailingStorage(), batch_size=1)
    for _ in range(50):
        c._tick()
    assert c.pending_writes <= 11


def test_interval_setter_validates(fake_psutil):
    c = ResourceCollector()
    c.interval = 0.5
    assert c.interval == 0.5
    with pytest.raises(ValueError):
        c.interval = -1


# ---------------------------------------------------------------- integration (thread + real DB)
def test_thread_collects_and_persists(fake_psutil, storage):
    c = ResourceCollector(interval=0.02, max_history=100, storage=storage, batch_size=5)
    c.start()
    c.start()  # second start is a no-op
    assert c.is_running
    deadline = time.monotonic() + 3
    while c.snapshot_count < 12 and time.monotonic() < deadline:
        time.sleep(0.01)
    c.stop()
    c.stop()  # idempotent
    assert not c.is_running
    assert c.snapshot_count >= 12
    assert storage.get_total_count() == c.snapshot_count


def test_real_psutil_snapshot_is_sane():
    c = ResourceCollector()
    snap = c._collect_once()
    assert 0 <= snap.cpu_percent <= 100
    assert 0 <= snap.memory_percent <= 100
    assert 0 <= snap.disk_percent <= 100
    assert snap.net_sent_kbps >= 0 and snap.net_recv_kbps >= 0
