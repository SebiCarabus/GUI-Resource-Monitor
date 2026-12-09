"""Integration tests for the Tk GUI (live tab + history tab) with a real DB."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

import history_tab as history_mod
from collector import ResourceCollector
from gui import ResourceMonitorGUI, format_duration, level_color
from tests.conftest import make_series, pump


@pytest.fixture
def app(tk_root, fake_psutil, storage):
    collector = ResourceCollector(interval=1.0, max_history=30, storage=storage, batch_size=5)
    gui = ResourceMonitorGUI(tk_root, collector, storage, refresh_rate_ms=50)
    tk_root.deiconify()
    pump(tk_root, until=lambda: not gui.history_tab.loading)
    yield gui, collector
    gui._closed = True
    collector.stop()


def test_level_color_thresholds():
    assert level_color(10) != level_color(80) != level_color(95)


@pytest.mark.parametrize("sec, text", [(30, "30s"), (60, "1m"), (90, "1m30s"), (3600, "1h"), (5400, "1h30m")])
def test_format_duration(sec, text):
    assert format_duration(sec) == text


def test_live_tab_shows_latest_values(app, fake_psutil):
    gui, collector = app
    fake_psutil.cpu = 95.0
    for _ in range(5):
        collector._tick()
    gui._refresh_charts()
    assert "95.0%" in gui.cpu_var.get()
    assert "50.0%" in gui.ram_var.get()
    assert len(gui.line_cpu.get_xdata()) == 5
    assert list(gui.line_cpu.get_ydata()) == [95.0] * 5
    assert str(gui.stat_labels[0].cget("foreground")) == level_color(95.0)


def test_no_redraw_without_new_data(app):
    gui, collector = app
    collector._tick()
    gui._refresh_charts()
    n = gui.redraw_count
    gui._refresh_charts()
    gui._refresh_charts()
    assert gui.redraw_count == n  # nothing new -> skipped
    collector._tick()
    gui._refresh_charts()
    assert gui.redraw_count == n + 1


def test_pause_freezes_graph(app):
    gui, collector = app
    collector._tick()
    gui._refresh_charts()
    gui.toggle_pause()
    n = gui.redraw_count
    collector._tick()
    gui._refresh_charts()
    assert gui.redraw_count == n
    assert "Paused" in gui.status_var.get()
    gui.toggle_pause()
    assert gui.redraw_count == n + 1


def test_no_redraw_when_history_tab_visible(app, tk_root):
    gui, collector = app
    gui.notebook.select(gui.history_tab)
    pump(tk_root, timeout=0.2)
    n = gui.redraw_count
    collector._tick()
    gui._refresh_charts()
    assert gui.redraw_count == n


def test_responsive_layout_switches_columns(app):
    gui, _ = app
    gui._apply_resize(600)
    assert gui._current_cols == 1
    gui._apply_resize(1000)
    assert gui._current_cols == 2


def test_change_sample_interval(app):
    gui, collector = app
    gui.set_sample_interval(2.0)
    assert collector.interval == 2.0
    assert gui.refresh_rate_ms == 2000
    assert gui.rate_var.get() == "2 s"
    labels = [t.get_text() for t in gui.ax_cpu.get_xticklabels()]
    assert labels[0] == "-1m"  # 30 points * 2 s


def test_status_bar_reports_errors(app, fake_psutil):
    gui, collector = app
    fake_psutil.fail = True
    collector._tick()
    gui._transient_status = None
    gui._update_status()
    assert "sensor failure" in gui.status_var.get()


def test_ui_loop_survives_exceptions(app, tk_root, monkeypatch):
    gui, _ = app
    monkeypatch.setattr(gui, "_refresh_charts", MagicMock(side_effect=RuntimeError("boom")))
    gui._update_ui()
    assert gui._update_job is not None  # still rescheduled


def test_close_is_idempotent(tk_root, fake_psutil, storage):
    collector = ResourceCollector(storage=storage)
    collector.start()
    gui = ResourceMonitorGUI(tk_root, collector, storage)
    gui._on_close()
    gui._on_close()
    assert not collector.is_running


# ---------------------------------------------------------------- history tab
def test_history_loads_from_db(app, storage, tk_root):
    gui, _ = app
    now = datetime.now().replace(microsecond=0)
    storage.insert_batch(make_series(now - timedelta(minutes=3), 120, value_fn=lambda i: 40.0))
    tab = gui.history_tab
    tab._apply_preset(10)
    assert pump(tk_root, until=lambda: not tab.loading)
    assert len(tab._last_data) == 120
    assert "Points: 120" in tab.stats_var.get()
    assert len(tab.fig.axes) == 4


def test_history_filters(app, storage, tk_root):
    gui, _ = app
    storage.insert_batch(make_series(datetime.now() - timedelta(minutes=2), 30))
    tab = gui.history_tab
    tab._apply_preset(5)
    pump(tk_root, until=lambda: not tab.loading)
    tab.show_vars["ram"].set(False)
    tab.show_vars["net"].set(False)
    tab._redraw()
    assert [ax.get_title() for ax in tab.fig.axes] == ["CPU Usage (%)", "Disk Usage (%)"]


def test_history_invalid_interval(app, monkeypatch):
    gui, _ = app
    err = MagicMock()
    monkeypatch.setattr(history_mod.messagebox, "showerror", err)
    tab = gui.history_tab
    now = datetime.now()
    tab.start_picker.set_datetime(now)
    tab.end_picker.set_datetime(now - timedelta(hours=1))
    tab.load_data()
    err.assert_called_once()
    assert not tab.loading


def test_history_db_error_is_reported(app, tk_root, monkeypatch):
    gui, _ = app
    err = MagicMock()
    monkeypatch.setattr(history_mod.messagebox, "showerror", err)
    tab = gui.history_tab
    monkeypatch.setattr(tab.storage, "get_range", MagicMock(side_effect=RuntimeError("db gone")))
    tab.load_data()
    assert pump(tk_root, until=lambda: not tab.loading)
    err.assert_called_once()
    assert "db gone" in err.call_args[0][1]


def test_history_export_without_data_warns(app, monkeypatch):
    gui, _ = app
    warn = MagicMock()
    monkeypatch.setattr(history_mod.messagebox, "showwarning", warn)
    gui.history_tab._last_data = []
    gui.history_tab.export()
    warn.assert_called_once()
