import logging
import math
import queue
import threading
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk, messagebox

import matplotlib.dates as mdates
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from exporter import export_figure
from models import ResourceSnapshot
from storage import MetricsStorage
from ui_utils import ScrollableFrame, DateTimePicker

logger = logging.getLogger(__name__)

MAX_PLOT_POINTS = 500

# key -> (title, y label, fixed y-limit or None, [(attribute, label, color), ...])
METRIC_SPECS = {
    "cpu": ("CPU Usage (%)", "%", 100, [("cpu_percent", "CPU %", "#1f77b4")]),
    "ram": ("Memory Usage (%)", "%", 100, [("memory_percent", "RAM %", "#2ca02c")]),
    "disk": ("Disk Usage (%)", "%", 100, [("disk_percent", "Disk %", "#ff7f0e")]),
    "net": (
        "Network Speed (KB/s)",
        "KB/s",
        None,
        [("net_recv_kbps", "Down", "#d62728"), ("net_sent_kbps", "Up", "#9467bd")],
    ),
}


# ---------------------------------------------------------------------- pure helpers
def compute_stats(data: list[ResourceSnapshot]) -> dict[str, tuple[float, float, float]]:
    """Return {attribute: (min, avg, max)} for every numeric metric of the snapshots."""
    if not data:
        return {}
    result = {}
    for attr in ("cpu_percent", "memory_percent", "disk_percent", "net_recv_kbps", "net_sent_kbps"):
        vals = [getattr(s, attr) for s in data]
        result[attr] = (min(vals), sum(vals) / len(vals), max(vals))
    return result


def format_stats(data: list[ResourceSnapshot]) -> str:
    """Format min, average, and max values of a snapshot list as a single display string."""
    stats = compute_stats(data)
    if not stats:
        return "No records found for the selected interval."

    def fmt(attr, unit="%"):
        """Format the (min, avg, max) tuple for a single metric attribute."""
        lo, avg, hi = stats[attr]
        return f"{lo:.1f} / {avg:.1f} / {hi:.1f}{unit}"

    return (
        f"Points: {len(data)}   |   "
        f"CPU: {fmt('cpu_percent')}   |   "
        f"RAM: {fmt('memory_percent')}   |   "
        f"Disk: {fmt('disk_percent')}   |   "
        f"Net ↓: {fmt('net_recv_kbps', ' KB/s')}   |   "
        f"Net ↑: {fmt('net_sent_kbps', ' KB/s')}"
    )


