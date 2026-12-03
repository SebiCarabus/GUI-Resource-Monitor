import time
import threading 
from collections import deque
from datetime import datetime
import psutil
from models import RecourceSnapshot

class ResourceCollector:
    def __init__(self, interval: float= 1.0, max_history: int = 300):
        """
        interval = the interval at which we do a snapshot at the monitor resources
        max_history = the maximum number of snapshots we can keep in the history
        """
        self.interval=interval
        self._history: deque[RecourceSnapshot] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        psutil.cpu_percent(interval=None)
        self._last_net = psutil.net_io_counters()
        self._last_time = time.monotonic()

    def _collect_once(self) -> RecourceSnapshot:
        """
        Make a snapshot of the current state of the monitor.
        """
        now_mono = time.monotonic()
        delta = max(now_mono - self._last_time, 1e-6)

        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage("/")

        current_net = psutil.net_io_counters()
        sent_kbps = (current_net.bytes_sent - self._last_net.bytes_sent) / 1024 / delta
        recv_kbps = (current_net.bytes_recv - self._last_net.bytes_recv) / 1024 / delta

        self._last_net = current_net
        self._last_time = now_mono

        return RecourceSnapshot(
            timestamp=datetime.now(),
            cpu_percent=cpu,
            memory_percent=memory.percent,
            memory_used_gb=round(memory.used / (1024 ** 3), 2),
            disk_percent=disk.percent,
            net_sent_kbps=round(sent_kbps, 2),
            net_recv_kbps=round(recv_kbps, 2)
        )


    def _run(self):
        """
        At every interval make a snapshot of the current monitor state
        """
        psutil.cpu_percent(interval=None)
        self._last_net = psutil.net_io_counters()
        self._last_time = time.monotonic()

        while not self._stop_event.wait(self.interval):
            snapshot = self._collect_once()
            with self._lock:
                self._history.append(snapshot)

    def start(self):
        """
        Start the monitoring process if not stated already
        """
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        """
        Stop the monitory process if it was started already
        """
        self._stop_event.set()
        if self._thread:
            self._thread.join()

    def get_latest(self) -> RecourceSnapshot | None:
        """
        Get the latest state in the history
        """
        with self._lock:
            return self._history[-1] if self._history else None

    def get_history(self) -> list[RecourceSnapshot]:
        """
        Get all the states we have in the history
        """
        with self._lock:
            return list(self._history)
