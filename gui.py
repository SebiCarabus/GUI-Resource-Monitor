import math
import tkinter as tk
from tkinter import ttk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from collector import ResourceCollector
from storage import MetricsStorage
from history_tab import HistoryTab
from ui_utils import ScrollableFrame
from exporter import export_figure


class ResourceMonitorGUI:
    def __init__(
        self,
        root: tk.Tk,
        collector: ResourceCollector,
        storage: MetricsStorage,
        refresh_rate_ms: int = 1000,
    ):
        self.root = root
        self.root.minsize(650, 500)

        self.collector = collector
        self.storage = storage
        self.refresh_rate_ms = refresh_rate_ms

        self.root.title("GUI Resource Monitor")
        self.root.geometry("1050x650")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.max_points = collector._history.maxlen or 60
        self._fills = {}
        self._current_cols = 2
        self._resize_job = None

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self.live_tab = ttk.Frame(self.notebook)
        self.history_tab = HistoryTab(self.notebook, self.storage)

        self.notebook.add(self.live_tab, text="Live Monitor")
        self.notebook.add(self.history_tab, text="History")

        self._build_stats_panel()
        self._build_charts()

        self.canvas.draw()
        self._update_ui()

    def _build_stats_panel(self):
        stats_frame = ttk.LabelFrame(self.live_tab, text="Live System Metrics", padding=10)
        stats_frame.pack(fill=tk.X, padx=10, pady=(10, 5))

        self.cpu_var = tk.StringVar(value="CPU: --.-%")
        self.ram_var = tk.StringVar(value="RAM: --.-% (-- GB)")
        self.disk_var = tk.StringVar(value="Disk: --.-%")
        self.net_var = tk.StringVar(value="Net: ↑ -- KB/s  ↓ -- KB/s")

        for i, var in enumerate([self.cpu_var, self.ram_var, self.disk_var, self.net_var]):
            lbl = ttk.Label(stats_frame, textvariable=var, font=("Segoe UI", 11, "bold"))
            lbl.grid(row=0, column=i, padx=15, sticky="w")
            stats_frame.columnconfigure(i, weight=1)

        ttk.Button(
            stats_frame, text="Export (PDF / JPG)", command=self._export_live
        ).grid(row=0, column=4, padx=(10, 0), sticky="e")
        stats_frame.columnconfigure(4, weight=0)

    def _build_charts(self):
        self.scroll_area = ScrollableFrame(self.live_tab)
        self.scroll_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=(5, 10))

        self.fig = Figure(figsize=(10.1, 7.2), dpi=100, layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.scroll_area.inner)
        self.canvas.get_tk_widget().pack(fill=tk.X, expand=True)

        self._setup_subplots(self._current_cols)
        self.scroll_area.canvas.bind("<Configure>", self._on_resize, add="+")

    def _setup_subplots(self, cols: int):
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

        for ax, title in [
            (self.ax_cpu, "CPU Usage (%)"),
            (self.ax_ram, "Memory Usage (%)"),
            (self.ax_disk, "Disk Usage (%)"),
        ]:
            ax.set_title(title, fontsize=10)
            ax.set_ylabel("%", fontsize=8)
            ax.set_xlabel("Time", fontsize=8)
            ax.set_ylim(0, 100)
            ax.set_xlim(0, self.max_points - 1)
            ax.set_xticks([0, self.max_points // 2, self.max_points - 1])
            ax.set_xticklabels([f"{self.max_points}s", f"{self.max_points // 2}s", "Now"])
            ax.grid(True, linestyle="--", alpha=0.5)

        self.ax_net.set_title("Network Speed (KB/s)", fontsize=10)
        self.ax_net.set_ylabel("KB/s", fontsize=8)
        self.ax_net.set_xlabel("Time", fontsize=8)
        self.ax_net.set_xlim(0, self.max_points - 1)
        self.ax_net.set_xticks([0, self.max_points // 2, self.max_points - 1])
        self.ax_net.set_xticklabels([f"{self.max_points}s", f"{self.max_points // 2}s", "Now"])
        self.ax_net.grid(True, linestyle="--", alpha=0.5)

        (self.line_cpu,) = self.ax_cpu.plot([], [], color="#1f77b4", linewidth=2, label="CPU %")
        (self.line_ram,) = self.ax_ram.plot([], [], color="#2ca02c", linewidth=2, label="RAM %")
        (self.line_disk,) = self.ax_disk.plot([], [], color="#ff7f0e", linewidth=2, label="Disk %")
        (self.line_net_recv,) = self.ax_net.plot([], [], color="#d62728", linewidth=1.8, label="Down")
        (self.line_net_sent,) = self.ax_net.plot([], [], color="#9467bd", linewidth=1.8, label="Up")

        self.ax_cpu.legend(loc="upper left", fontsize=8)
        self.ax_ram.legend(loc="upper left", fontsize=8)
        self.ax_disk.legend(loc="upper left", fontsize=8)
        self.ax_net.legend(loc="upper left", fontsize=8)

    def _on_resize(self, event):
        if event.width < 100:
            return
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(80, lambda w=event.width: self._apply_resize(w))

    def _apply_resize(self, width: int):
        self._resize_job = None
        new_cols = 1 if width < 750 else 2
        if new_cols != self._current_cols:
            self._current_cols = new_cols
            self._setup_subplots(new_cols)
            self._refresh_charts()

    def _update_fill(self, ax, key: str, x: list[int], y: list[float], color: str, alpha: float = 0.2):
        if key in self._fills:
            self._fills[key].remove()
        self._fills[key] = ax.fill_between(x, y, 0, color=color, alpha=alpha)

    def _refresh_charts(self):
        history = self.collector.get_history()
        if not history:
            self.canvas.draw_idle()
            return

        latest = history[-1]
        self.cpu_var.set(f"CPU: {latest.cpu_percent:5.1f}%")
        self.ram_var.set(f"RAM: {latest.memory_percent:5.1f}% ({latest.memory_used_gb} GB)")
        self.disk_var.set(f"Disk: {latest.disk_percent:5.1f}%")
        self.net_var.set(f"Net: ↑ {latest.net_sent_kbps:.1f} KB/s  ↓ {latest.net_recv_kbps:.1f} KB/s")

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

        self.canvas.draw_idle()

    def _export_live(self):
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
        )

    def _update_ui(self):
        self._refresh_charts()
        self.root.after(self.refresh_rate_ms, self._update_ui)

    def _on_close(self):
        self.collector.stop()
        self.root.destroy()