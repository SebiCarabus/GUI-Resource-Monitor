import threading
import time
from datetime import datetime, timedelta

import pytest

from storage import MetricsStorage, StorageError
from tests.conftest import make_series, make_snapshot

BASE = datetime(2026, 1, 1, 12, 0, 0)


def test_insert_and_read_back(storage):
    data = make_series(BASE, 10)
    storage.insert_batch(data)
    out = storage.get_range(BASE, BASE + timedelta(seconds=9))
    assert out == data
    assert storage.get_total_count() == 10


def test_empty_batch_is_noop(storage):
    storage.insert_batch([])
    assert storage.get_total_count() == 0


def test_range_bounds_inclusive_and_sorted(storage):
    data = make_series(BASE, 10)
    storage.insert_batch(list(reversed(data)))
    out = storage.get_range(BASE + timedelta(seconds=2), BASE + timedelta(seconds=5))
    assert [s.timestamp for s in out] == [BASE + timedelta(seconds=i) for i in range(2, 6)]


def test_inverted_or_empty_range(storage):
    storage.insert_batch(make_series(BASE, 5))
    assert storage.get_range(BASE + timedelta(hours=1), BASE) == []
    assert storage.get_range(BASE + timedelta(days=1), BASE + timedelta(days=2)) == []
    assert storage.get_range(BASE + timedelta(days=1), BASE + timedelta(days=2), max_points=10) == []


def test_no_downsampling_below_limit(storage):
    storage.insert_batch(make_series(BASE, 50))
    assert len(storage.get_range(BASE, BASE + timedelta(minutes=1), max_points=100)) == 50


def test_downsampling_limits_points_and_keeps_average(storage):
    data = make_series(BASE, 1000, value_fn=lambda i: float(i % 2) * 100)  # 0,100,0,100...
    storage.insert_batch(data)
    out = storage.get_range(BASE, BASE + timedelta(hours=1), max_points=100)
    assert 0 < len(out) <= 100
    assert [s.timestamp for s in out] == sorted(s.timestamp for s in out)
    avg = sum(s.cpu_percent for s in out) / len(out)
    assert avg == pytest.approx(50, abs=1)
    assert out[0].timestamp >= BASE
    assert out[-1].timestamp <= BASE + timedelta(seconds=999)


def test_purge_older_than(storage):
    now = datetime.now()
    old = make_series(now - timedelta(days=40), 5)
    new = make_series(now - timedelta(minutes=5), 5)
    storage.insert_batch(old + new)
    assert storage.purge_older_than(30) == 5
    assert storage.get_total_count() == 5
    with pytest.raises(ValueError):
        storage.purge_older_than(0)


def test_count_survives_reopen(tmp_path):
    path = str(tmp_path / "reopen.db")
    with MetricsStorage(path) as s:
        s.insert_batch(make_series(BASE, 7))
    with MetricsStorage(path) as s:
        assert s.get_total_count() == 7


def test_close_is_idempotent_and_blocks_use(storage):
    storage.close()
    storage.close()
    assert storage.closed
    with pytest.raises(StorageError):
        storage.insert_batch([make_snapshot()])
    with pytest.raises(StorageError):
        storage.get_range(BASE, BASE + timedelta(seconds=1))


def test_invalid_path_raises_storage_error(tmp_path):
    with pytest.raises(StorageError):
        MetricsStorage(str(tmp_path / "missing_dir" / "x.db"))


def test_concurrent_writers_and_reader(storage):
    errors = []

    def writer(offset):
        try:
            for i in range(20):
                storage.insert_batch(make_series(BASE + timedelta(hours=offset, seconds=i * 10), 10))
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            for _ in range(30):
                storage.get_range(BASE, BASE + timedelta(days=1), max_points=100)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)] + [threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert storage.get_total_count() == 4 * 20 * 10


def test_large_dataset_query_is_fast(storage):
    """A day of 1 s samples (86 400 rows) must downsample quickly -> no UI lag."""
    storage.insert_batch(make_series(BASE, 86_400))
    t0 = time.perf_counter()
    out = storage.get_range(BASE, BASE + timedelta(days=1), max_points=500)
    elapsed = time.perf_counter() - t0
    assert len(out) <= 500
    assert elapsed < 1.0, f"downsampled query took {elapsed:.2f}s"
