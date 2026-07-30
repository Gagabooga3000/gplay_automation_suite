"""Empty states, tooltips and loading helpers."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from ..icons import IconStore
from ..theme import StyleManager


class Tooltip:
    """Delayed dark tooltip that stays on-screen."""

    _active: tk.Toplevel | None = None
    _job: str | None = None

    def __init__(self, widget: tk.Misc, text: str, *, delay_ms: int = 450) -> None:
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        widget.bind("<Enter>", self._schedule, add=True)
        widget.bind("<Leave>", self._hide, add=True)
        widget.bind("<ButtonPress>", self._hide, add=True)

    def _schedule(self, _event=None) -> None:
        self._cancel()
        try:
            self._job = self.widget.after(self.delay_ms, self._show)
        except tk.TclError:
            pass

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _hide(self, _event=None) -> None:
        self._cancel()
        if Tooltip._active is not None:
            try:
                Tooltip._active.destroy()
            except tk.TclError:
                pass
            Tooltip._active = None

    def _show(self) -> None:
        self._job = None
        if not self.text:
            return
        self._hide()
        try:
            tip = tk.Toplevel(self.widget)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tip.configure(bg=StyleManager.BORDER_SOFT)
            body = tk.Frame(tip, bg=StyleManager.BG_CARD_ELEVATED, padx=10, pady=6)
            body.pack(padx=1, pady=1)
            tk.Label(
                body,
                text=self.text,
                bg=StyleManager.BG_CARD_ELEVATED,
                fg=StyleManager.TEXT_PRIMARY,
                font=StyleManager.FONT_SMALL,
                justify=tk.LEFT,
                wraplength=320,
            ).pack()
            tip.update_idletasks()
            x = self.widget.winfo_pointerx() + 12
            y = self.widget.winfo_pointery() + 16
            sw = tip.winfo_screenwidth()
            sh = tip.winfo_screenheight()
            w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
            if x + w > sw - 8:
                x = sw - w - 8
            if y + h > sh - 8:
                y = sh - h - 8
            tip.geometry(f"+{max(0, x)}+{max(0, y)}")
            Tooltip._active = tip
        except tk.TclError:
            Tooltip._active = None


class EmptyState(tk.Frame):
    """Reusable empty / placeholder block with icon, copy and actions."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        title: str,
        description: str = "",
        icon: str = "monitor",
        icons: IconStore | None = None,
        primary_text: str = "",
        primary_command: Callable[[], Any] | None = None,
        secondary_text: str = "",
        secondary_command: Callable[[], Any] | None = None,
        bg: str | None = None,
    ) -> None:
        background = bg or StyleManager.BG_CARD
        super().__init__(parent, bg=background)
        store = icons or IconStore()
        photo = store.get(icon, size=28, color=StyleManager.ACCENT_PURPLE)
        well = tk.Frame(
            self,
            bg=StyleManager.BG_SURFACE,
            padx=8,
            pady=8,
            highlightthickness=1,
            highlightbackground=StyleManager.BORDER_SOFT,
        )
        well.pack(pady=(0, 6))
        lbl = tk.Label(well, image=photo, bg=StyleManager.BG_SURFACE)
        lbl.image = photo  # type: ignore[attr-defined]
        lbl.pack()
        tk.Label(self, text=title, bg=background, fg=StyleManager.TEXT_PRIMARY, font=StyleManager.FONT_CARD_TITLE).pack()
        if description:
            tk.Label(
                self,
                text=description,
                bg=background,
                fg=StyleManager.TEXT_SECONDARY,
                font=StyleManager.FONT_TINY,
                wraplength=320,
                justify=tk.CENTER,
            ).pack(pady=(3, 0))
        actions = tk.Frame(self, bg=background)
        actions.pack(pady=(8, 0))
        if primary_text and primary_command:
            from ..theme import SoftButton

            SoftButton(actions, text=primary_text, style="Primary.TButton", command=primary_command).pack(
                side=tk.LEFT, padx=(0, StyleManager.CONTROL_SPACING)
            )
        if secondary_text and secondary_command:
            from ..theme import SoftButton

            SoftButton(actions, text=secondary_text, style="Secondary.TButton", command=secondary_command).pack(side=tk.LEFT)


class CollapsibleSection(tk.Frame):
    """Simple open/close group used by automation section lists."""

    def __init__(self, parent: tk.Misc, title: str, *, open: bool = True, bg: str | None = None) -> None:
        background = bg or StyleManager.SURFACE_2
        super().__init__(parent, bg=background, highlightthickness=1, highlightbackground=StyleManager.BORDER_SOFT)
        self._open = open
        self._bg = background
        head = tk.Frame(self, bg=background, cursor="hand2")
        head.pack(fill=tk.X, padx=12, pady=10)
        self._chevron = tk.Label(head, text="▾" if open else "▸", bg=background, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_BODY)
        self._chevron.pack(side=tk.LEFT)
        self._title = tk.Label(head, text=title, bg=background, fg=StyleManager.TEXT_PRIMARY, font=StyleManager.FONT_CARD_TITLE)
        self._title.pack(side=tk.LEFT, padx=(8, 0))
        self._status = tk.Label(head, text="", bg=background, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY)
        self._status.pack(side=tk.RIGHT)
        self.body = tk.Frame(self, bg=background)
        if open:
            self.body.pack(fill=tk.X, padx=12, pady=(0, 12))
        self._body_pack = {"fill": tk.X, "padx": 12, "pady": (0, 12)}
        for widget in (head, self._chevron, self._title, self._status):
            widget.bind("<Button-1>", self.toggle)

    def set_status(self, text: str, *, ok: bool = False, warn: bool = False) -> None:
        color = StyleManager.ACCENT_EMERALD if ok else (StyleManager.ACCENT_AMBER if warn else StyleManager.TEXT_MUTED)
        self._status.configure(text=text, fg=color)

    def toggle(self, _event=None) -> None:
        self._open = not self._open
        self._chevron.configure(text="▾" if self._open else "▸")
        if self._open:
            self.body.pack(**self._body_pack)
        else:
            self.body.pack_forget()
