"""Application icon loading for source and frozen environments."""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path


def app_icon_path() -> Path | None:
    """Return the bundled .ico path, or None when it is unavailable."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", "."))
        candidates = [
            base / "scheduling_system" / "assets" / "app.ico",
            base / "assets" / "app.ico",
        ]
    else:
        candidates = [Path(__file__).resolve().parent / "assets" / "app.ico"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def apply_app_icon(root: tk.Tk | tk.Toplevel) -> None:
    """Set the window icon; child windows inherit it from the root."""
    icon = app_icon_path()
    if icon is None:
        return
    try:
        root.iconbitmap(str(icon))
    except tk.TclError:
        pass