def break_gaps(
    timestamps: list[datetime],
    values: list[float],
    min_gap_seconds: float = 5.0,
) -> tuple[list[datetime], list[float]]:
    """Insert NaN where there are no recordings, so matplotlib doesn't connect across gaps."""
    if len(timestamps) < 2:
        return list(timestamps), list(values)

    deltas = [
        (timestamps[i] - timestamps[i - 1]).total_seconds()
        for i in range(1, len(timestamps))
    ]
    median_delta = sorted(deltas)[len(deltas) // 2]
    gap_threshold = max(min_gap_seconds, median_delta * 3)

    new_t = [timestamps[0]]
    new_v = [values[0]]

    for i in range(1, len(timestamps)):
        if deltas[i - 1] > gap_threshold:
            new_t.append(timestamps[i - 1] + (timestamps[i] - timestamps[i - 1]) / 2)
            new_v.append(math.nan)
        new_t.append(timestamps[i])
        new_v.append(values[i])

    return new_t, new_v


# ---------------------------------------------------------------------- widget
class HistoryTab(ttk.Frame):
    def __init__(self, parent, storage: MetricsStorage, status_callback=None):
        """Initialize the History tab controls, stats panel, charts, and default preset."""
        super().__init__(parent)
        self.storage = storage
        self._status = status_callback or (lambda msg: None)

        self._last_data: list[ResourceSnapshot] = []
        self._current_cols = 2
        self._resize_job = None

        # background loading (DB queries never run on the Tk thread)
        self._results: queue.Queue = queue.Queue()
        self._request_id = 0
        self._poll_job = None
        self.loading = False

        self._build_controls()
        self._build_stats_panel()
        self._build_charts()

        self._apply_preset(minutes=15)

    # ------------------------------------------------------------------ layout
    def _build_controls(self):
        """Build interval presets, metric filter checkboxes, date pickers, and action buttons."""
        ctrl_frame = ttk.LabelFrame(self, text="Time Interval & Filters", padding=8)
        ctrl_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        row1 = ttk.Frame(ctrl_frame)
        row1.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(row1, text="Presets:").pack(side=tk.LEFT, padx=(0, 5))
        for label, mins in [("5m", 5), ("15m", 15), ("1h", 60), ("24h", 1440), ("7d", 10080)]:
            ttk.Button(
                row1, text=label, width=5, command=lambda m=mins: self._apply_preset(m)
            ).pack(side=tk.LEFT, padx=2)

        ttk.Label(row1, text="   Show metrics:").pack(side=tk.LEFT, padx=(12, 6))
        self.show_vars = {key: tk.BooleanVar(value=True) for key in METRIC_SPECS}
        for key, text in [("cpu", "CPU"), ("ram", "RAM"), ("disk", "Disk"), ("net", "Network")]:
            ttk.Checkbutton(
                row1, text=text, variable=self.show_vars[key], command=self._redraw
            ).pack(side=tk.LEFT, padx=6)

        row2 = ttk.Frame(ctrl_frame)
        row2.pack(fill=tk.X)

        ttk.Label(row2, text="Start:").pack(side=tk.LEFT, padx=(0, 4))
        self.start_picker = DateTimePicker(row2)
        self.start_picker.pack(side=tk.LEFT)

        ttk.Label(row2, text="   End:").pack(side=tk.LEFT, padx=(10, 4))
        self.end_picker = DateTimePicker(row2)
        self.end_picker.pack(side=tk.LEFT)

        self.load_btn = ttk.Button(row2, text="Load (F5)", command=self.load_data)
        self.load_btn.pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(row2, text="Export (PDF / JPG)", command=self.export).pack(
            side=tk.LEFT, padx=(8, 0)
        )

        self.progress = ttk.Progressbar(row2, mode="indeterminate", length=90)

    # kept for backwards compatibility with code using the old attribute names
    @property
    def show_cpu(self):
        """Return the BooleanVar controlling visibility of the CPU chart."""
        return self.show_vars["cpu"]

    @property
    def show_ram(self):
        """Return the BooleanVar controlling visibility of the RAM chart."""
        return self.show_vars["ram"]

    @property
    def show_disk(self):
        """Return the BooleanVar controlling visibility of the disk chart."""
        return self.show_vars["disk"]

    @property
    def show_net(self):
        """Return the BooleanVar controlling visibility of the network chart."""
        return self.show_vars["net"]

    def _build_stats_panel(self):
        """Build the summary panel displaying min, average, and max interval statistics."""
        stats_frame = ttk.LabelFrame(self, text="Interval Statistics (Min / Avg / Max)", padding=8)
        stats_frame.pack(fill=tk.X, padx=10, pady=5)

        self.stats_var = tk.StringVar(value="No data loaded.")
        stats_lbl = ttk.Label(
            stats_frame, textvariable=self.stats_var, font=("Segoe UI", 9), justify=tk.LEFT
        )
        stats_lbl.pack(fill=tk.X, anchor="w")

        stats_frame.bind(
            "<Configure>",
            lambda e: stats_lbl.configure(wraplength=max(e.width - 24, 200)),
        )

    def _build_charts(self):
        """Create the matplotlib toolbar, scrollable frame, figure, and canvas."""
        toolbar_frame = ttk.Frame(self, padding=(10, 0))
        toolbar_frame.pack(fill=tk.X)

        self.scroll_area = ScrollableFrame(self)
        self.scroll_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self.fig = Figure(figsize=(10.1, 7.2), dpi=100, layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.scroll_area.inner)

        # zoom / pan / home toolbar (Phase 4 zooming & scrolling)
        toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side=tk.TOP, fill=tk.X)

        self.canvas.get_tk_widget().configure(height=720)
        self.canvas.get_tk_widget().pack(fill=tk.X, expand=True)

        self.scroll_area.canvas.bind("<Configure>", self._on_resize, add="+")

    def _on_resize(self, event):
        """Debounce canvas resize events before adjusting the subplot column count."""
        if event.width < 100:
            return
        if self._resize_job is not None:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(80, lambda w=event.width: self._apply_resize(w))

    def _apply_resize(self, width: int):
        """Switch between 1-column and 2-column chart layouts based on available width."""
        self._resize_job = None
        new_cols = 1 if width < 750 else 2
        if new_cols != self._current_cols:
            self._current_cols = new_cols
            if self._last_data:
                self._redraw()

    # ------------------------------------------------------------------ loading
    def _apply_preset(self, minutes: int):
        """Set the date/time pickers to the last `minutes` minutes and load that range."""
        end = datetime.now()
        start = end - timedelta(minutes=minutes)
        self.start_picker.set_datetime(start)
        self.end_picker.set_datetime(end)
        self.load_data()

    def load_data(self):
        """Validate the interval and query the DB in a worker thread."""
        try:
            start = self.start_picker.get_datetime(end_of_minute=False)
            end = self.end_picker.get_datetime(end_of_minute=True)
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Invalid Date", f"Could not read the selected date/time:\n{exc}")
            return

        if start >= end:
            messagebox.showerror("Invalid Interval", "Start time must be before End time.")
            return

        self._request_id += 1
        request_id = self._request_id
        self._set_loading(True)

        def worker():
            """Run the range query on a background thread and enqueue the result."""
            try:
                data = self.storage.get_range(start, end, max_points=MAX_PLOT_POINTS)
                self._results.put((request_id, data, None))
            except Exception as exc:  # reported on the Tk thread
                self._results.put((request_id, None, exc))

        threading.Thread(target=worker, name="HistoryLoader", daemon=True).start()
        if self._poll_job is None:
            self._poll_job = self.after(30, self._poll_results)

    def _poll_results(self):
        """Check the result queue on the Tk thread and handle the latest completed query."""
        self._poll_job = None
        try:
            while True:
                request_id, data, error = self._results.get_nowait()
                if request_id != self._request_id:
                    continue  # stale answer from an older request -> ignore
                self._set_loading(False)
                if error is not None:
                    logger.error("History query failed: %s", error)
                    self.stats_var.set("Could not load data (see error).")
                    messagebox.showerror("Database Error", f"Could not load history:\n{error}")
                else:
                    self._on_data_loaded(data)
        except queue.Empty:
            pass
        if self.loading:
            self._poll_job = self.after(30, self._poll_results)

    def _set_loading(self, loading: bool):
        """Toggle the loading indicator and Load button state."""
        self.loading = loading
        if loading:
            self.stats_var.set("Loading…")
            self.load_btn.state(["disabled"])
            self.progress.pack(side=tk.LEFT, padx=(10, 0))
            self.progress.start(12)
        else:
            self.load_btn.state(["!disabled"])
            self.progress.stop()
            self.progress.pack_forget()

    def _on_data_loaded(self, data: list[ResourceSnapshot]):
        """Store newly loaded snapshots, update stats and status text, and redraw charts."""
        self._last_data = data
        self.stats_var.set(format_stats(data))
        self._status(f"History: {len(data)} points loaded")
        self._redraw()

    # ------------------------------------------------------------------ drawing
    def _update_stats(self, data):
        """Update the interval statistics text from the provided snapshots."""
        self.stats_var.set(format_stats(data))

    def _redraw(self):
        """Clear and redraw the historical charts using the last loaded dataset."""
        self.fig.clear()
        if self._last_data:
            self._plot_data(self._last_data)
        else:
            self.canvas.draw_idle()

    def _plot_data(self, data):
        """Plot all enabled metrics from `data` into the figure with gap handling."""
        active = [key for key in METRIC_SPECS if self.show_vars[key].get()]
        if not active:
            self.canvas.draw_idle()
            return

        timestamps = [s.timestamp for s in data]
        n = len(active)
        cols = 1 if n == 1 else self._current_cols
        rows = math.ceil(n / cols)

        height_px = rows * 360
        self.fig.set_figheight(height_px / self.fig.dpi)
        self.canvas.get_tk_widget().configure(height=height_px)

        for idx, key in enumerate(active, start=1):
            title, ylabel, ylim, series = METRIC_SPECS[key]
            ax = self.fig.add_subplot(rows, cols, idx)
            locator = mdates.AutoDateLocator()
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
            ax.grid(True, linestyle="--", alpha=0.5)
            ax.set_xlabel("Timestamp", fontsize=8)
            ax.set_title(title, fontsize=10)
            ax.set_ylabel(ylabel, fontsize=8)

            for attr, label, color in series:
                t, vals = break_gaps(timestamps, [getattr(s, attr) for s in data])
                ax.plot(t, vals, color=color, linewidth=1.7, label=label)
                if len(series) == 1:
                    ax.fill_between(t, vals, 0, color=color, alpha=0.2)

            if ylim is not None:
                ax.set_ylim(0, ylim)
            else:
                ax.set_ylim(bottom=0)
            ax.legend(loc="upper left", fontsize=8)

        self.canvas.draw_idle()

    # ------------------------------------------------------------------ export
    def export(self):
        """Export the currently loaded historical charts and statistics as PDF or JPEG."""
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
            parent=self,
        )

    _export_history = export  # old name

    @staticmethod
    def _break_gaps(timestamps, values, min_gap_seconds: float = 5.0):
        """Delegate gap detection to the module-level `break_gaps` helper."""
        return break_gaps(timestamps, values, min_gap_seconds)

    def destroy(self):
        """Cancel pending Tk callbacks before destroying the tab."""
        for job in (self._poll_job, self._resize_job):
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        super().destroy()
