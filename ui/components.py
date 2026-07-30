from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from .theme import StyleManager


class Tooltip:
    """Small delayed tooltip for compact navigation and truncated values."""

    def __init__(self, widget: tk.Misc, text: str, *, delay: int = 450) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self._job: str | None = None
        self._window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add=True)
        widget.bind("<Leave>", self._hide, add=True)
        widget.bind("<ButtonPress>", self._hide, add=True)

    def _schedule(self, _event: tk.Event | None = None) -> None:
        self._cancel()
        self._job = self.widget.after(self.delay, self._show)

    def _cancel(self) -> None:
        if self._job is not None:
            self.widget.after_cancel(self._job)
            self._job = None

    def _show(self) -> None:
        self._job = None
        if self._window is not None or not self.widget.winfo_exists():
            return
        tip = tk.Toplevel(self.widget)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.configure(bg=StyleManager.BORDER)
        label = tk.Label(
            tip,
            text=self.text,
            bg=StyleManager.BG_ELEVATED,
            fg=StyleManager.TEXT,
            font=StyleManager.FONT_SMALL,
            padx=10,
            pady=6,
        )
        label.pack(padx=1, pady=1)
        tip.update_idletasks()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 8
        y = self.widget.winfo_rooty() + max(0, (self.widget.winfo_height() - tip.winfo_reqheight()) // 2)
        tip.geometry(f"+{x}+{y}")
        self._window = tip

    def _hide(self, _event: tk.Event | None = None) -> None:
        self._cancel()
        if self._window is not None:
            self._window.destroy()
            self._window = None


class SurfaceCard(tk.Frame):
    """Bordered surface used by dashboard cards and panels."""

    def __init__(self, parent: tk.Misc, *, elevated: bool = False, padding: int | tuple[int, int] = 16, **kwargs) -> None:
        bg = StyleManager.BG_ELEVATED if elevated else StyleManager.BG_CARD
        super().__init__(
            parent,
            bg=bg,
            highlightthickness=1,
            highlightbackground=StyleManager.BORDER,
            highlightcolor=StyleManager.BORDER_ACTIVE,
            padx=padding[0] if isinstance(padding, tuple) else padding,
            pady=padding[1] if isinstance(padding, tuple) else padding,
            **kwargs,
        )
        self.surface_bg = bg


class AppButton(tk.Button):
    """Tk button with consistent CRM variants and hover/focus states."""

    VARIANTS = {
        "primary": (StyleManager.PRIMARY, StyleManager.PRIMARY_HOVER, StyleManager.TEXT),
        "secondary": (StyleManager.SECONDARY, StyleManager.SECONDARY_HOVER, StyleManager.TEXT),
        "ghost": (StyleManager.BG_WORKSPACE, StyleManager.BG_HOVER, StyleManager.TEXT_MUTED),
        "danger": (StyleManager.DANGER, StyleManager.DANGER_HOVER, "#ffffff"),
        "success": (StyleManager.STATUS_OK, "#3BD487", "#ffffff"),
    }

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        variant: str = "secondary",
        width: int = 0,
        **kwargs,
    ) -> None:
        normal, hover, foreground = self.VARIANTS.get(variant, self.VARIANTS["secondary"])
        super().__init__(
            parent,
            text=text,
            command=command,
            bg=normal,
            activebackground=hover,
            fg=foreground,
            activeforeground=StyleManager.TEXT,
            disabledforeground=StyleManager.TEXT_DISABLED,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=1,
            highlightbackground=normal if variant != "ghost" else StyleManager.BORDER,
            highlightcolor=StyleManager.BORDER_ACTIVE,
            padx=14,
            pady=8,
            cursor="hand2",
            font=("Segoe UI Semibold", 9),
            width=width,
            **kwargs,
        )
        self._normal_bg = normal
        self._hover_bg = hover
        self.bind("<Enter>", lambda _event: self.configure(bg=self._hover_bg) if self["state"] != tk.DISABLED else None)
        self.bind("<Leave>", lambda _event: self.configure(bg=self._normal_bg) if self["state"] != tk.DISABLED else None)


class SearchInput(tk.Frame):
    def __init__(self, parent: tk.Misc, variable: tk.StringVar, *, placeholder: str = "Поиск") -> None:
        super().__init__(
            parent,
            bg=StyleManager.BG_INPUT,
            highlightthickness=1,
            highlightbackground=StyleManager.BORDER,
            highlightcolor=StyleManager.BORDER_ACTIVE,
        )
        self.variable = variable
        tk.Label(
            self,
            text="⌕",
            bg=StyleManager.BG_INPUT,
            fg=StyleManager.TEXT_MUTED,
            font=("Segoe UI", 13),
        ).pack(side=tk.LEFT, padx=(9, 4))
        self.entry = tk.Entry(
            self,
            textvariable=variable,
            bg=StyleManager.BG_INPUT,
            fg=StyleManager.TEXT,
            insertbackground=StyleManager.TEXT,
            relief=tk.FLAT,
            bd=0,
            font=StyleManager.FONT_SMALL,
        )
        self.entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8), pady=7)
        self.placeholder = placeholder
        Tooltip(self, placeholder)


class SectionHeader(ttk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        subtitle: str = "",
        *,
        style: str = "Card.TFrame",
    ) -> None:
        super().__init__(parent, style=style)
        label_style = "CardTitle.TLabel" if style == "Card.TFrame" else "SectionTitle.TLabel"
        muted_style = "CardMuted.TLabel" if style == "Card.TFrame" else "Muted.TLabel"
        ttk.Label(self, text=title, style=label_style).pack(anchor=tk.W)
        if subtitle:
            ttk.Label(self, text=subtitle, style=muted_style).pack(anchor=tk.W, pady=(3, 0))


class StatusBadge(tk.Label):
    COLORS = {
        "success": (StyleManager.STATUS_OK, "#0C2B22"),
        "warning": (StyleManager.STATUS_WARN, "#302610"),
        "error": (StyleManager.STATUS_ERR, "#351722"),
        "info": (StyleManager.STATUS_INFO, "#102A42"),
        "purple": (StyleManager.PURPLE, "#241A42"),
        "neutral": (StyleManager.TEXT_MUTED, StyleManager.BG_ELEVATED),
    }

    def __init__(self, parent: tk.Misc, text: str, *, kind: str = "neutral") -> None:
        fg, bg = self.COLORS.get(kind, self.COLORS["neutral"])
        super().__init__(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=("Segoe UI Semibold", 8),
            padx=8,
            pady=3,
        )
