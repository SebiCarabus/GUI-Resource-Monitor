from datetime import datetime
from tkinter import filedialog, messagebox
from matplotlib.figure import Figure


def export_figure(
    fig: Figure,
    canvas,
    title: str,
    subtitle: str,
    default_prefix: str = "resource_report",
):
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = filedialog.asksaveasfilename(
        title="Export Graph / Report",
        defaultextension=".pdf",
        initialfile=f"{default_prefix}_{timestamp_str}",
        filetypes=[
            ("PDF Report", "*.pdf"),
            ("JPEG Image", "*.jpg;*.jpeg"),
        ],
    )

    if not file_path:
        return

    suptitle = fig.suptitle(
        f"{title}  —  Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        fontsize=12,
        fontweight="bold",
    )
    footer = fig.text(
        0.5,
        -0.015,
        subtitle,
        ha="center",
        va="top",
        fontsize=8,
        color="#333333",
    )

    try:
        ext = file_path.lower().rsplit(".", 1)[-1]
        save_kwargs = {"dpi": 200, "bbox_inches": "tight", "pad_inches": 0.3}
        if ext in ("jpg", "jpeg"):
            save_kwargs["format"] = "jpeg"
            save_kwargs["pil_kwargs"] = {"quality": 95}
        else:
            save_kwargs["format"] = "pdf"

        fig.savefig(file_path, **save_kwargs)
        messagebox.showinfo("Export Successful", f"Saved to:\n{file_path}")
    except Exception as e:
        messagebox.showerror("Export Failed", f"Could not save file:\n{e}")
    finally:
        suptitle.remove()
        footer.remove()
        canvas.draw_idle()