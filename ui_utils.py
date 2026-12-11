import tkinter as tk
from tkinter import ttk
from datetime import datetime
from tkcalendar import DateEntry

class ScrollableFrame(ttk.Frame):
    def __init__(self, parent, *args, **kwargs):
        """Create a vertically scrollable container frame with mousewheel support."""
        super().__init__(parent, *args, **kwargs)

        self.canvas = tk.Canvas(self, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)

        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self.canvas.bind("<Enter>", self._bind_mousewheel)
        self.canvas.bind("<Leave>", self._unbind_mousewheel)

    def _on_inner_configure(self, _event):
        """Update the canvas scroll region whenever the inner frame resizes."""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        """Keep the inner frame width matched to the visible canvas width."""
        self.canvas.itemconfigure(self._window_id, width=event.width)

    def destroy(self):
        """Unbind global mousewheel events before destroying the widget."""
        self.canvas.unbind_all("<MouseWheel>")
        super().destroy()

    def _bind_mousewheel(self, _event):
        """Enable mousewheel scrolling while the cursor is over the canvas."""
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_mousewheel(self, _event):
        """Disable mousewheel scrolling when the cursor leaves the canvas."""
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event):
        """Scroll the canvas vertically in response to a mousewheel event."""
        # Don't scroll when all the content already fits in the visible area
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return
        step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step * max(abs(event.delta) // 120, 1), "units")





class DateTimePicker(ttk.Frame):
    def __init__(self, parent, **kwargs):
        """Create a date and hour:minute selector widget."""
        super().__init__(parent, **kwargs)

        self.date_entry = DateEntry(
            self,
            width=11,
            date_pattern="yyyy-mm-dd",
            state="readonly",
        )
        self.date_entry.pack(side=tk.LEFT, padx=(0, 4))

        self.hour_var = tk.StringVar(value="00")
        self.hour_spin = ttk.Spinbox(
            self,
            from_=0,
            to=23,
            textvariable=self.hour_var,
            width=3,
            format="%02.0f",
            wrap=True,
            state="readonly",
        )
        self.hour_spin.pack(side=tk.LEFT)

        ttk.Label(self, text=":").pack(side=tk.LEFT, padx=1)

        self.min_var = tk.StringVar(value="00")
        self.min_spin = ttk.Spinbox(
            self,
            from_=0,
            to=59,
            textvariable=self.min_var,
            width=3,
            format="%02.0f",
            wrap=True,
            state="readonly",
        )
        self.min_spin.pack(side=tk.LEFT)

    def set_datetime(self, dt: datetime):
        """Set the displayed date, hour, and minute from a datetime object."""
        self.date_entry.set_date(dt.date())
        self.hour_var.set(f"{dt.hour:02d}")
        self.min_var.set(f"{dt.minute:02d}")

    def get_datetime(self, end_of_minute: bool = False) -> datetime:
        """Return the selected datetime, using second 59 if end_of_minute is True."""
        d = self.date_entry.get_date()
        hour = int(self.hour_var.get())
        minute = int(self.min_var.get())
        sec = 59 if end_of_minute else 0
        return datetime(d.year, d.month, d.day, hour, minute, sec)