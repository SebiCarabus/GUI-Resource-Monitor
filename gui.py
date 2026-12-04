import tkinter as tk
from tkinter import ttk
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from collector import ResourceCollector

class ResourceMonitorGUI:
    def __init__(self, root: tk.Tk, collector: ResourceCollector, refresh_rate_ms: int=1000):
        """
        Initialize of the graphical page witch shows our resources usage
        """
        self.root=root
        self.collector=collector
        self.refresh_rate_ms=refresh_rate_ms

        self.root.title("GUI Resource Monitor")
        self.root.geometry("1000x600")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.max_points = collector._history.maxlen or 60
        self._fills = {}

        self._build_stats_panel()
        self._build_charts()

        self._update_ui()

    def _build_stats_panel(self):
        """
        The frame box witch shows us our resource usage numerically
        """
        stats_frame = ttk.LabelFrame(self.root, text="Live System Metrics", padding=10)
        stats_frame.pack(fill=tk.X, padx=10, pady=(10,5))

        self.cpu_var = tk.StringVar(value="CPU: --.-%")
        self.ram_var = tk.StringVar(value="RAM: --.-% (-- GB)")
        self.disk_var = tk.StringVar(value="Disk: --.-%")
        self.net_var = tk.StringVar(value="Net: ↑ -- KB/s  ↓ -- KB/s")

        for i, var in enumerate([self.cpu_var, self.ram_var, self.disk_var, self.net_var]):
            lbl = ttk.Label(stats_frame, textvariable=var, font =("Segoe UI", 11, "bold"))
            lbl.grid(row=0, column=i, padx=15, sticky="w")
            stats_frame.columnconfigure(i, weight=1)

    def _build_charts(self):
        """
        Buliding the charts witch shows us viasualy the usage of our resources
        """
        chart_frame = ttk.Frame(self.root, padding=10)
        chart_frame.pack(fill=tk.BOTH, expand=True)

        self.fig = Figure(figsize=(9, 5), dpi=100)
        self.fig.subplots_adjust(hspace=0.4, wspace=0.25)

        self.ax_cpu = self.fig.add_subplot(2, 2, 1)
        self.ax_ram = self.fig.add_subplot(2, 2, 2)
        self.ax_disk = self.fig.add_subplot(2, 2, 3)
        self.ax_net = self.fig.add_subplot(2, 2, 4)

        for ax, title in [
            (self.ax_cpu, "CPU Usage (%)"),
            (self.ax_ram, "Memory Usage (%)"),
            (self.ax_disk, "Disk Usage (%)"),
        ]:
            ax.set_title(title, fontsize=10)
            ax.set_ylim(0, 100)
            ax.set_xlim(0, self.max_points - 1)
            ax.set_xticks([0, self.max_points // 2, self.max_points - 1])
            ax.set_xticklabels([f"{self.max_points}s", f"{self.max_points // 2}s", "Now"])
            ax.grid(True, linestyle="--", alpha=0.5)

        self.ax_net.set_title("Network Speed (KB/s)", fontsize=10)
        self.ax_net.set_xlim(0, self.max_points - 1)
        self.ax_net.set_xticks([0, self.max_points // 2, self.max_points - 1])
        self.ax_net.set_xticklabels([f"{self.max_points}s", f"{self.max_points // 2}s", "Now"])
        self.ax_net.grid(True, linestyle="--", alpha=0.5)

        (self.line_cpu,) = self.ax_cpu.plot([], [], color="#1f77b4", linewidth=2)
        (self.line_ram,) = self.ax_ram.plot([], [], color="#2ca02c", linewidth=2)
        (self.line_disk,) = self.ax_disk.plot([], [], color="#ff7f0e", linewidth=2)
        (self.line_net_recv,) = self.ax_net.plot([], [], color="#d62728", linewidth=1.8, label="Down")
        (self.line_net_sent,) = self.ax_net.plot([], [], color="#9467bd", linewidth=1.8, label="Up")
        self.ax_net.legend(loc="upper left", fontsize=8)

        self.canvas = FigureCanvasTkAgg(self.fig, master=chart_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def _update_fill(self, ax, key: str, x: list[int], y: list[float], color: str, alpha: float = 0.2):
        if key in self._fills:
            self._fills[key].remove()
        self._fills[key] = ax.fill_between(x, y, 0, color=color, alpha=alpha)

    def _update_ui(self):
        """
        Updating the page at every clock tick (determined by the refresh_rate_ms)
        """
        history = self.collector.get_history()

        if history:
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

        self.root.after(self.refresh_rate_ms, self._update_ui)

    def _on_close(self):
        """
        Stoping the display
        """
        self.collector.stop()
        self.root.destroy()
