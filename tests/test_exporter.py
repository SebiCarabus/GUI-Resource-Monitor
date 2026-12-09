from unittest.mock import MagicMock

import pytest
from matplotlib.figure import Figure

import exporter
from exporter import resolve_format, save_figure


@pytest.fixture
def fig():
    f = Figure()
    ax = f.add_subplot()
    ax.plot([0, 1, 2], [1, 3, 2], label="CPU %")
    ax.legend()
    return f


@pytest.mark.parametrize(
    "path, expected",
    [
        ("a.pdf", ("a.pdf", "pdf")),
        ("a.PDF", ("a.PDF", "pdf")),
        ("a.jpg", ("a.jpg", "jpeg")),
        ("a.jpeg", ("a.jpeg", "jpeg")),
        ("a", ("a.pdf", "pdf")),
        ("a.png", ("a.png.pdf", "pdf")),
    ],
)
def test_resolve_format(path, expected):
    assert resolve_format(path) == expected


def test_save_pdf(tmp_path, fig):
    out = save_figure(fig, str(tmp_path / "r.pdf"), "Title", "footer")
    with open(out, "rb") as fh:
        assert fh.read(4) == b"%PDF"


def test_save_jpeg(tmp_path, fig):
    out = save_figure(fig, str(tmp_path / "r.jpg"), "Title", "footer")
    with open(out, "rb") as fh:
        assert fh.read(3) == b"\xff\xd8\xff"


def test_figure_restored_after_export(tmp_path, fig):
    texts_before = len(fig.texts)
    save_figure(fig, str(tmp_path / "r.pdf"), "Title", "footer")
    assert len(fig.texts) == texts_before
    assert fig.get_suptitle() == ""


def test_figure_restored_even_on_failure(tmp_path, fig):
    with pytest.raises(Exception):
        save_figure(fig, str(tmp_path / "no_dir" / "r.pdf"), "T", "f")
    assert fig.get_suptitle() == ""


def test_export_dialog_cancel(monkeypatch, fig):
    monkeypatch.setattr(exporter.filedialog, "asksaveasfilename", lambda **kw: "")
    canvas = MagicMock()
    assert exporter.export_figure(fig, canvas, "T", "S") is None
    canvas.draw_idle.assert_not_called()


def test_export_dialog_success(monkeypatch, tmp_path, fig):
    target = str(tmp_path / "ok.pdf")
    info = MagicMock()
    monkeypatch.setattr(exporter.filedialog, "asksaveasfilename", lambda **kw: target)
    monkeypatch.setattr(exporter.messagebox, "showinfo", info)
    canvas = MagicMock()
    assert exporter.export_figure(fig, canvas, "T", "S") == target
    info.assert_called_once()
    canvas.draw_idle.assert_called_once()


def test_export_dialog_failure_shows_error(monkeypatch, tmp_path, fig):
    error = MagicMock()
    monkeypatch.setattr(exporter.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "x" / "y.pdf"))
    monkeypatch.setattr(exporter.messagebox, "showerror", error)
    assert exporter.export_figure(fig, MagicMock(), "T", "S") is None
    error.assert_called_once()
