from __future__ import annotations

import tkinter as tk


def maximize_toplevel(window: tk.Toplevel) -> None:
    """Maximize a window on Windows with a portable geometry fallback."""
    window.update_idletasks()
    try:
        window.state("zoomed")
        return
    except tk.TclError:
        pass

    width = max(1100, window.winfo_screenwidth() - 60)
    height = max(720, window.winfo_screenheight() - 90)
    window.geometry(f"{width}x{height}+20+20")

