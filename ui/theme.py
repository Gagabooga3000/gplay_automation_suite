from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class StyleManager:
    """Centralized dark theme used by the desktop application."""

    BG_ROOT = "#0b1020"
    BG_CARD = "#121a2d"
    BG_ELEVATED = "#18233a"
    BG_INPUT = "#0d1527"
    BORDER = "#263552"
    BORDER_ACTIVE = "#4f7cff"
    TEXT = "#eef3ff"
    TEXT_MUTED = "#94a3bd"
    PRIMARY = "#5b7cff"
    PRIMARY_HOVER = "#7290ff"
    SECONDARY = "#22304b"
    SECONDARY_HOVER = "#2d3d5e"
    DANGER = "#d95763"
    DANGER_HOVER = "#e56c77"
    STATUS_OK = "#54d39a"
    STATUS_WARN = "#f5bd62"
    STATUS_ERR = "#ff7380"
    STATUS_INFO = "#75b7ff"

    FONT = ("Segoe UI", 10)
    FONT_SMALL = ("Segoe UI", 9)
    FONT_TITLE = ("Segoe UI Semibold", 22)
    FONT_CARD_TITLE = ("Segoe UI Semibold", 12)
    FONT_VALUE = ("Segoe UI Semibold", 16)

    @classmethod
    def apply(cls, root: tk.Misc) -> None:
        root.configure(bg=cls.BG_ROOT)
        root.option_add("*Font", cls.FONT)
        root.option_add("*tearOff", False)

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT)
        style.configure("Root.TFrame", background=cls.BG_ROOT)
        style.configure("Card.TFrame", background=cls.BG_CARD)
        style.configure("Elevated.TFrame", background=cls.BG_ELEVATED)

        style.configure("TLabel", background=cls.BG_ROOT, foreground=cls.TEXT)
        style.configure("Title.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_TITLE)
        style.configure("Muted.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT_MUTED, font=cls.FONT_SMALL)
        style.configure("CardMuted.TLabel", background=cls.BG_CARD, foreground=cls.TEXT_MUTED, font=cls.FONT_SMALL)
        style.configure("CardTitle.TLabel", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)
        style.configure("SectionTitle.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)
        style.configure("StatValue.TLabel", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_VALUE)
        style.configure("Stat.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT_MUTED, font=cls.FONT_SMALL)
        style.configure("CardStat.TLabel", background=cls.BG_CARD, foreground=cls.TEXT_MUTED, font=cls.FONT_SMALL)

        cls._button(style, "Primary.TButton", cls.PRIMARY, cls.TEXT, cls.PRIMARY_HOVER)
        cls._button(style, "Secondary.TButton", cls.SECONDARY, cls.TEXT, cls.SECONDARY_HOVER)
        cls._button(style, "Danger.TButton", cls.DANGER, "#ffffff", cls.DANGER_HOVER)

        style.configure(
            "TCheckbutton",
            background=cls.BG_ROOT,
            foreground=cls.TEXT,
            indicatorcolor=cls.BG_INPUT,
            indicatormargin=6,
            padding=(4, 3),
        )
        style.map(
            "TCheckbutton",
            background=[("active", cls.BG_ROOT)],
            foreground=[("disabled", cls.TEXT_MUTED)],
            indicatorcolor=[("selected", cls.PRIMARY), ("active", cls.BORDER_ACTIVE)],
        )
        style.configure(
            "Card.TCheckbutton",
            background=cls.BG_CARD,
            foreground=cls.TEXT,
            indicatorcolor=cls.BG_INPUT,
            padding=(4, 3),
        )
        style.map(
            "Card.TCheckbutton",
            background=[("active", cls.BG_CARD)],
            indicatorcolor=[("selected", cls.PRIMARY), ("active", cls.BORDER_ACTIVE)],
        )

        style.configure(
            "Treeview",
            background=cls.BG_CARD,
            fieldbackground=cls.BG_CARD,
            foreground=cls.TEXT,
            borderwidth=0,
            relief=tk.FLAT,
            rowheight=34,
        )
        style.map(
            "Treeview",
            background=[("selected", "#29406f")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Treeview.Heading",
            background=cls.BG_ELEVATED,
            foreground=cls.TEXT_MUTED,
            borderwidth=0,
            relief=tk.FLAT,
            padding=(8, 9),
            font=("Segoe UI Semibold", 9),
        )
        style.map("Treeview.Heading", background=[("active", cls.SECONDARY_HOVER)])

        style.configure("TNotebook", background=cls.BG_ROOT, borderwidth=0, tabmargins=0)
        style.configure(
            "TNotebook.Tab",
            background=cls.BG_ELEVATED,
            foreground=cls.TEXT_MUTED,
            borderwidth=0,
            padding=(18, 10),
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", cls.PRIMARY), ("active", cls.SECONDARY_HOVER)],
            foreground=[("selected", "#ffffff"), ("active", cls.TEXT)],
        )
        style.configure("TLabelframe", background=cls.BG_ROOT, foreground=cls.TEXT, bordercolor=cls.BORDER)
        style.configure("TLabelframe.Label", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)
        style.configure("Card.TLabelframe", background=cls.BG_CARD, foreground=cls.TEXT, bordercolor=cls.BORDER)
        style.configure("Card.TLabelframe.Label", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)

        style.configure(
            "Horizontal.TProgressbar",
            background=cls.PRIMARY,
            troughcolor=cls.BG_INPUT,
            borderwidth=0,
            lightcolor=cls.PRIMARY,
            darkcolor=cls.PRIMARY,
        )
        style.configure("Vertical.TScrollbar", background=cls.SECONDARY, troughcolor=cls.BG_ROOT, borderwidth=0)
        style.configure("Horizontal.TScrollbar", background=cls.SECONDARY, troughcolor=cls.BG_ROOT, borderwidth=0)

    @classmethod
    def _button(cls, style: ttk.Style, name: str, bg: str, fg: str, hover: str) -> None:
        style.configure(
            name,
            background=bg,
            foreground=fg,
            borderwidth=0,
            relief=tk.FLAT,
            padding=(13, 8),
            font=("Segoe UI Semibold", 9),
        )
        style.map(
            name,
            background=[("active", hover), ("pressed", hover), ("disabled", cls.BG_ELEVATED)],
            foreground=[("disabled", cls.TEXT_MUTED)],
        )

    @classmethod
    def entry_widget(cls, parent: tk.Misc, **kwargs) -> tk.Entry:
        options = {
            "bg": cls.BG_INPUT,
            "fg": cls.TEXT,
            "insertbackground": cls.TEXT,
            "disabledbackground": cls.BG_ELEVATED,
            "disabledforeground": cls.TEXT_MUTED,
            "readonlybackground": cls.BG_ELEVATED,
            "relief": tk.FLAT,
            "highlightthickness": 1,
            "highlightbackground": cls.BORDER,
            "highlightcolor": cls.BORDER_ACTIVE,
            "bd": 0,
            "font": cls.FONT,
        }
        options.update(kwargs)
        return tk.Entry(parent, **options)

    @classmethod
    def text_widget(cls, parent: tk.Misc, **kwargs) -> tk.Text:
        options = {
            "bg": cls.BG_INPUT,
            "fg": cls.TEXT,
            "insertbackground": cls.TEXT,
            "selectbackground": "#35538c",
            "selectforeground": "#ffffff",
            "relief": tk.FLAT,
            "highlightthickness": 1,
            "highlightbackground": cls.BORDER,
            "highlightcolor": cls.BORDER_ACTIVE,
            "bd": 0,
            "padx": 10,
            "pady": 8,
            "font": cls.FONT,
        }
        options.update(kwargs)
        return tk.Text(parent, **options)


class ToastNotification:
    COLORS = {
        "success": StyleManager.STATUS_OK,
        "error": StyleManager.STATUS_ERR,
        "warning": StyleManager.STATUS_WARN,
        "info": StyleManager.STATUS_INFO,
    }

    @classmethod
    def show(cls, parent: tk.Misc, message: str, *, kind: str = "info", duration: int = 2800) -> None:
        try:
            toast = tk.Toplevel(parent)
            toast.overrideredirect(True)
            toast.attributes("-topmost", True)
            toast.configure(bg=StyleManager.BORDER)

            body = tk.Frame(toast, bg=StyleManager.BG_ELEVATED, padx=14, pady=11)
            body.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
            dot = tk.Label(body, text="●", bg=StyleManager.BG_ELEVATED, fg=cls.COLORS.get(kind, cls.COLORS["info"]))
            dot.pack(side=tk.LEFT, padx=(0, 9))
            tk.Label(
                body,
                text=str(message),
                bg=StyleManager.BG_ELEVATED,
                fg=StyleManager.TEXT,
                font=StyleManager.FONT,
                justify=tk.LEFT,
                wraplength=420,
            ).pack(side=tk.LEFT)

            toast.update_idletasks()
            host = parent.winfo_toplevel()
            x = host.winfo_rootx() + host.winfo_width() - toast.winfo_reqwidth() - 24
            y = host.winfo_rooty() + host.winfo_height() - toast.winfo_reqheight() - 38
            toast.geometry(f"+{max(0, x)}+{max(0, y)}")
            toast.after(max(700, duration), toast.destroy)
            toast.bind("<Button-1>", lambda _event: toast.destroy())
        except tk.TclError:
            return
