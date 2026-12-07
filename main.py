import tkinter as tk
from collector import ResourceCollector
from gui import ResourceMonitorGUI
from storage import MetricsStorage


def main():
    storage = MetricsStorage("metrics.db")
    collector = ResourceCollector(
        interval=1.0,
        max_history=60,
        storage=storage,
        batch_size=10,
    )
    collector.start()

    try:
        root = tk.Tk()
        ResourceMonitorGUI(root, collector, storage, refresh_rate_ms=1000)
        root.mainloop()
    finally:
        collector.stop()
        storage.close()


if __name__ == "__main__":
    main()