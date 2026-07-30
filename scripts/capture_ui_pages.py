"""Capture each nav page at 1536x960 for visual comparison with design references."""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "design" / "verify"
OUT.mkdir(parents=True, exist_ok=True)

PAGES = (
    "dashboard",
    "consoles",
    "statistics",
    "automation",
    "report",
    "import",
    "logs",
    "settings",
)


def main() -> None:
    from PIL import ImageGrab

    import app as app_mod

    win = app_mod.AppChecker()
    win.update()
    win.geometry("1536x960")
    win.update_idletasks()
    win.update()
    time.sleep(0.4)

    for key in PAGES:
        try:
            win._handle_nav(key)
        except Exception as exc:
            print(f"nav {key} failed: {exc}")
        win.update_idletasks()
        win.update()
        time.sleep(0.5)
        win.update()
        x = win.winfo_rootx()
        y = win.winfo_rooty()
        w = win.winfo_width()
        h = win.winfo_height()
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        path = OUT / f"{key}.png"
        img.save(path)
        print(f"saved {path} ({img.size[0]}x{img.size[1]})")

    win.destroy()


if __name__ == "__main__":
    main()
