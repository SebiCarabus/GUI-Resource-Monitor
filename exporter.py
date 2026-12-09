import logging
import os
from datetime import datetime
from tkinter import filedialog, messagebox

from matplotlib.figure import Figure

logger = logging.getLogger(__name__)

SUPPORTED_FORMATS = {"pdf": "pdf", "jpg": "jpeg", "jpeg": "jpeg"}


def resolve_format(file_path: str) -> tuple[str, str]:
    """
    Return (final_path, matplotlib_format).
    Unknown / missing extensions fall back to PDF and get '.pdf' appended.
    """
    _, ext = os.path.splitext(file_path)
    ext = ext.lower().lstrip(".")
    if ext in SUPPORTED_FORMATS:
        return file_path, SUPPORTED_FORMATS[ext]
    return file_path + ".pdf", "pdf"


def save_figure(fig: Figure, file_path: str, title: str, subtitle: str) -> str:
    """
    Save `fig` to `file_path` (PDF or JPEG) with a title, export timestamp and footer.
    The figure is restored to its original state afterwards.
    Returns the path actually written. Raises on failure.
    """
    file_path, fmt = resolve_format(file_path)

    suptitle = fig.suptitle(
        f"{title}  —  Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        fontsize=12,
        fontweight="bold",
    )
    footer = fig.text(0.5, -0.015, subtitle, ha="center", va="top", fontsize=8, color="#333333")

    try:
        save_kwargs = {"dpi": 200, "bbox_inches": "tight", "pad_inches": 0.3, "format": fmt}
        if fmt == "jpeg":
            save_kwargs["pil_kwargs"] = {"quality": 95}
        fig.savefig(file_path, **save_kwargs)
    finally:
        suptitle.remove()
        footer.remove()
    return file_path


def export_figure(
    fig: Figure,
    canvas,
    title: str,
    subtitle: str,
    default_prefix: str = "resource_report",
    parent=None,
) -> str | None:
    """Ask the user where to save, then export. Returns the saved path or None."""
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = filedialog.asksaveasfilename(
        parent=parent,
        title="Export Graph / Report",
        defaultextension=".pdf",
        initialfile=f"{default_prefix}_{timestamp_str}",
        filetypes=[
            ("PDF Report", "*.pdf"),
            ("JPEG Image", "*.jpg;*.jpeg"),
        ],
    )

    if not file_path:
        return None

    try:
        saved = save_figure(fig, file_path, title, subtitle)
    except Exception as e:
        logger.exception("Export failed")
        messagebox.showerror("Export Failed", f"Could not save file:\n{e}", parent=parent)
        return None
    finally:
        canvas.draw_idle()

    messagebox.showinfo("Export Successful", f"Saved to:\n{saved}", parent=parent)
    return saved
