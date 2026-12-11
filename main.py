import logging
import tkinter as tk
from tkinter import messagebox

from collector import ResourceCollector
from gui import ResourceMonitorGUI
from storage import MetricsStorage, StorageError

DB_PATH = "metrics.db"
LOG_PATH = "monitor.log"
RETENTION_DAYS = 30  # older records are deleted at startup to keep the DB small


def setup_logging():
    """Configure application logging to write to both the log file and stderr."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
    )


def main():
    """Initialize logging, storage, collector, and launch the Tkinter main loop."""
    setup_logging()
    log = logging.getLogger("main")

    try:
        storage = MetricsStorage(DB_PATH)
    except StorageError as exc:
        log.exception("Cannot open storage")
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Startup Error", f"{exc}\n\nThe application will close.")
        root.destroy()
        return

    try:
        deleted = storage.purge_older_than(RETENTION_DAYS)
        if deleted:
            log.info("Purged %d records older than %d days", deleted, RETENTION_DAYS)
    except StorageError:
        log.exception("Retention purge failed (continuing)")

    collector = ResourceCollector(
        interval=1.0,
        max_history=60,
        storage=storage,
        batch_size=10,
    )
    collector.start()

    try:
        root = tk.Tk()

        def report_callback_exception(exc_type, exc, tb):
            """Log unhandled Tkinter callback exceptions and display an error dialog."""
            # Any unexpected error in a Tk callback is logged and shown instead of silently lost
            log.error("Unhandled UI error", exc_info=(exc_type, exc, tb))
            messagebox.showerror("Unexpected Error", f"{exc_type.__name__}: {exc}\n\nDetails in {LOG_PATH}")

        root.report_callback_exception = report_callback_exception
        ResourceMonitorGUI(root, collector, storage, refresh_rate_ms=1000)
        root.mainloop()
    finally:
        collector.stop()
        storage.close()


if __name__ == "__main__":
    main()
