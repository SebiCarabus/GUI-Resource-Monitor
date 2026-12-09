Name: Cărăbuș Andrei-Sebastian

Grupa la care vin: 3A5

Grupa la care sunt înregistrat: 3A3

Proiectul ales: GUI Resource Monitor

---

## Running

```
pip install -r requirements.txt
python main.py
```

## Tests (Phase 6)

```
pip install -r requirements-dev.txt
python -m pytest                                  # all tests
python -m pytest --cov=. --cov-report=term-missing # with coverage
```

| Test file | What it covers |
|---|---|
| `tests/test_models.py` | snapshot dataclass (immutability, slots) |
| `tests/test_collector.py` | data collection with a fake `psutil`, network speed math, bounded history, batching, error recovery, real thread + DB integration |
| `tests/test_storage.py` | SQLite insert/query, range bounds, SQL downsampling, retention purge, concurrency, 86 400-row performance check |
| `tests/test_history_utils.py` | gap detection and interval statistics |
| `tests/test_exporter.py` | PDF/JPEG export, figure restored after export, dialog cancel/success/failure |
| `tests/test_gui.py` | Tk integration: live values, redraw skipping, pause, responsive layout, sampling interval, error reporting, history loading/filters |

## Phase 6 – optimizations & refinements

**Performance / memory**
- Live charts are redrawn only when a new snapshot exists, the Live tab is visible and the view is not paused.
- History queries run in a background thread (UI never freezes); stale results are discarded.
- `ResourceSnapshot` uses `slots=True`; in-memory history is a bounded `deque`.
- Unsaved snapshots are capped (`MAX_PENDING`) if the DB is unavailable.
- Records older than 30 days are purged at startup; row count is kept in memory (O(1)).
- Collector schedules ticks on a monotonic clock (no drift).

**UI / UX**
- Pause/Resume of live graphs, selectable sampling interval (0.5 / 1 / 2 / 5 s), x-axis labels follow it.
- Colour-coded CPU/RAM/Disk values (warning ≥ 75 %, critical ≥ 90 %).
- Status bar: state, interval, DB records, pending writes, last error.
- Shortcuts: `Ctrl+E` export current tab, `Ctrl+P` pause, `F5` reload history. 7-day preset added.

**Error handling**
- Collection/DB errors are logged (`monitor.log`) and shown in the status bar instead of killing the thread.
- DB failures in the History tab and unhandled Tk callback errors show a message box.
- Startup fails gracefully if the database cannot be opened; `stop()`/`close()` are idempotent.
