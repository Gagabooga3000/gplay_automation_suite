from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from ..icons import IconStore
from ..theme import SoftButton, StyleManager


class StatusBadge(tk.Frame):
    COLORS = {
        "moderation": (StyleManager.ACCENT_AMBER, "#3A2E14"),
        "publication": (StyleManager.ACCENT_PURPLE, "#241A40"),
        "test": (StyleManager.ACCENT_BLUE, "#0F2A3A"),
        "ok": (StyleManager.ACCENT_EMERALD, "#143328"),
        "published": (StyleManager.ACCENT_EMERALD, "#143328"),
        "success": (StyleManager.ACCENT_EMERALD, "#143328"),
        "error": (StyleManager.ACCENT_RED, "#3A1A20"),
        "ban": (StyleManager.ACCENT_RED, "#3A1A20"),
        "unchecked": (StyleManager.ACCENT_BLUE, "#14253A"),
        "info": (StyleManager.ACCENT_BLUE, "#14253A"),
        "active": (StyleManager.ACCENT_PURPLE, StyleManager.ACCENT_PURPLE_SOFT),
        "inactive": (StyleManager.TEXT_MUTED, StyleManager.BG_SURFACE),
        "muted": (StyleManager.TEXT_MUTED, StyleManager.BG_SURFACE),
        "warn": (StyleManager.ACCENT_AMBER, "#3A2E14"),
        "dry": (StyleManager.ACCENT_PURPLE, "#241A40"),
        "real": (StyleManager.ACCENT_EMERALD, "#143328"),
    }

    def __init__(self, parent: tk.Misc, text: str = "", kind: str = "muted", *, show_dot: bool = True, **kwargs) -> None:
        bg = kwargs.pop("bg", StyleManager.BG_CARD)
        super().__init__(parent, bg=bg)
        self._kind = kind
        color, chip_bg = self.COLORS.get(kind, self.COLORS["muted"])
        self._chip = tk.Canvas(self, width=1, height=22, highlightthickness=0, bd=0, bg=bg)
        self._chip.pack()
        self._show_dot = show_dot
        self._label = text
        self._color = color
        self._chip_bg = chip_bg
        self._paint()

    def set_text(self, text: str, kind: str | None = None) -> None:
        if kind:
            self._kind = kind
        self._color, self._chip_bg = self.COLORS.get(self._kind, self.COLORS["muted"])
        self._label = text
        self._paint()

    def _paint(self) -> None:
        text = self._label or ""
        # measure
        tmp = self._chip.create_text(0, 0, text=text, font=(StyleManager.FONT_FAMILY, 9, "bold"), anchor="nw")
        bbox = self._chip.bbox(tmp) or (0, 0, 40, 10)
        self._chip.delete("all")
        tw = bbox[2] - bbox[0]
        pad_x = 9
        dot_w = 12 if self._show_dot else 0
        w = tw + pad_x * 2 + dot_w
        h = 22
        r = StyleManager.RADIUS_BADGE
        self._chip.configure(width=w, height=h, bg=self.cget("bg"))
        self._round(self._chip, 0, 0, w - 1, h - 1, min(r, h // 2), self._chip_bg)
        x = pad_x
        if self._show_dot:
            self._chip.create_text(x + 3, h // 2, text="●", fill=self._color, font=("Segoe UI", 7))
            x += dot_w
        self._chip.create_text(x + tw // 2, h // 2, text=text, fill=self._color, font=(StyleManager.FONT_FAMILY, 9, "bold"))

    @staticmethod
    def _round(canvas: tk.Canvas, x1, y1, x2, y2, r, fill) -> None:
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        canvas.create_polygon(points, smooth=True, fill=fill, outline="")


def status_kind_from_text(value: str) -> str:
    text = (value or "").lower()
    if any(x in text for x in ("бан", "ban")):
        return "ban"
    if any(x in text for x in ("ошиб", "error", "fail")):
        return "error"
    if any(x in text for x in ("тестов", "test sent", "sent to test")):
        return "test"
    if (
        "в публикац" in text
        or "to publication" in text
        or ("публикац" in text and "опублик" not in text)
    ):
        return "publication"
    if any(x in text for x in ("модер", "review", "draft", "чернов")):
        return "moderation"
    if any(x in text for x in ("успех", "ok", "есть", "опублик", "active", "акту", "publish")):
        return "ok"
    if any(x in text for x in ("не провер", "unchecked", "ожид")):
        return "unchecked"
    if any(x in text for x in ("предупрежд", "warn", "дублик")):
        return "warn"
    return "muted"


class IconButton(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        icons: IconStore,
        icon: str,
        command: Callable[[], Any] | None = None,
        *,
        tooltip: str = "",
        size: int = 18,
        color: str | None = None,
        bg: str | None = None,
        hover_bg: str | None = None,
        padx: int = 8,
        pady: int = 6,
    ) -> None:
        background = bg or StyleManager.BG_SURFACE
        super().__init__(parent, bg=background, highlightthickness=0, cursor="hand2")
        self._bg = background
        self._hover = hover_bg or StyleManager.BG_HOVER
        self._command = command
        self._canvas = tk.Canvas(
            self,
            width=size + padx * 2,
            height=size + pady * 2,
            bg=background,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack()
        self._size = size
        self._padx = padx
        self._pady = pady
        self._photo = icons.get(icon, size=size, color=color or StyleManager.TEXT_SECONDARY)
        self._draw(self._bg)
        for widget in (self, self._canvas):
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<Button-1>", self._on_click)
        if tooltip:
            from .states import Tooltip

            Tooltip(self, tooltip)

    def _draw(self, fill: str) -> None:
        self._canvas.delete("all")
        w = self._size + self._padx * 2
        h = self._size + self._pady * 2
        r = StyleManager.RADIUS_SMALL
        points = [
            r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h, r, h, 0, h, 0, h - r, 0, r, 0, 0,
        ]
        self._canvas.create_polygon(points, smooth=True, fill=fill, outline="")
        self._canvas.create_image(w // 2, h // 2, image=self._photo)
        self._canvas.image = self._photo  # type: ignore[attr-defined]

    def _on_enter(self, _event=None) -> None:
        self._draw(self._hover)

    def _on_leave(self, _event=None) -> None:
        self._draw(self._bg)

    def _on_click(self, _event=None) -> None:
        if self._command:
            self._command()


class FilterChip(tk.Canvas):
    """Compact filter pill (~29px) with real rounded corners."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        *,
        active: bool = False,
        command: Callable[[], Any] | None = None,
        color: str | None = None,
    ) -> None:
        host_bg = StyleManager.BG_CARD
        try:
            host_bg = parent.cget("bg")
        except Exception:
            pass
        super().__init__(
            parent,
            highlightthickness=0,
            bd=0,
            bg=host_bg,
            cursor="hand2",
            height=StyleManager.COMPACT_CONTROL_HEIGHT,
        )
        self._active = active
        self._command = command
        self._accent = color or StyleManager.ACCENT_PURPLE
        self._text = text
        self._hover = False
        self.bind("<Button-1>", lambda _e: self._command() if self._command else None)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self._paint()

    def set_active(self, active: bool) -> None:
        self._active = active
        self._paint()

    def set_text(self, text: str) -> None:
        self._text = text
        self._paint()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        if not self._active:
            self._paint()

    def _paint(self) -> None:
        if self._active:
            bg, fg, border = self._accent, "#ffffff", self._accent
        else:
            bg = StyleManager.BG_SURFACE
            fg = StyleManager.TEXT_SECONDARY
            border = StyleManager.BORDER_LIGHT if self._hover else StyleManager.BORDER
        tmp = self.create_text(0, 0, text=self._text, font=(StyleManager.FONT_FAMILY, 10, "normal"), anchor="nw")
        bbox = self.bbox(tmp) or (0, 0, 40, 10)
        self.delete("all")
        tw = bbox[2] - bbox[0]
        pad_x = 11
        h = StyleManager.COMPACT_CONTROL_HEIGHT
        w = tw + pad_x * 2
        r = StyleManager.RADIUS_CHIP
        self.configure(width=w, height=h)
        self._round(0, 0, w - 1, h - 1, r, border)
        self._round(1, 1, w - 2, h - 2, max(1, r - 1), bg)
        self.create_text(w // 2, h // 2, text=self._text, fill=fg, font=(StyleManager.FONT_FAMILY, 10, "normal"))

    def _round(self, x1, y1, x2, y2, r, fill) -> None:
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.create_polygon(points, smooth=True, fill=fill, outline="")


class KpiCard(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        *,
        title: str,
        icon_photo: Any = None,
        accent: str = StyleManager.ACCENT_TEAL,
        hint: str = "",
    ) -> None:
        from ..theme import RoundedCard

        self._shell = RoundedCard(parent, radius=StyleManager.RADIUS_MEDIUM, padx=14, pady=14)
        super().__init__(self._shell.body, bg=StyleManager.BG_CARD)
        self.pack(fill=tk.BOTH, expand=True)
        self.grid = self._shell.grid  # type: ignore[method-assign]
        self.pack = self._shell.pack  # type: ignore[method-assign]
        self.place = self._shell.place  # type: ignore[method-assign]
        self._accent = accent
        row = tk.Frame(self, bg=StyleManager.BG_CARD)
        row.pack(fill=tk.X)

        icon_well = tk.Frame(row, bg=StyleManager.BG_SURFACE, padx=10, pady=10)
        icon_well.pack(side=tk.LEFT)
        icon_well.configure(highlightthickness=1, highlightbackground=accent)
        if icon_photo is not None:
            lbl = tk.Label(icon_well, image=icon_photo, bg=StyleManager.BG_SURFACE)
            lbl.image = icon_photo  # type: ignore[attr-defined]
            lbl.pack()
        else:
            tk.Label(icon_well, text="●", bg=StyleManager.BG_SURFACE, fg=accent, font=("Segoe UI", 16, "bold")).pack()

        text_col = tk.Frame(row, bg=StyleManager.BG_CARD)
        text_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 0))
        self.value_label = tk.Label(
            text_col, text="0", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_KPI, anchor="w"
        )
        self.value_label.pack(fill=tk.X)
        tk.Label(
            text_col, text=title, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, anchor="w"
        ).pack(fill=tk.X)
        self.hint_label = tk.Label(
            text_col, text=hint, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, anchor="w"
        )
        self.hint_label.pack(fill=tk.X, pady=(2, 0))

    def set_value(self, value: object, hint: str | None = None) -> None:
        self.value_label.configure(text=str(value))
        if hint is not None:
            self.hint_label.configure(text=hint)


class PaginationBar(tk.Frame):
    def __init__(self, parent: tk.Misc, *, on_change: Callable[[int], None] | None = None) -> None:
        super().__init__(parent, bg=StyleManager.BG_CARD)
        self._on_change = on_change
        self._page = 1
        self._pages = 1
        SoftButton(self, text="‹", style="Ghost.TButton", command=self._prev, width=3).pack(side=tk.LEFT)
        self._label = tk.Label(self, text="1 / 1", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY)
        self._label.pack(side=tk.LEFT, padx=8)
        SoftButton(self, text="›", style="Ghost.TButton", command=self._next, width=3).pack(side=tk.LEFT)

    def set_pages(self, page: int, pages: int) -> None:
        self._page = max(1, page)
        self._pages = max(1, pages)
        self._label.configure(text=f"{self._page} / {self._pages}")

    def _prev(self) -> None:
        if self._page > 1:
            self._page -= 1
            self._label.configure(text=f"{self._page} / {self._pages}")
            if self._on_change:
                self._on_change(self._page)

    def _next(self) -> None:
        if self._page < self._pages:
            self._page += 1
            self._label.configure(text=f"{self._page} / {self._pages}")
            if self._on_change:
                self._on_change(self._page)


# Keep ttk import used by callers that still mix styles
_ = ttk
