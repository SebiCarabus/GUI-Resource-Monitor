import tkinter as tk
from collector import ResourceCollector
from gui import ResourceMonitorGUI


def main():
    collector = ResourceCollector(interval=1.0, max_history=60)
    collector.start()

    root = tk.Tk()
    ResourceMonitorGUI(root, collector, refresh_rate_ms=1000)
    root.mainloop()


if __name__ == "__main__":
    main()