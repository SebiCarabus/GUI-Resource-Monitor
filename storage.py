import sqlite3
import threading
from datetime import datetime, timedelta

from models import ResourceSnapshot


class StorageError(Exception):
    """Raised when the metrics database cannot be read / written."""


class MetricsStorage:
    def __init__(self, db_path: str = "metrics.db"):
        """
        db_path = the file where the database is stored (":memory:" for an in-memory DB)
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._closed = False
        try:
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10)
            self._configure_db()
            self._create_schema()
            self._row_count = self._conn.execute("SELECT COUNT(*) FROM metrics;").fetchone()[0]
        except sqlite3.Error as exc:
            raise StorageError(f"Cannot open database '{db_path}': {exc}") from exc

    def __enter__(self):
        """Enter the context manager and return this storage instance."""
        return self

    def __exit__(self, *exc):
        """Exit the context manager and close the database connection."""
        self.close()

    @property
    def closed(self) -> bool:
        """Return True if the database connection has been closed."""
        return self._closed

    def _configure_db(self):
        """
        Write-Ahead Logging lets us read (History tab) while the collector writes,
        without blocking each other.
        """
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")

    def _create_schema(self):
        """Create the metrics table and timestamp index if they do not exist."""
        with self._lock:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    cpu_percent REAL NOT NULL,
                    memory_percent REAL NOT NULL,
                    memory_used_gb REAL NOT NULL,
                    disk_percent REAL NOT NULL,
                    net_sent_kbps REAL NOT NULL,
                    net_recv_kbps REAL NOT NULL
                );
            """)
            self._conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_metrics_timestamp
                ON metrics(timestamp);
            """)
            self._conn.commit()

    def _ensure_open(self):
        """Raise StorageError if the database connection is already closed."""
        if self._closed:
            raise StorageError("Storage is closed")

    def insert_batch(self, snapshots: list[ResourceSnapshot]):
        """Insert a list of snapshots in one transaction (all or nothing)."""
        if not snapshots:
            return

        rows = [
            (
                s.timestamp.timestamp(),
                s.cpu_percent,
                s.memory_percent,
                s.memory_used_gb,
                s.disk_percent,
                s.net_sent_kbps,
                s.net_recv_kbps,
            )
            for s in snapshots
        ]

        with self._lock:
            self._ensure_open()
            try:
                self._conn.executemany(
                    """
                    INSERT INTO metrics (
                        timestamp, cpu_percent, memory_percent, memory_used_gb,
                        disk_percent, net_sent_kbps, net_recv_kbps
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    rows,
                )
                self._conn.commit()
                self._row_count += len(rows)
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise StorageError(f"Insert failed: {exc}") from exc

    def get_range(
        self, start: datetime, end: datetime, max_points: int | None = None
    ) -> list[ResourceSnapshot]:
        """
        Return the snapshots from the interval [start, end].
        If max_points is set and there are more rows, downsampling is done
        directly in SQL (averages over timestamp buckets) to avoid GUI lag.
        """
        start_ts = start.timestamp()
        end_ts = end.timestamp()
        if start_ts > end_ts:
            return []

        with self._lock:
            self._ensure_open()
            try:
                if max_points is not None and max_points > 0:
                    count, actual_start, actual_end = self._conn.execute(
                        """
                        SELECT COUNT(*), MIN(timestamp), MAX(timestamp)
                        FROM metrics
                        WHERE timestamp BETWEEN ? AND ?;
                        """,
                        (start_ts, end_ts),
                    ).fetchone()

                    if count > max_points:
                        # +1e-9 so the last row falls inside the last bucket, not a new one
                        span = (actual_end - actual_start) + 1e-9
                        bucket_size = max(span / max_points, 1e-6)
                        cursor = self._conn.execute(
                            """
                            SELECT
                                AVG(timestamp),
                                AVG(cpu_percent),
                                AVG(memory_percent),
                                AVG(memory_used_gb),
                                AVG(disk_percent),
                                AVG(net_sent_kbps),
                                AVG(net_recv_kbps)
                            FROM metrics
                            WHERE timestamp BETWEEN ? AND ?
                            GROUP BY CAST((timestamp - ?) / ? AS INTEGER)
                            ORDER BY AVG(timestamp) ASC;
                            """,
                            (start_ts, end_ts, actual_start, bucket_size),
                        )
                        return [self._row_to_snapshot(row) for row in cursor.fetchall()]

                cursor = self._conn.execute(
                    """
                    SELECT
                        timestamp, cpu_percent, memory_percent, memory_used_gb,
                        disk_percent, net_sent_kbps, net_recv_kbps
                    FROM metrics
                    WHERE timestamp BETWEEN ? AND ?
                    ORDER BY timestamp ASC;
                    """,
                    (start_ts, end_ts),
                )
                return [self._row_to_snapshot(row) for row in cursor.fetchall()]
            except sqlite3.Error as exc:
                raise StorageError(f"Query failed: {exc}") from exc

    def get_total_count(self) -> int:
        """
        Returns the number of rows in the metrics table.
        Kept as a counter in memory, so it is O(1) and can be called on every UI refresh.
        """
        return self._row_count

    def purge_older_than(self, days: float) -> int:
        """
        Delete records older than `days` days (data retention, keeps the DB small).
        Returns the number of deleted rows.
        """
        if days <= 0:
            raise ValueError("days must be > 0")
        cutoff = (datetime.now() - timedelta(days=days)).timestamp()
        with self._lock:
            self._ensure_open()
            try:
                cur = self._conn.execute("DELETE FROM metrics WHERE timestamp < ?;", (cutoff,))
                self._conn.commit()
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise StorageError(f"Purge failed: {exc}") from exc
            deleted = cur.rowcount
            self._row_count = max(self._row_count - deleted, 0)
            return deleted

    @staticmethod
    def _row_to_snapshot(row: tuple) -> ResourceSnapshot:
        """
        Convert a row returned from the DB into a snapshot.
        """
        return ResourceSnapshot(
            timestamp=datetime.fromtimestamp(row[0]),
            cpu_percent=round(row[1], 2),
            memory_percent=round(row[2], 2),
            memory_used_gb=round(row[3], 2),
            disk_percent=round(row[4], 2),
            net_sent_kbps=round(row[5], 2),
            net_recv_kbps=round(row[6], 2),
        )

    def close(self):
        """
        Close the connection with the DB. Safe to call multiple times.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()
