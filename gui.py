import logging
import math
import tkinter as tk
from tkinter import ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from collector import ResourceCollector
from exporter import export_figure
from history_tab import HistoryTab
from storage import MetricsStorage
from ui_utils import ScrollableFrame

logger = logging.getLogger(__name__)

# label shown in the combobox -> sampling interval in seconds
REFRESH_OPTIONS = {"0.5 s": 0.5, "1 s": 1.0, "2 s": 2.0, "5 s": 5.0}

WARN_LEVEL = 75.0
CRITICAL_LEVEL = 90.0


def level_color(percent: float) -> str:
    """Color used for a percentage value in the stats panel."""
    if percent >= CRITICAL_LEVEL:
        return "#c62828"
    if percent >= WARN_LEVEL:
        return "#ef6c00"
    return "#1b5e20"


def format_duration(seconds: float) -> str:
    """Format a duration in seconds as a compact label (e.g. '30s', '1m30s', '2h')."""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m" if s == 0 else f"{m}m{s}s"
    h, rem = divmod(seconds, 3600)
    return f"{h}h" if rem == 0 else f"{h}h{rem // 60}m"


class ResourceMonitorGUI:
    def __init__(
        self,
        root: tk.Tk,
        collector: ResourceCollector,
        storage: MetricsStorage,
        refresh_rate_ms: int = 1000,
    ):
        """Initialize the main window, tabs, charts, shortcuts, and periodic refresh loop."""
        self.root = root
        self.collector = collector
        self.storage = storage
        self.refresh_rate_ms = max(int(refresh_rate_ms), 100)

        self.root.title("GUI Resource Monitor")
        self.root.geometry("1050x700")
        self.root.minsize(690, 500)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.max_points = collector.max_history or 60
        self._fills = {}
        self._current_cols = 2
        self._resize_job = None
        self._update_job = None
        self._closed = False
        self.paused = False
        self._last_drawn_count = -1  # collector.snapshot_count at last redraw
        self.redraw_count = 0        # how many times the charts were actually redrawn

        self._build_status_bar()

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self.live_tab = ttk.Frame(self.notebook)
        self.history_tab = HistoryTab(self.notebook, self.storage, status_callback=self.set_status)

        self.notebook.add(self.live_tab, text="Live Monitor")
        self.notebook.add(self.history_tab, text="History")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._build_stats_panel()
        self._build_charts()
        self._bind_shortcuts()

        self.canvas.draw()
        self._update_ui()

    # ------------------------------------------------------------------ layout
    def _build_stats_panel(self):
        """Build the live metric summary labels and the pause, interval, and export controls."""
        stats_frame = ttk.LabelFrame(self.live_tab, text="Live System Metrics", padding=10)
        stats_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        self.cpu_var = tk.StringVar(value="CPU: --.-%")
        self.ram_var = tk.StringVar(value="RAM: --.-% (-- GB)")
        self.disk_var = tk.StringVar(value="Disk: --.-%")
        self.net_var = tk.StringVar(value="Net: ↑ -- KB/s  ↓ -- KB/s")

        self.stat_labels = []
        for i, var in enumerate([self.cpu_var, self.ram_var, self.disk_var, self.net_var]):
            lbl = ttk.Label(stats_frame, textvariable=var, font=("Segoe UI", 11, "bold"))
            lbl.grid(row=0, column=i, padx=15, sticky="w")
            stats_frame.columnconfigure(i, weight=1)
            self.stat_labels.append(lbl)

        controls = ttk.Frame(self.live_tab)
        controls.pack(fill=tk.X, padx=10, pady=(0, 2))

        self.pause_btn = ttk.Button(controls, text="⏸ Pause", width=11, command=self.toggle_pause)
        self.pause_btn.pack(side=tk.LEFT)

        ttk.Label(controls, text="Sample every:").pack(side=tk.LEFT, padx=(14, 4))
        self.rate_var = tk.StringVar(value=self._label_for_interval(self.collector.interval))
        rate_box = ttk.Combobox(
            controls,
            textvariable=self.rate_var,
            values=list(REFRESH_OPTIONS),
            state="readonly",
            width=6,
        )
        rate_box.pack(side=tk.LEFT)
        rate_box.bind("<<ComboboxSelected>>", lambda _e: self.set_sample_interval(REFRESH_OPTIONS[self.rate_var.get()]))

        ttk.Button(controls, text="Export (PDF / JPG)", command=self._export_live).pack(side=tk.RIGHT)

    def _build_status_bar(self):
        """Build the bottom status bar showing collector state and keyboard shortcut hints."""
        self.status_var = tk.StringVar(value="Starting…")
        bar = ttk.Frame(self.root, relief=tk.SUNKEN, padding=(8, 2))
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Label(bar, textvariable=self.status_var, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        ttk.Label(
            bar,
            text="Ctrl+E export · Ctrl+P pause · F5 reload history",
            font=("Segoe UI", 8),
            foreground="#666666",
        ).pack(side=tk.RIGHT)
        self._transient_status = None

    def _build_charts(self):
        """Create the scrollable matplotlib figure and canvas for the live resource charts."""
        self.scroll_area = ScrollableFrame(self.live_tab)
        self.scroll_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=(5, 10))

        self.fig = Figure(figsize=(10.1, 7.2), dpi=100, layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.scroll_area.inner)
        self.canvas.get_tk_widget().pack(fill=tk.X, expand=True)

        self._setup_subplots(self._current_cols)
        self.scroll_area.canvas.bind("<Configure>", self._on_resize, add="+")

    def _bind_shortcuts(self):
        """Bind keyboard shortcuts for exporting, pausing, and reloading history."""
        self.root.bind_all("<Control-e>", lambda _e: self.export_current_tab())
        self.root.bind_all("<Control-p>", lambda _e: self.toggle_pause())
        self.root.bind_all("<F5>", lambda _e: self.history_tab.load_data())

    def _x_ticks(self):
        """Return x-axis tick positions and formatted labels for the current history window."""
        window = self.max_points * self.collector.interval
        return (
            [0, self.max_points // 2, self.max_points - 1],
            [f"-{format_duration(window)}", f"-{format_duration(window / 2)}", "Now"],
        )

    def _setup_subplots(self, cols: int):
        """Create or rebuild the CPU, RAM, disk, and network subplots for the given column count."""
        self.fig.clear()
        self._fills.clear()

        rows = math.ceil(4 / cols)
        height_px = rows * 360
        self.fig.set_figheight(height_px / self.fig.dpi)
        self.canvas.get_tk_widget().configure(height=height_px)

        self.ax_cpu = self.fig.add_subplot(rows, cols, 1)
        self.ax_ram = self.fig.add_subplot(rows, cols, 2)
        self.ax_disk = self.fig.add_subplot(rows, cols, 3)
        self.ax_net = self.fig.add_subplot(rows, cols, 4)

        ticks, tick_labels = self._x_ticks()
        for ax, title, unit in [
            (self.ax_cpu, "CPU Usage (%)", "%"),
            (self.ax_ram, "Memory Usage (%)", "%"),
            (self.ax_disk, "Disk Usage (%)", "%"),
            (self.ax_net, "Network Speed (KB/s)", "KB/s"),
        ]:
            ax.set_title(title, fontsize=10)
            ax.set_ylabel(unit, fontsize=8)
            ax.set_xlabel("Time", fontsize=8)
            ax.set_xlim(0, self.max_points - 1)
            ax.set_xticks(ticks)
            ax.set_xticklabels(tick_labels)
            ax.grid(True, linestyle="--", alpha=0.5)
            if unit == "%":
                ax.set_ylim(0, 100)

        (self.line_cpu,) = self.ax_cpu.plot([], [], color="#1f77b4", linewidth=2, label="CPU %")
        (self.line_ram,) = self.ax_ram.plot([], [], color="#2ca02c", linewidth=2, label="RAM %")
        (self.line_disk,) = self.ax_disk.plot([], [], color="#ff7f0e", linewidth=2, label="Disk %")
        (self.line_net_recv,) = self.ax_net.plot([], [], color="#d62728", linewidth=1.8, label="Down")
        (self.line_net_sent,) = self.ax_net.plot([], [], color="#9467bd", linewidth=1.8, label="Up")

        for ax in (self.ax_cpu, self.ax_ram, self.ax_disk, self.ax_net):
            ax.legend(loc="upper left", fontsize=8)

        self._last_drawn_count = -1  # force the next refresh to redraw

    # ------------------------------------------------------------------ events
    def _on_resize(self, event):
        """Debounce window resize events before adjusting the subplot grid layout."""
        if event.width < 100:
            return
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(80, lambda w=event.width: self._apply_resize(w))

    def _apply_resize(self, width: int):
        """Switch between 1-column and 2-column chart layouts based on available width."""
        self._resize_job = None
        new_cols = 1 if width < 750 else 2
        if new_cols != self._current_cols:
            self._current_cols = new_cols
            self._setup_subplots(new_cols)
            self._refresh_charts()

    def _on_tab_changed(self, _event=None):
        """Force a live chart refresh when switching back to the Live Monitor tab."""
        if self.live_tab_visible:
            self._last_drawn_count = -1
            self._refresh_charts()

    @property
    def live_tab_visible(self) -> bool:
        """Return True if the Live Monitor tab is currently selected."""
        try:
            return self.notebook.select() == str(self.live_tab)
        except tk.TclError:
            return False

    # ------------------------------------------------------------------ actions
    def toggle_pause(self):
        """Freeze / unfreeze the live graphs (data is still collected & saved)."""
        self.paused = not self.paused
        self.pause_btn.configure(text="▶ Resume" if self.paused else "⏸ Pause")
        if not self.paused:
            self._last_drawn_count = -1
            self._refresh_charts()
        self._transient_status = None  # a user action always shows the real state immediately
        self._update_status()

    def set_sample_interval(self, seconds: float):
        """Update the sampling interval, UI refresh rate, and x-axis time labels."""
        self.collector.interval = seconds
        self.refresh_rate_ms = max(int(seconds * 1000), 100)
        self.rate_var.set(self._label_for_interval(seconds))
        self._setup_subplots(self._current_cols)  # x-axis labels depend on the interval
        self._refresh_charts()
        self.set_status(f"Sampling interval set to {seconds:g} s")

    @staticmethod
    def _label_for_interval(seconds: float) -> str:
        """Return the display label matching the given sampling interval in seconds."""
        for label, value in REFRESH_OPTIONS.items():
            if math.isclose(value, seconds):
                return label
        return f"{seconds:g} s"

    def export_current_tab(self):
        """Export the report for whichever tab (Live or History) is currently active."""
        if self.live_tab_visible:
            self._export_live()
        else:
            self.history_tab.export()

    def set_status(self, message: str, duration_ms: int = 4000):
        """Show a temporary message in the status bar."""
        self._transient_status = message
        self.status_var.set(message)

        def clear(msg=message):
            """Clear the temporary status message if it has not been replaced."""
            if self._transient_status == msg:
                self._transient_status = None
                self._update_status()

        self.root.after(duration_ms, clear)

    def _update_status(self):
        """Refresh the status bar text with live state, interval, DB count, and errors."""
        if self._transient_status:
            return
        if self.collector.is_running:
            state = "● Paused (still recording)" if self.paused else "● Live"
        else:
            state = "○ Collector stopped" + (" · Paused" if self.paused else "")
        parts = [
            state,
            f"Sample every {self.collector.interval:g} s",
            f"DB records: {self.storage.get_total_count():,}",
        ]
        pending = self.collector.pending_writes
        if pending:
            parts.append(f"Pending writes: {pending}")
        if self.collector.last_error:
            parts.append(f"⚠ {self.collector.last_error} (x{self.collector.error_count})")
        self.status_var.set("   |   ".join(parts))

    # ------------------------------------------------------------------ drawing
    def _update_fill(self, ax, key: str, x: list[int], y: list[float], color: str, alpha: float = 0.2):
        """Replace the shaded area under a plotted line on the given axis."""
        if key in self._fills:
            self._fills[key].remove()
        self._fills[key] = ax.fill_between(x, y, 0, color=color, alpha=alpha)

    def _update_labels(self, latest):
        """Update the live stats panel text and threshold colors from the latest snapshot."""
        self.cpu_var.set(f"CPU: {latest.cpu_percent:5.1f}%")
        self.ram_var.set(f"RAM: {latest.memory_percent:5.1f}% ({latest.memory_used_gb} GB)")
        self.disk_var.set(f"Disk: {latest.disk_percent:5.1f}%")
        self.net_var.set(f"Net: ↑ {latest.net_sent_kbps:.1f} KB/s  ↓ {latest.net_recv_kbps:.1f} KB/s")
        for lbl, value in zip(self.stat_labels, (latest.cpu_percent, latest.memory_percent, latest.disk_percent)):
            lbl.configure(foreground=level_color(value))

    def _refresh_charts(self):
        """
        Redraw the live charts. Skipped (cheap) when:
          - the graphs are paused
          - the Live tab is not visible
          - no new snapshot arrived since the last redraw
        """
        if self.paused or not self.live_tab_visible:
            return

        count = self.collector.snapshot_count
        if count == self._last_drawn_count:
            return

        history = self.collector.get_history()
        if not history:
            return
        self._last_drawn_count = count

        self._update_labels(history[-1])

        n = len(history)
        x = list(range(self.max_points - n, self.max_points))

        cpu_vals = [s.cpu_percent for s in history]
        ram_vals = [s.memory_percent for s in history]
        disk_vals = [s.disk_percent for s in history]
        net_recv = [s.net_recv_kbps for s in history]
        net_sent = [s.net_sent_kbps for s in history]

        self.line_cpu.set_data(x, cpu_vals)
        self.line_ram.set_data(x, ram_vals)
        self.line_disk.set_data(x, disk_vals)
        self.line_net_recv.set_data(x, net_recv)
        self.line_net_sent.set_data(x, net_sent)

        self._update_fill(self.ax_cpu, "cpu", x, cpu_vals, "#1f77b4")
        self._update_fill(self.ax_ram, "ram", x, ram_vals, "#2ca02c")
        self._update_fill(self.ax_disk, "disk", x, disk_vals, "#ff7f0e")
        self._update_fill(self.ax_net, "net_recv", x, net_recv, "#d62728", alpha=0.15)
        self._update_fill(self.ax_net, "net_sent", x, net_sent, "#9467bd", alpha=0.15)

        max_net = max(max(net_recv), max(net_sent), 10.0)
        self.ax_net.set_ylim(0, max_net * 1.15)

        self.redraw_count += 1
        self.canvas.draw_idle()

    def _export_live(self):
        """Export the current live monitor charts and summary metrics as PDF or JPEG."""
        subtitle = (
            f"{self.cpu_var.get()}   |   {self.ram_var.get()}   |   "
            f"{self.disk_var.get()}   |   {self.net_var.get()}"
        )
        export_figure(
            self.fig,
            self.canvas,
            title="Live System Resource Report",
            subtitle=subtitle,
            default_prefix="live_monitor",
            parent=self.root,
        )

    def _update_ui(self):
        """Periodic UI loop. An exception here must never stop future updates."""
        self._update_job = None
        if self._closed:
            return
        try:
            self._refresh_charts()
            self._update_status()
        except Exception:
            logger.exception("UI refresh failed")
        self._update_job = self.root.after(self.refresh_rate_ms, self._update_ui)

    def _on_close(self):
        """Cancel scheduled callbacks, stop the collector, and destroy the window."""
        if self._closed:
            return
        self._closed = True
        for job in (self._update_job, self._resize_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
        try:
            self.collector.stop()
        finally:
            self.root.destroy()
