import logging
from unittest.mock import MagicMock

import pytest

import main as main_mod
from storage import MetricsStorage


@pytest.fixture
def patched(monkeypatch, tmp_path):
    monkeypatch.setattr(main_mod, "DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setattr(main_mod, "setup_logging", lambda: None)
    fake_tk = MagicMock()
    monkeypatch.setattr(main_mod.tk, "Tk", fake_tk)
    monkeypatch.setattr(main_mod, "ResourceMonitorGUI", MagicMock())
    return fake_tk


def test_main_normal_run_starts_and_stops_everything(patched, monkeypatch):
    created = {}
    real_collector = main_mod.ResourceCollector

    def make_collector(**kw):
        created["c"] = real_collector(**kw)
        return created["c"]

    monkeypatch.setattr(main_mod, "ResourceCollector", make_collector)
    main_mod.main()

    patched.return_value.mainloop.assert_called_once()
    main_mod.ResourceMonitorGUI.assert_called_once()
    assert not created["c"].is_running  # collector stopped on exit
    # Tk callback errors are routed to our handler
    handler = patched.return_value.report_callback_exception
    assert callable(handler)


def test_report_callback_exception_shows_error(patched, monkeypatch):
    err = MagicMock()
    monkeypatch.setattr(main_mod.messagebox, "showerror", err)
    main_mod.main()
    handler = patched.return_value.report_callback_exception
    handler(ValueError, ValueError("bad"), None)
    err.assert_called_once()
    assert "ValueError" in err.call_args[0][1]


def test_main_storage_failure_shows_error(patched, monkeypatch, tmp_path):
    monkeypatch.setattr(main_mod, "DB_PATH", str(tmp_path / "missing" / "x.db"))
    err = MagicMock()
    monkeypatch.setattr(main_mod.messagebox, "showerror", err)
    gui = main_mod.ResourceMonitorGUI
    main_mod.main()
    err.assert_called_once()
    gui.assert_not_called()


def test_main_purges_old_records_and_survives_purge_error(patched, monkeypatch):
    calls = []

    def boom(self, days):
        calls.append(days)
        raise main_mod.StorageError("locked")

    monkeypatch.setattr(MetricsStorage, "purge_older_than", boom)
    main_mod.main()  # must not raise
    assert calls == [main_mod.RETENTION_DAYS]


def test_main_logs_purged_count(patched, monkeypatch, caplog):
    monkeypatch.setattr(MetricsStorage, "purge_older_than", lambda self, days: 3)
    with caplog.at_level(logging.INFO, logger="main"):
        main_mod.main()
    assert "Purged 3 records" in caplog.text


def test_setup_logging_writes_file(monkeypatch, tmp_path):
    log_file = tmp_path / "m.log"
    monkeypatch.setattr(main_mod, "LOG_PATH", str(log_file))
    root = logging.getLogger()
    old_handlers = root.handlers[:]
    root.handlers.clear()
    try:
        main_mod.setup_logging()
        logging.getLogger("x").info("hello")
        for h in root.handlers:
            h.flush()
        assert "hello" in log_file.read_text(encoding="utf-8")
    finally:
        for h in root.handlers:
            h.close()
        root.handlers[:] = old_handlers
