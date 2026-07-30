"""Stage-1 design-system controls: tabs, checkbox, popup, scrollbar helpers."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk
from typing import Any

from ..icons import IconStore
from ..theme import StyleManager
from .states import Tooltip


class DarkScrollbar(ttk.Scrollbar):
    """ttk Scrollbar with dark clam styles (no white Windows chrome)."""

    def __init__(self, parent: tk.Misc, *, orient: str = tk.VERTICAL, **kwargs) -> None:
        style = "Dark.Vertical.TScrollbar" if orient == tk.VERTICAL else "Dark.Horizontal.TScrollbar"
        kwargs.setdefault("style", style)
        super().__init__(parent, orient=orient, **kwargs)


def attach_dark_scrollbars(
    parent: tk.Misc,
    widget: tk.Misc,
    *,
    vertical: bool = True,
    horizontal: bool = False,
) -> tuple[DarkScrollbar | None, DarkScrollbar | None]:
    """Create and wire dark scrollbars; returns (ybar, xbar)."""
    ybar = xbar = None
    if vertical:
        ybar = DarkScrollbar(parent, orient=tk.VERTICAL, command=widget.yview)
        widget.configure(yscrollcommand=ybar.set)
    if horizontal:
        xbar = DarkScrollbar(parent, orient=tk.HORIZONTAL, command=widget.xview)
        widget.configure(xscrollcommand=xbar.set)
    return ybar, xbar


class ToggleCheckbox(tk.Frame):
    """Custom checkbox that binds to an existing BooleanVar."""

    SIZE = 17

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        variable: tk.BooleanVar,
        *,
        command: Callable[[], Any] | None = None,
        bg: str | None = None,
        disabled: bool = False,
    ) -> None:
        background = bg or StyleManager.BG_CARD
        super().__init__(parent, bg=background)
        self.variable = variable
        self._command = command
        self._disabled = disabled
        self._hover = False
        self._bg = background

        self._box = tk.Canvas(self, width=self.SIZE, height=self.SIZE, bg=background, highlightthickness=0, bd=0, cursor="hand2")
        self._box.pack(side=tk.LEFT)
        self._label = tk.Label(
            self,
            text=text,
            bg=background,
            fg=StyleManager.TEXT_PRIMARY if not disabled else StyleManager.TEXT_DISABLED,
            font=StyleManager.FONT_BODY,
            cursor="hand2",
            anchor="w",
        )
        self._label.pack(side=tk.LEFT, padx=(8, 0))

        for widget in (self, self._box, self._label):
            widget.bind("<Button-1>", self._toggle)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<FocusIn>", lambda _e: self._draw(focused=True))
            widget.bind("<FocusOut>", lambda _e: self._draw())
        try:
            self.variable.trace_add("write", lambda *_: self._draw())
        except Exception:
            self.variable.trace("w", lambda *_: self._draw())
        self._draw()

    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        if cnf is None:
            cnf = {}
        if "state" in kwargs:
            self._disabled = str(kwargs.pop("state")) == "disabled"
            self._label.configure(fg=StyleManager.TEXT_DISABLED if self._disabled else StyleManager.TEXT_PRIMARY)
        return super().configure(cnf, **kwargs)

    def _on_enter(self, _event=None) -> None:
        if self._disabled:
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._draw()

    def _toggle(self, _event=None) -> None:
        if self._disabled:
            return
        self.variable.set(not bool(self.variable.get()))
        if self._command:
            self._command()

    def _draw(self, *, focused: bool = False) -> None:
        self._box.delete("all")
        checked = bool(self.variable.get())
        if self._disabled:
            fill = StyleManager.BG_SURFACE
            border = StyleManager.BORDER_SOFT
        elif checked:
            fill = StyleManager.ACCENT_TEAL
            border = StyleManager.ACCENT_TEAL_HOVER if self._hover else StyleManager.ACCENT_TEAL
        else:
            fill = StyleManager.INPUT_BG
            border = StyleManager.BORDER_ACTIVE if self._hover or focused else StyleManager.BORDER_NORMAL
        r = 4
        self._round_rect(1, 1, self.SIZE - 1, self.SIZE - 1, r, fill=fill, outline=border)
        if checked and not self._disabled:
            # thicker white check for HiDPI readability
            self._box.create_line(3.5, 8.5, 7, 12, 13.5, 4.5, fill="#FFFFFF", width=2.6, capstyle=tk.ROUND, joinstyle=tk.ROUND)

    def _round_rect(self, x1: int, y1: int, x2: int, y2: int, r: int, *, fill: str, outline: str) -> None:
        self._box.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="")
        self._box.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="")
        self._box.create_oval(x1, y1, x1 + 2 * r, y1 + 2 * r, fill=fill, outline="")
        self._box.create_oval(x2 - 2 * r, y1, x2, y1 + 2 * r, fill=fill, outline="")
        self._box.create_oval(x1, y2 - 2 * r, x1 + 2 * r, y2, fill=fill, outline="")
        self._box.create_oval(x2 - 2 * r, y2 - 2 * r, x2, y2, fill=fill, outline="")
        self._box.create_rectangle(x1, y1, x2, y2, outline=outline)


class SegmentedTabs(tk.Frame):
    """Custom tab strip replacing ttk.Notebook chrome."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_change: Callable[[str], Any] | None = None,
        bg: str | None = None,
        stepper: bool = False,
    ) -> None:
        background = bg or StyleManager.BG_CARD
        super().__init__(parent, bg=background)
        self._on_change = on_change
        self._bg = background
        self._stepper = stepper
        self._tabs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._current = ""
        self._strip = tk.Frame(self, bg=background)
        self._strip.pack(fill=tk.X)
        self._body = tk.Frame(self, bg=StyleManager.BG_ROOT)
        self._body.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        self._body.rowconfigure(0, weight=1)
        self._body.columnconfigure(0, weight=1)
        self.bind("<Left>", lambda _e: self._move(-1))
        self.bind("<Right>", lambda _e: self._move(1))
        self.focus_set()

    @property
    def body(self) -> tk.Frame:
        return self._body

    def add(
        self,
        key: str,
        title: str,
        page: tk.Misc,
        *,
        icon: str | None = None,
        step: int | None = None,
        state: str = "normal",
    ) -> None:
        page.grid(in_=self._body, row=0, column=0, sticky="nsew")
        page.grid_remove()
        idx = len(self._order)
        btn = tk.Frame(self._strip, bg=self._bg, cursor="hand2", highlightthickness=0)
        btn.pack(side=tk.LEFT, padx=(0 if idx == 0 else 6, 0))
        inner = tk.Frame(btn, bg=StyleManager.BG_SURFACE, padx=12, pady=8)
        inner.pack(fill=tk.BOTH, expand=True)
        row = tk.Frame(inner, bg=StyleManager.BG_SURFACE)
        row.pack()
        badge = tk.Label(
            row,
            text=str(step) if step is not None else "•",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=("Segoe UI", 9, "bold"),
            width=2,
            padx=2,
            pady=1,
        )
        badge.pack(side=tk.LEFT, padx=(0, 8))
        label = tk.Label(row, text=title, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_SECONDARY, font=("Segoe UI", 10, "bold"))
        label.pack(side=tk.LEFT)
        accent = tk.Frame(btn, bg=self._bg, height=3)
        accent.pack(fill=tk.X, side=tk.BOTTOM)
        entry = {
            "page": page,
            "btn": btn,
            "inner": inner,
            "row": row,
            "badge": badge,
            "label": label,
            "accent": accent,
            "state": state,
            "title": title,
            "step": step,
        }
        self._tabs[key] = entry
        self._order.append(key)
        for widget in (btn, inner, row, badge, label):
            widget.bind("<Button-1>", lambda _e, k=key: self.select(k))
            widget.bind("<Enter>", lambda _e, k=key: self._hover(k, True))
            widget.bind("<Leave>", lambda _e, k=key: self._hover(k, False))
        if not self._current:
            self.select(key)
        else:
            self._paint(key)

    def select(self, key: str) -> None:
        if key not in self._tabs:
            return
        if self._tabs[key]["state"] == "disabled":
            return
        previous = self._current
        # Mark previous as completed when advancing forward
        if previous and previous in self._tabs and previous != key:
            try:
                prev_i = self._order.index(previous)
                next_i = self._order.index(key)
                if next_i > prev_i and self._tabs[previous]["state"] not in {"error", "disabled"}:
                    self._tabs[previous]["state"] = "completed"
            except ValueError:
                pass
        self._current = key
        for tab_key, meta in self._tabs.items():
            if tab_key == key:
                meta["page"].grid()
            else:
                meta["page"].grid_remove()
            self._paint(tab_key)
        if previous != key and self._on_change:
            self._on_change(key)

    def select_by_index(self, index: int) -> None:
        if 0 <= index < len(self._order):
            self.select(self._order[index])

    def set_state(self, key: str, state: str) -> None:
        if key in self._tabs:
            self._tabs[key]["state"] = state
            self._paint(key)

    def current(self) -> str:
        return self._current

    def _move(self, delta: int) -> None:
        if not self._order:
            return
        try:
            index = self._order.index(self._current)
        except ValueError:
            index = 0
        nxt = (index + delta) % len(self._order)
        for _ in range(len(self._order)):
            key = self._order[nxt]
            if self._tabs[key]["state"] != "disabled":
                self.select(key)
                return
            nxt = (nxt + delta) % len(self._order)

    def _hover(self, key: str, active: bool) -> None:
        if key == self._current or self._tabs[key]["state"] == "disabled":
            return
        meta = self._tabs[key]
        bg = StyleManager.SURFACE_HOVER if active else StyleManager.BG_SURFACE
        for part in ("inner", "row", "label"):
            meta[part].configure(bg=bg)

    def _paint(self, key: str) -> None:
        meta = self._tabs[key]
        state = meta["state"]
        selected = key == self._current
        if state == "disabled":
            bg, fg, accent = StyleManager.BG_SURFACE, StyleManager.TEXT_DISABLED, self._bg
            badge_bg, badge_fg, badge_text = StyleManager.BG_CARD, StyleManager.TEXT_DISABLED, str(meta["step"] or "•")
        elif state == "error":
            bg = "#1E2A33" if selected else "#2A1A22"
            fg = StyleManager.ACCENT_RED
            accent = StyleManager.ACCENT_RED if selected else self._bg
            badge_bg, badge_fg, badge_text = "#3A1A20", StyleManager.ACCENT_RED, "!"
        elif state == "completed" and not selected:
            bg, fg, accent = StyleManager.ACCENT_TEAL_SOFT, StyleManager.ACCENT_TEAL, self._bg
            badge_bg, badge_fg, badge_text = StyleManager.ACCENT_TEAL, "#FFFFFF", "✓"
        elif selected:
            bg, fg, accent = StyleManager.SURFACE_HOVER, StyleManager.TEXT_PRIMARY, StyleManager.ACCENT_PURPLE
            badge_bg, badge_fg = StyleManager.ACCENT_PURPLE, "#FFFFFF"
            badge_text = "✓" if state == "completed" else str(meta["step"] or "•")
        else:
            bg, fg, accent = StyleManager.BG_SURFACE, StyleManager.TEXT_SECONDARY, self._bg
            badge_bg, badge_fg, badge_text = StyleManager.BG_CARD, StyleManager.TEXT_MUTED, str(meta["step"] or "•")
        for part in ("inner", "row", "label"):
            meta[part].configure(bg=bg)
        meta["label"].configure(fg=fg)
        meta["badge"].configure(bg=badge_bg, fg=badge_fg, text=badge_text)
        meta["accent"].configure(bg=accent, height=3 if selected else 2)
        meta["btn"].configure(bg=self._bg)


