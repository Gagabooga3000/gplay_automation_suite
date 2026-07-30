"""Capture Consoles tab at target resolutions for layout QA."""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "design" / "verify"
OUT.mkdir(parents=True, exist_ok=True)

SIZES = (
    ("1536x960", 1536, 960),
    ("1366x768", 1366, 768),
)


def main() -> None:
    from PIL import ImageGrab

    import app as app_mod

    win = app_mod.AppChecker()
    win.update()
    try:
        win.state("zoomed")
        win.state("normal")
    except Exception:
        pass
    win.lift()
    win.focus_force()
    win.attributes("-topmost", True)
    win.update()
    time.sleep(0.4)

    def grab(path: Path) -> None:
        win.lift()
        win.update_idletasks()
        win.update()
        time.sleep(0.25)
        x = win.winfo_rootx()
        y = win.winfo_rooty()
        ww = max(win.winfo_width(), 200)
        hh = max(win.winfo_height(), 200)
        print(f"grab {path.name} @ {x},{y} {ww}x{hh} title={win.title()!r}")
        img = ImageGrab.grab(bbox=(x, y, x + ww, y + hh))
        img.save(path)
        print(f"saved {path} ({img.size[0]}x{img.size[1]})")

    for label, w, h in SIZES:
        win.geometry(f"{w}x{h}+40+40")
        win.update_idletasks()
        win.update()
        try:
            win._handle_nav("consoles")
        except Exception as exc:
            print(f"nav consoles failed: {exc}")
        win.update_idletasks()
        win.update()
        time.sleep(0.5)
        try:
            split = getattr(win, "_consoles_split", None)
            if split is not None:
                total = max(split.winfo_height(), 300)
                split.sashpos(0, int(total * 0.56))
                win.update()
        except Exception:
            pass
        grab(OUT / f"consoles_{label}.png")

    win.geometry("1536x960+40+40")
    win.update()
    for key in ("dashboard", "import", "settings"):
        try:
            win._handle_nav(key)
        except Exception as exc:
            print(f"nav {key} failed: {exc}")
        time.sleep(0.35)
        grab(OUT / f"{key}_rounded.png")

    try:
        win.attributes("-topmost", False)
    except Exception:
        pass
    win.destroy()


if __name__ == "__main__":
    main()
