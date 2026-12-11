import logging
import threading
import time
from collections import deque
from datetime import datetime

import psutil

from models import ResourceSnapshot
from storage import MetricsStorage

logger = logging.getLogger(__name__)


class ResourceCollector:
    # If the DB is unavailable we keep at most this many unsaved snapshots,
    # so a broken disk / locked DB can never make the memory grow forever.
    MAX_PENDING = 5000

    def __init__(
        self,
        interval: float = 1.0,
        max_history: int = 300,
        storage: MetricsStorage | None = None,
        batch_size: int = 10,
        disk_path: str = "/",
    ):
        """
        interval = the interval (seconds) at which we take a snapshot of the system resources
        max_history = the maximum number of snapshots kept in memory (for the live graphs)
        storage = where we store the recorded snapshots (None -> memory only)
        batch_size = how many snapshots we write to the DB at once
        disk_path = which partition is monitored for disk usage
        """
        if interval <= 0:
            raise ValueError("interval must be > 0")
        if max_history <= 0:
            raise ValueError("max_history must be > 0")
        if batch_size <= 0:
            raise ValueError("batch_size must be > 0")

        self._interval = float(interval)
        self._history: deque[ResourceSnapshot] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._storage = storage
        self._batch_size = batch_size
        self._buffer: list[ResourceSnapshot] = []
        self._buffer_lock = threading.Lock()
        self.disk_path = disk_path

        self.last_error: str | None = None
        self.error_count = 0
        self.snapshot_count = 0

        psutil.cpu_percent(interval=None)
        self._last_net = psutil.net_io_counters()
        self._last_time = time.monotonic()

    # ------------------------------------------------------------------ properties
    @property
    def interval(self) -> float:
        """Return the sampling interval in seconds."""
        return self._interval

    @interval.setter
    def interval(self, value: float):
        """Set the sampling interval in seconds (must be > 0)."""
        if value <= 0:
            raise ValueError("interval must be > 0")
        self._interval = float(value)

    @property
    def max_history(self) -> int:
        """Return the maximum number of snapshots kept in memory."""
        return self._history.maxlen or 0

    @property
    def is_running(self) -> bool:
        """Return True if the background collection thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def pending_writes(self) -> int:
        """Return the number of snapshots buffered and waiting to be written to the DB."""
        with self._buffer_lock:
            return len(self._buffer)

    # ------------------------------------------------------------------ collection
    def _collect_once(self) -> ResourceSnapshot:
        """
        Make a snapshot of the current state of the system.
        """
        now_mono = time.monotonic()
        delta = max(now_mono - self._last_time, 1e-6)

        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(self.disk_path)

        current_net = psutil.net_io_counters()
        # counters can reset (adapter restart / overflow) -> never report negative speeds
        sent_kbps = max(current_net.bytes_sent - self._last_net.bytes_sent, 0) / 1024 / delta
        recv_kbps = max(current_net.bytes_recv - self._last_net.bytes_recv, 0) / 1024 / delta

        self._last_net = current_net
        self._last_time = now_mono

        return ResourceSnapshot(
            timestamp=datetime.now(),
            cpu_percent=cpu,
            memory_percent=memory.percent,
            memory_used_gb=round(memory.used / (1024 ** 3), 2),
            disk_percent=disk.percent,
            net_sent_kbps=round(sent_kbps, 2),
            net_recv_kbps=round(recv_kbps, 2),
        )

    def start(self):
        """
        Start the monitoring thread if not started already.
        """
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="ResourceCollector", daemon=True)
        self._thread.start()

    def _flush_buffer(self):
        """
        Write the buffered snapshots to the DB and clear the buffer.
        On failure the snapshots are kept (bounded by MAX_PENDING) and retried later.
        """
        if not self._storage:
            return
        with self._buffer_lock:
            if not self._buffer:
                return
            batch = list(self._buffer)
        try:
            self._storage.insert_batch(batch)
        except Exception as exc:  # DB locked, disk full, closed connection ...
            self._record_error(f"DB write failed: {exc}")
            with self._buffer_lock:
                if len(self._buffer) > self.MAX_PENDING:
                    del self._buffer[: len(self._buffer) - self.MAX_PENDING]
            return
        with self._buffer_lock:
            del self._buffer[: len(batch)]

    def _record_error(self, message: str):
        """Increment the error counter, store the latest error message, and log a warning."""
        self.error_count += 1
        self.last_error = message
        logger.warning(message)

    def _tick(self):
        """One collection step: snapshot -> history -> (maybe) DB."""
        try:
            snapshot = self._collect_once()
        except Exception as exc:
            self._record_error(f"Collection failed: {exc}")
            return

        with self._lock:
            self._history.append(snapshot)
            self.snapshot_count += 1

        if self._storage:
            with self._buffer_lock:
                self._buffer.append(snapshot)
                full = len(self._buffer) >= self._batch_size
            if full:
                self._flush_buffer()

    def _run(self):
        """
        At every clock tick (determined by self.interval) take a snapshot and save it in history.
        Ticks are scheduled against a monotonic clock, so the time spent collecting does not
        make the sampling drift.
        """
        psutil.cpu_percent(interval=None)
        self._last_net = psutil.net_io_counters()
        self._last_time = time.monotonic()

        next_tick = time.monotonic() + self._interval
        while not self._stop_event.wait(max(next_tick - time.monotonic(), 0)):
            self._tick()
            next_tick += self._interval
            now = time.monotonic()
            if next_tick < now:  # we fell behind (e.g. PC was asleep) -> resync
                next_tick = now + self._interval

        self._flush_buffer()

    def stop(self, timeout: float = 5.0):
        """
        Stop collecting and write whatever is still buffered. Safe to call multiple times.
        """
        self._stop_event.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        self._flush_buffer()

    # ------------------------------------------------------------------ access
    def get_latest(self) -> ResourceSnapshot | None:
        """
        Get the latest snapshot in the history.
        """
        with self._lock:
            return self._history[-1] if self._history else None

    def get_history(self) -> list[ResourceSnapshot]:
        """
        Get all the snapshots currently kept in memory.
        """
        with self._lock:
            return list(self._history)