class SegmentedTabBar(tk.Frame):
    """Strip-only tabs for pages that swap content externally (e.g. Settings)."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_change: Callable[[str], Any] | None = None,
        bg: str | None = None,
    ) -> None:
        background = bg or StyleManager.BG_ROOT
        super().__init__(parent, bg=background)
        self._on_change = on_change
        self._bg = background
        self._tabs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._current = ""

    def add(self, key: str, title: str) -> None:
        idx = len(self._order)
        btn = tk.Frame(self, bg=self._bg, cursor="hand2")
        btn.pack(side=tk.LEFT, padx=(0 if idx == 0 else 6, 0))
        inner = tk.Frame(btn, bg=StyleManager.BG_SURFACE, padx=12, pady=8)
        inner.pack(fill=tk.BOTH)
        label = tk.Label(inner, text=title, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_SECONDARY, font=("Segoe UI", 10, "bold"))
        label.pack()
        accent = tk.Frame(btn, bg=self._bg, height=2)
        accent.pack(fill=tk.X, side=tk.BOTTOM)
        self._tabs[key] = {"btn": btn, "inner": inner, "label": label, "accent": accent}
        self._order.append(key)
        for widget in (btn, inner, label):
            widget.bind("<Button-1>", lambda _e, k=key: self.select(k))
            widget.bind("<Enter>", lambda _e, k=key: self._hover(k, True))
            widget.bind("<Leave>", lambda _e, k=key: self._hover(k, False))
        if not self._current:
            self.select(key, notify=False)
        else:
            self._paint(key)

    def select(self, key: str, *, notify: bool = True) -> None:
        if key not in self._tabs:
            return
        previous = self._current
        self._current = key
        for tab_key in self._tabs:
            self._paint(tab_key)
        if notify and previous != key and self._on_change:
            self._on_change(key)

    def _hover(self, key: str, active: bool) -> None:
        if key == self._current:
            return
        meta = self._tabs[key]
        bg = StyleManager.SURFACE_HOVER if active else StyleManager.BG_SURFACE
        meta["inner"].configure(bg=bg)
        meta["label"].configure(bg=bg)

    def _paint(self, key: str) -> None:
        meta = self._tabs[key]
        selected = key == self._current
        bg = StyleManager.SURFACE_3 if selected else StyleManager.BG_SURFACE
        fg = StyleManager.TEXT_PRIMARY if selected else StyleManager.TEXT_SECONDARY
        accent = StyleManager.ACCENT_TEAL if selected else self._bg
        meta["inner"].configure(bg=bg)
        meta["label"].configure(bg=bg, fg=fg)
        meta["accent"].configure(bg=accent)


class PopupMenu:
    """Dark custom popup replacing tk.Menu system chrome."""

    _open: PopupMenu | None = None

    def __init__(self, parent: tk.Misc, icons: IconStore | None = None) -> None:
        self.parent = parent
        self.icons = icons or IconStore()
        self._items: list[dict[str, Any]] = []
        self._win: tk.Toplevel | None = None

    def add_command(
        self,
        label: str,
        command: Callable[[], Any] | None = None,
        *,
        icon: str | None = None,
        danger: bool = False,
        separator: bool = False,
    ) -> None:
        self._items.append({"label": label, "command": command, "icon": icon, "danger": danger, "separator": separator})

    def add_separator(self) -> None:
        self._items.append({"separator": True})

    def show(self, *, anchor: tk.Misc | None = None, x: int | None = None, y: int | None = None) -> None:
        self.close()
        if PopupMenu._open is not None:
            PopupMenu._open.close()
        if anchor is not None:
            anchor.update_idletasks()
            x = anchor.winfo_rootx()
            y = anchor.winfo_rooty() + anchor.winfo_height() + 4
        x = int(x or 0)
        y = int(y or 0)

        win = tk.Toplevel(self.parent)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=StyleManager.BORDER_SOFT)
        body = tk.Frame(win, bg=StyleManager.BG_CARD_ELEVATED, padx=6, pady=6)
        body.pack(padx=1, pady=1)
        self._win = win
        PopupMenu._open = self
        self._armed = False
        win.after(80, lambda: setattr(self, "_armed", True))

        for item in self._items:
            if item.get("separator"):
                sep = tk.Frame(body, bg=StyleManager.BORDER_SOFT, height=1)
                sep.pack(fill=tk.X, pady=4, padx=4)
                continue
            danger = bool(item.get("danger"))
            row = tk.Frame(body, bg=StyleManager.BG_CARD_ELEVATED, cursor="hand2")
            row.pack(fill=tk.X, pady=1)
            inner = tk.Frame(row, bg=StyleManager.BG_CARD_ELEVATED, padx=10, pady=8)
            inner.pack(fill=tk.X)
            icon_name = item.get("icon")
            if icon_name:
                color = StyleManager.ACCENT_RED if danger else StyleManager.TEXT_SECONDARY
                photo = self.icons.get(str(icon_name), size=15, color=color)
                icon_lbl = tk.Label(inner, image=photo, bg=StyleManager.BG_CARD_ELEVATED)
                icon_lbl.image = photo  # type: ignore[attr-defined]
                icon_lbl.pack(side=tk.LEFT, padx=(0, 10))
            else:
                icon_lbl = None
            fg = StyleManager.ACCENT_RED if danger else StyleManager.TEXT_PRIMARY
            text = tk.Label(inner, text=item["label"], bg=StyleManager.BG_CARD_ELEVATED, fg=fg, font=StyleManager.FONT_BODY, anchor="w")
            text.pack(side=tk.LEFT, fill=tk.X, expand=True)

            def on_enter(_e=None, r=row, i=inner, t=text, ic=icon_lbl, d=danger):
                hover = "#3A1A20" if d else StyleManager.SURFACE_HOVER
                r.configure(bg=hover)
                i.configure(bg=hover)
                t.configure(bg=hover)
                if ic is not None:
                    ic.configure(bg=hover)

            def on_leave(_e=None, r=row, i=inner, t=text, ic=icon_lbl):
                r.configure(bg=StyleManager.BG_CARD_ELEVATED)
                i.configure(bg=StyleManager.BG_CARD_ELEVATED)
                t.configure(bg=StyleManager.BG_CARD_ELEVATED)
                if ic is not None:
                    ic.configure(bg=StyleManager.BG_CARD_ELEVATED)

            def on_click(_e=None, cmd=item.get("command")):
                self.close()
                if cmd:
                    cmd()

            for widget in (row, inner, text, icon_lbl):
                if widget is None:
                    continue
                widget.bind("<Enter>", on_enter)
                widget.bind("<Leave>", on_leave)
                widget.bind("<Button-1>", on_click)

        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        if x + w > sw - 8:
            x = sw - w - 8
        if y + h > sh - 8:
            y = max(8, y - h - 8)
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.bind("<Escape>", lambda _e: self.close())
        win.bind("<FocusOut>", self._on_focus_out)
        win.after(10, lambda: win.focus_force())
        if not getattr(PopupMenu, "_global_bound", False):
            root = self.parent.winfo_toplevel()
            root.bind_all("<Button-1>", PopupMenu._dispatch_global_click, add="+")
            root.bind_all("<Escape>", PopupMenu._dispatch_escape, add="+")
            PopupMenu._global_bound = True

    @staticmethod
    def _dispatch_global_click(event) -> None:
        menu = PopupMenu._open
        if menu is None:
            return
        menu._on_global_click(event)

    @staticmethod
    def _dispatch_escape(_event=None) -> None:
        if PopupMenu._open is not None:
            PopupMenu._open.close()

    def _on_focus_out(self, _event=None) -> None:
        if self._win is not None:
            self._win.after(120, self._maybe_close)

    def _maybe_close(self) -> None:
        if self._win is None:
            return
        try:
            focused = self._win.focus_displayof()
            if focused is None:
                self.close()
        except tk.TclError:
            self.close()

    def _on_global_click(self, event) -> None:
        if self._win is None or not getattr(self, "_armed", False):
            return
        try:
            x1, y1 = self._win.winfo_rootx(), self._win.winfo_rooty()
            x2, y2 = x1 + self._win.winfo_width(), y1 + self._win.winfo_height()
            if x1 <= event.x_root <= x2 and y1 <= event.y_root <= y2:
                return
        except tk.TclError:
            pass
        self.close()

    def close(self) -> None:
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None
        if PopupMenu._open is self:
            PopupMenu._open = None


class LoadingState(tk.Frame):
    def __init__(self, parent: tk.Misc, *, text: str = "Загрузка…", bg: str | None = None) -> None:
        background = bg or StyleManager.BG_CARD
        super().__init__(parent, bg=background)
        self._canvas = tk.Canvas(self, width=36, height=36, bg=background, highlightthickness=0)
        self._canvas.pack(pady=(12, 8))
        self._angle = 0
        self._label = tk.Label(self, text=text, bg=background, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL)
        self._label.pack()
        self._job: str | None = None
        self._spin()

    def _spin(self) -> None:
        self._canvas.delete("all")
        self._canvas.create_arc(4, 4, 32, 32, start=self._angle, extent=280, style=tk.ARC, outline=StyleManager.ACCENT_TEAL, width=3)
        self._angle = (self._angle + 12) % 360
        try:
            self._job = self.after(40, self._spin)
        except tk.TclError:
            self._job = None

    def destroy(self) -> None:  # type: ignore[override]
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
        super().destroy()


class ErrorState(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        *,
        title: str = "Ошибка",
        description: str = "",
        retry: Callable[[], Any] | None = None,
        bg: str | None = None,
    ) -> None:
        background = bg or StyleManager.BG_CARD
        super().__init__(parent, bg=background)
        tk.Label(self, text=title, bg=background, fg=StyleManager.ACCENT_RED, font=StyleManager.FONT_CARD_TITLE).pack(pady=(12, 4))
        if description:
            tk.Label(self, text=description, bg=background, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, wraplength=420, justify=tk.CENTER).pack()
        if retry:
            ttk.Button(self, text="Повторить", style="Secondary.TButton", command=retry).pack(pady=(12, 8))
