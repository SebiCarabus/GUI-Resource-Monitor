import sqlite3
import threading
from datetime import datetime
from models import RecourceSnapshot


class MetricsStorage:
    def __init__(self, db_path: str = "metrics.db"):
        """
        db_path = where is the file were we will put the database
        """
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._configure_db()
        self._create_schema()

    def _configure_db(self):
        """
        We configure the db connection to do Write-Ahead Logging because we can read/write without blocking the UI
        """
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")

    def _create_schema(self):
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

    def insert_batch(self, snapshots: list[RecourceSnapshot]):
        """Insert a list of snapshots in one tranzaction."""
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

    def get_range(
        self, start: datetime, end: datetime, max_points: int | None = None
    ) -> list[RecourceSnapshot]:
        """
        Return the snapshots from an interval interval [start, end].
        If max_points is set and there are more rows, do downsampling
        directly in SQL (means on the timestamp buckets) to not have GUI Lag.
        """
        start_ts = start.timestamp()
        end_ts = end.timestamp()

        with self._lock:
            if max_points is not None:
                count, actual_start, actual_end = self._conn.execute(
                    """
                    SELECT COUNT(*), MIN(timestamp), MAX(timestamp)
                    FROM metrics
                    WHERE timestamp BETWEEN ? AND ?;
                    """,
                    (start_ts, end_ts),
                ).fetchone()

                if count > max_points and max_points > 0:
                    bucket_size = max((actual_end - actual_start) / max_points, 1.0)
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

    def get_total_count(self) -> int:
        """
        Returns the number of rows in the metrics db
        """
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM metrics;").fetchone()[0]

    @staticmethod
    def _row_to_snapshot(row: tuple) -> RecourceSnapshot:
        """
        Gets the row returned from the DB and converts it to a sanpshot
        """
        return RecourceSnapshot(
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
        Closes the connection with the db
        """
        with self._lock:
            self._conn.close()