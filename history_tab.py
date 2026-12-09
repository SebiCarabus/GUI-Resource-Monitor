import math
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime, timedelta
import matplotlib.dates as mdates
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from storage import MetricsStorage
from ui_utils import ScrollableFrame, DateTimePicker
from exporter import export_figure


class HistoryTab(ttk.Frame):
    def __init__(self, parent, storage: MetricsStorage):
        super().__init__(parent)
        self.storage = storage

        self._last_data = []
        self._current_cols = 2
        self._resize_job = None

        self._build_controls()
        self._build_stats_panel()
        self._build_charts()

        self._apply_preset(minutes=15)

    def _build_controls(self):
        ctrl_frame = ttk.LabelFrame(self, text="Time Interval & Filters", padding=8)
        ctrl_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        row1 = ttk.Frame(ctrl_frame)
        row1.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(row1, text="Presets:").pack(side=tk.LEFT, padx=(0, 5))
        for label, mins in [("5m", 5), ("15m", 15), ("1h", 60), ("24h", 1440)]:
            ttk.Button(
                row1,
                text=label,
                width=5,
                command=lambda m=mins: self._apply_preset(m),
            ).pack(side=tk.LEFT, padx=2)

        ttk.Label(row1, text="   Show metrics:").pack(side=tk.LEFT, padx=(12, 6))
        self.show_cpu = tk.BooleanVar(value=True)
        self.show_ram = tk.BooleanVar(value=True)
        self.show_disk = tk.BooleanVar(value=True)
        self.show_net = tk.BooleanVar(value=True)

        for text, var in [
            ("CPU", self.show_cpu),
            ("RAM", self.show_ram),
            ("Disk", self.show_disk),
            ("Network", self.show_net),
        ]:
            ttk.Checkbutton(
                row1, text=text, variable=var, command=self.load_data
            ).pack(side=tk.LEFT, padx=6)

        row2 = ttk.Frame(ctrl_frame)
        row2.pack(fill=tk.X)

        ttk.Label(row2, text="Start:").pack(side=tk.LEFT, padx=(0, 4))
        self.start_picker = DateTimePicker(row2)
        self.start_picker.pack(side=tk.LEFT)

        ttk.Label(row2, text="   End:").pack(side=tk.LEFT, padx=(10, 4))
        self.end_picker = DateTimePicker(row2)
        self.end_picker.pack(side=tk.LEFT)

        ttk.Button(row2, text="Load", command=self.load_data).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(row2, text="Export (PDF / JPG)", command=self._export_history).pack(
            side=tk.LEFT, padx=(8, 0)
        )

    def _build_stats_panel(self):
        stats_frame = ttk.LabelFrame(self, text="Interval Statistics (Min / Avg / Max)", padding=8)
        stats_frame.pack(fill=tk.X, padx=10, pady=5)

        self.stats_var = tk.StringVar(value="No data loaded.")
        stats_lbl = ttk.Label(
            stats_frame,
            textvariable=self.stats_var,
            font=("Segoe UI", 9),
            justify=tk.LEFT,
        )
        stats_lbl.pack(fill=tk.X, anchor="w")

        stats_frame.bind(
            "<Configure>",
            lambda e: stats_lbl.configure(wraplength=max(e.width - 24, 200)),
        )

    def _build_charts(self):
        toolbar_frame = ttk.Frame(self, padding=(10, 0))
        toolbar_frame.pack(fill=tk.X)

        self.scroll_area = ScrollableFrame(self)
        self.scroll_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self.fig = Figure(figsize=(10.1, 7.2), dpi=100, layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.scroll_area.inner)

        toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        toolbar.update()
        toolbar.pack(side=tk.TOP, fill=tk.X)

        self.canvas.get_tk_widget().configure(height=720)
        self.canvas.get_tk_widget().pack(fill=tk.X, expand=True)

        self.scroll_area.canvas.bind("<Configure>", self._on_resize, add="+")

    def _on_resize(self, event):
        if event.width < 100:
            return
        if self._resize_job is not None:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(80, lambda w=event.width: self._apply_resize(w))

    def _apply_resize(self, width: int):
        self._resize_job = None
        new_cols = 1 if width < 750 else 2
        if new_cols != self._current_cols:
            self._current_cols = new_cols
            if self._last_data:
                self.fig.clear()
                self._plot_data(self._last_data)

    def _apply_preset(self, minutes: int):
        end = datetime.now()
        start = end - timedelta(minutes=minutes)
        self.start_picker.set_datetime(start)
        self.end_picker.set_datetime(end)
        self.load_data()

    def load_data(self):
        start = self.start_picker.get_datetime(end_of_minute=False)
        end = self.end_picker.get_datetime(end_of_minute=True)

        if start >= end:
            messagebox.showerror("Invalid Interval", "Start time must be before End time.")
            return

        data = self.storage.get_range(start, end, max_points=500)
        self.fig.clear()

        if not data:
            self._last_data = []
            self.stats_var.set("No records found for the selected interval.")
            self.canvas.draw()
            return

        self._update_stats(data)
        self._last_data = data
        self._plot_data(data)

    def _update_stats(self, data):
        def fmt(vals, unit="%"):
            return f"{min(vals):.1f} / {sum(vals)/len(vals):.1f} / {max(vals):.1f}{unit}"

        cpu = [s.cpu_percent for s in data]
        ram = [s.memory_percent for s in data]
        disk = [s.disk_percent for s in data]
        recv = [s.net_recv_kbps for s in data]
        sent = [s.net_sent_kbps for s in data]

        self.stats_var.set(
            f"Points: {len(data)}   |   "
            f"CPU: {fmt(cpu)}   |   "
            f"RAM: {fmt(ram)}   |   "
            f"Disk: {fmt(disk)}   |   "
            f"Net ↓: {fmt(recv, ' KB/s')}   |   "
            f"Net ↑: {fmt(sent, ' KB/s')}"
        )

    def _plot_data(self, data):
        active = []
        if self.show_cpu.get():
            active.append("cpu")
        if self.show_ram.get():
            active.append("ram")
        if self.show_disk.get():
            active.append("disk")
        if self.show_net.get():
            active.append("net")

        if not active:
            self.canvas.draw()
            return

        timestamps = [s.timestamp for s in data]
        n = len(active)
        cols = 1 if n == 1 else self._current_cols
        rows = math.ceil(n / cols)

        height_px = rows * 360
        self.fig.set_figheight(height_px / self.fig.dpi)
        self.canvas.get_tk_widget().configure(height=height_px)

        locator = mdates.AutoDateLocator()
        formatter = mdates.ConciseDateFormatter(locator)

        for idx, metric in enumerate(active, start=1):
            ax = self.fig.add_subplot(rows, cols, idx)
            ax.grid(True, linestyle="--", alpha=0.5)
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(formatter)
            ax.set_xlabel("Timestamp", fontsize=8)

            if metric == "cpu":
                t, vals = self._break_gaps(timestamps, [s.cpu_percent for s in data])
                ax.plot(t, vals, color="#1f77b4", linewidth=1.8, label="CPU %")
                ax.fill_between(t, vals, 0, color="#1f77b4", alpha=0.2)
                ax.set_title("CPU Usage (%)", fontsize=10)
                ax.set_ylabel("%", fontsize=8)
                ax.set_ylim(0, 100)
                ax.legend(loc="upper left", fontsize=8)
            elif metric == "ram":
                t, vals = self._break_gaps(timestamps, [s.memory_percent for s in data])
                ax.plot(t, vals, color="#2ca02c", linewidth=1.8, label="RAM %")
                ax.fill_between(t, vals, 0, color="#2ca02c", alpha=0.2)
                ax.set_title("Memory Usage (%)", fontsize=10)
                ax.set_ylabel("%", fontsize=8)
                ax.set_ylim(0, 100)
                ax.legend(loc="upper left", fontsize=8)
            elif metric == "disk":
                t, vals = self._break_gaps(timestamps, [s.disk_percent for s in data])
                ax.plot(t, vals, color="#ff7f0e", linewidth=1.8, label="Disk %")
                ax.fill_between(t, vals, 0, color="#ff7f0e", alpha=0.2)
                ax.set_title("Disk Usage (%)", fontsize=10)
                ax.set_ylabel("%", fontsize=8)
                ax.set_ylim(0, 100)
                ax.legend(loc="upper left", fontsize=8)
            elif metric == "net":
                t_r, recv = self._break_gaps(timestamps, [s.net_recv_kbps for s in data])
                t_s, sent = self._break_gaps(timestamps, [s.net_sent_kbps for s in data])
                ax.plot(t_r, recv, color="#d62728", linewidth=1.6, label="Down")
                ax.plot(t_s, sent, color="#9467bd", linewidth=1.6, label="Up")
                ax.set_title("Network Speed (KB/s)", fontsize=10)
                ax.set_ylabel("KB/s", fontsize=8)
                ax.legend(loc="upper left", fontsize=8)

        self.canvas.draw()

    def _export_history(self):
        if not self._last_data:
            messagebox.showwarning("No Data", "Load historical data before exporting.")
            return

        start = self.start_picker.get_datetime(end_of_minute=False).strftime("%Y-%m-%d %H:%M")
        end = self.end_picker.get_datetime(end_of_minute=True).strftime("%Y-%m-%d %H:%M")

        export_figure(
            self.fig,
            self.canvas,
            title=f"Historical Resource Report ({start} to {end})",
            subtitle=self.stats_var.get(),
            default_prefix="history_report",
        )

    @staticmethod
    def _break_gaps(
        timestamps: list[datetime],
        values: list[float],
        min_gap_seconds: float = 5.0,
    ) -> tuple[list[datetime], list[float]]:
        """Insert NaN where there are no recordings."""
        if len(timestamps) < 2:
            return timestamps, values

        deltas = [
            (timestamps[i] - timestamps[i - 1]).total_seconds()
            for i in range(1, len(timestamps))
        ]
        median_delta = sorted(deltas)[len(deltas) // 2]
        gap_threshold = max(min_gap_seconds, median_delta * 3)

        new_t = [timestamps[0]]
        new_v = [values[0]]

        for i in range(1, len(timestamps)):
            delta = (timestamps[i] - timestamps[i - 1]).total_seconds()
            if delta > gap_threshold:
                mid_t = timestamps[i - 1] + (timestamps[i] - timestamps[i - 1]) / 2
                new_t.append(mid_t)
                new_v.append(math.nan)
            new_t.append(timestamps[i])
            new_v.append(values[i])

        return new_t, new_v