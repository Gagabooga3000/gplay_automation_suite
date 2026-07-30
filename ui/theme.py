from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class StyleManager:
    """Design tokens sampled from design/01..08 reference screenshots (1536×960)."""

    # Surfaces — purple-navy system from references
    BG_ROOT = "#0A0E17"
    BG_SIDEBAR = "#090E17"
    BG_TOPBAR = "#0A0E17"
    BG_TITLEBAR = "#070A11"
    SURFACE_1 = "#0B111C"
    SURFACE_2 = "#111724"
    SURFACE_3 = "#0D1421"
    SURFACE_HOVER = "#161E2E"
    SURFACE_SELECTED = "#1A1740"
    INPUT_BG = "#0D1421"

    BG_SURFACE = SURFACE_1
    BG_CARD = SURFACE_2
    BG_CARD_ELEVATED = "#141B2B"
    BG_CARD_ALT = "#121A29"
    BG_INPUT = INPUT_BG
    BG_HOVER = SURFACE_HOVER
    BG_SELECTED = SURFACE_SELECTED
    BG_HEADER = "#0E1522"

    BORDER_SOFT = "#1C2638"
    BORDER_NORMAL = "#263147"
    BORDER = BORDER_NORMAL
    BORDER_LIGHT = "#2E3A52"
    DIVIDER = "#1C2638"
    BORDER_ACTIVE = "#7C4DFF"

    TEXT_PRIMARY = "#F1F3F8"
    TEXT_SECONDARY = "#8791A5"
    TEXT_MUTED = "#6B7589"
    TEXT_DISABLED = "#4A5366"
    TEXT_UUID = "#6B7589"
    TEXT_BODY = "#CDD3E0"

    # Accents from references
    ACCENT_PURPLE = "#7C4DFF"
    ACCENT_PURPLE_HOVER = "#8E66FF"
    ACCENT_PURPLE_SOFT = "#221E49"
    ACCENT_PURPLE_LIGHT = "#9B78FF"
    ACCENT_EMERALD = "#34E39A"
    ACCENT_GREEN = ACCENT_EMERALD
    ACCENT_AMBER = "#FFB32C"
    ACCENT_RED = "#FF4E68"
    ACCENT_BLUE = "#52A7FF"
    # Teal kept as alias → purple for leftover call sites
    ACCENT_TEAL = ACCENT_PURPLE
    ACCENT_TEAL_HOVER = ACCENT_PURPLE_HOVER
    ACCENT_TEAL_SOFT = ACCENT_PURPLE_SOFT

    BG_ELEVATED = BG_CARD_ELEVATED
    TEXT = TEXT_PRIMARY
    PRIMARY = ACCENT_PURPLE
    PRIMARY_HOVER = ACCENT_PURPLE_HOVER
    SECONDARY = BG_SURFACE
    SECONDARY_HOVER = BG_HOVER
    DANGER = ACCENT_RED
    DANGER_HOVER = "#FF6B80"
    STATUS_OK = ACCENT_EMERALD
    STATUS_WARN = ACCENT_AMBER
    STATUS_ERR = ACCENT_RED
    STATUS_INFO = ACCENT_BLUE

    FONT_FAMILY = "Segoe UI"
    FONT_BODY = (FONT_FAMILY, 11, "normal")
    FONT = FONT_BODY
    FONT_SMALL = (FONT_FAMILY, 10, "normal")
    FONT_TINY = (FONT_FAMILY, 9, "normal")
    FONT_PAGE_TITLE = (FONT_FAMILY, 26, "bold")
    FONT_TITLE = FONT_PAGE_TITLE
    FONT_SECTION_TITLE = (FONT_FAMILY, 15, "bold")
    FONT_SECTION = FONT_SECTION_TITLE
    FONT_CARD_TITLE = (FONT_FAMILY, 13, "bold")
    FONT_VALUE = (FONT_FAMILY, 28, "bold")
    FONT_KPI = (FONT_FAMILY, 28, "bold")
    FONT_BUTTON = (FONT_FAMILY, 11, "bold")
    FONT_TABLE = (FONT_FAMILY, 11, "normal")
    FONT_NAV = (FONT_FAMILY, 12, "normal")
    FONT_MONO = ("Cascadia Mono", 11, "normal")

    SIDEBAR_WIDTH = 220
    TITLEBAR_HEIGHT = 28
    TOPBAR_HEIGHT = 60
    STATUSBAR_HEIGHT = 42
    CONTROL_HEIGHT_SMALL = 29
    COMPACT_CONTROL_HEIGHT = 29
    CONTROL_HEIGHT = 34
    CONTROL_HEIGHT_LARGE = 36
    ROW_HEIGHT = 34
    # Centralized radii (rounded modern UI)
    RADIUS_XL = 12          # large panels, dropzones
    RADIUS_LARGE = 12
    RADIUS_MEDIUM = 10      # cards, menus, status bar
    RADIUS_SMALL = 8        # buttons, inputs, icon buttons
    RADIUS_CHIP = 7         # filters / tabs
    RADIUS_BADGE = 11       # status badges
    RADIUS_NAV = 9          # active sidebar item
    RADIUS = RADIUS_MEDIUM
    RADIUS_SM = RADIUS_SMALL
    SPACE_1 = 4
    SPACE_2 = 8
    SPACE_3 = 10
    SPACE_4 = 12
    SPACE_5 = 16
    PAD = SPACE_4
    PAGE_MARGIN = 16
    PAGE_PADX = 16
    PAGE_PADY = 10
    CARD_PADDING = 12
    SECTION_SPACING = 10
    CONTROL_SPACING = 7

    @classmethod
    def apply(cls, root: tk.Misc) -> None:
        root.configure(bg=cls.BG_ROOT)
        root.option_add("*Font", cls.FONT)
        root.option_add("*Label.Font", cls.FONT)
        root.option_add("*Button.Font", cls.FONT_BUTTON)
        root.option_add("*tearOff", False)

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT)
        style.configure("Root.TFrame", background=cls.BG_ROOT)
        style.configure("Surface.TFrame", background=cls.BG_SURFACE)
        style.configure("Card.TFrame", background=cls.BG_CARD)
        style.configure("Elevated.TFrame", background=cls.BG_ELEVATED)
        style.configure("Sidebar.TFrame", background=cls.BG_SIDEBAR)
        style.configure("Topbar.TFrame", background=cls.BG_TOPBAR)
        style.configure("Statusbar.TFrame", background=cls.BG_ROOT)
        style.configure("TPanedwindow", background=cls.BG_ROOT, sashwidth=5)
        style.configure("Sash", background=cls.BG_ROOT)

        style.configure("TLabel", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT)
        style.configure("Title.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_TITLE)
        style.configure("Muted.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT_SECONDARY, font=cls.FONT_SMALL)
        style.configure("CardMuted.TLabel", background=cls.BG_CARD, foreground=cls.TEXT_SECONDARY, font=cls.FONT_SMALL)
        style.configure("CardTitle.TLabel", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)
        style.configure("SectionTitle.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_SECTION)
        style.configure("StatValue.TLabel", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_VALUE)
        style.configure("Stat.TLabel", background=cls.BG_ROOT, foreground=cls.TEXT_SECONDARY, font=cls.FONT_SMALL)
        style.configure("CardStat.TLabel", background=cls.BG_CARD, foreground=cls.TEXT_SECONDARY, font=cls.FONT_SMALL)
        style.configure("Sidebar.TLabel", background=cls.BG_SIDEBAR, foreground=cls.TEXT, font=cls.FONT)
        style.configure("Topbar.TLabel", background=cls.BG_TOPBAR, foreground=cls.TEXT, font=cls.FONT)

        # Primary CTA = purple (matches references)
        cls._button(style, "Primary.TButton", cls.ACCENT_PURPLE, "#ffffff", cls.ACCENT_PURPLE_HOVER)
        cls._button(style, "Accent.TButton", cls.ACCENT_PURPLE, "#ffffff", cls.ACCENT_PURPLE_HOVER)
        cls._button(style, "Secondary.TButton", cls.SURFACE_2, cls.TEXT, cls.SURFACE_HOVER)
        cls._button(style, "Danger.TButton", "#3A1520", "#FFCCD2", "#4A1E2A")
        cls._button(style, "Success.TButton", cls.ACCENT_EMERALD, "#0A0E17", "#45EBA8")
        cls._button(style, "Ghost.TButton", cls.BG_CARD, cls.TEXT_SECONDARY, cls.BG_HOVER)

        style.configure(
            "Nav.TButton",
            background=cls.BG_SIDEBAR,
            foreground=cls.TEXT_SECONDARY,
            borderwidth=0,
            relief=tk.FLAT,
            padding=(14, 11),
            anchor="w",
            font=cls.FONT_NAV,
        )
        style.map("Nav.TButton", background=[("active", cls.BG_SURFACE)], foreground=[("active", cls.TEXT)])
        style.configure(
            "NavActive.TButton",
            background=cls.ACCENT_PURPLE_SOFT,
            foreground=cls.TEXT_PRIMARY,
            borderwidth=0,
            relief=tk.FLAT,
            padding=(14, 11),
            anchor="w",
            font=(cls.FONT_FAMILY, 12, "bold"),
        )
        style.map(
            "NavActive.TButton",
            background=[("active", "#2A2458")],
            foreground=[("active", cls.TEXT_PRIMARY)],
        )

        style.configure(
            "TCheckbutton",
            background=cls.BG_ROOT,
            foreground=cls.TEXT,
            indicatorcolor=cls.BG_INPUT,
            indicatormargin=8,
            padding=(6, 6),
            font=cls.FONT,
        )
        style.map(
            "TCheckbutton",
            background=[("active", cls.BG_ROOT)],
            foreground=[("disabled", cls.TEXT_MUTED)],
            indicatorcolor=[("selected", cls.ACCENT_PURPLE), ("active", cls.BORDER_ACTIVE)],
        )
        style.configure(
            "Card.TCheckbutton",
            background=cls.BG_CARD,
            foreground=cls.TEXT,
            indicatorcolor=cls.BG_INPUT,
            padding=(6, 6),
            font=cls.FONT,
        )
        style.map(
            "Card.TCheckbutton",
            background=[("active", cls.BG_CARD)],
            indicatorcolor=[("selected", cls.ACCENT_PURPLE), ("active", cls.BORDER_ACTIVE)],
        )

        style.configure(
            "Treeview",
            background=cls.BG_CARD,
            fieldbackground=cls.BG_CARD,
            foreground=cls.TEXT_BODY,
            borderwidth=0,
            relief=tk.FLAT,
            rowheight=cls.ROW_HEIGHT,
            font=cls.FONT_TABLE,
        )
        style.map(
            "Treeview",
            background=[("selected", cls.ACCENT_PURPLE_SOFT)],
            foreground=[("selected", cls.TEXT_PRIMARY)],
        )
        style.configure(
            "Treeview.Heading",
            background=cls.BG_HEADER,
            foreground=cls.TEXT_SECONDARY,
            borderwidth=0,
            relief=tk.FLAT,
            padding=(10, 6),
            font=(cls.FONT_FAMILY, 10, "bold"),
        )
        style.map("Treeview.Heading", background=[("active", cls.BG_HOVER)], foreground=[("active", cls.TEXT)])

        style.configure("TNotebook", background=cls.BG_ROOT, borderwidth=0, tabmargins=0)
        style.configure(
            "TNotebook.Tab",
            background=cls.BG_SURFACE,
            foreground=cls.TEXT_SECONDARY,
            borderwidth=0,
            padding=(16, 10),
            font=(cls.FONT_FAMILY, 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", cls.BG_CARD), ("active", cls.BG_HOVER)],
            foreground=[("selected", cls.TEXT), ("active", cls.TEXT)],
        )
        style.configure(
            "Purple.TNotebook.Tab",
            background=cls.BG_SURFACE,
            foreground=cls.TEXT_SECONDARY,
            padding=(14, 9),
            font=(cls.FONT_FAMILY, 10, "bold"),
        )
        style.map(
            "Purple.TNotebook.Tab",
            background=[("selected", cls.BG_CARD), ("active", cls.BG_HOVER)],
            foreground=[("selected", cls.ACCENT_PURPLE), ("active", cls.TEXT)],
        )

        style.configure(
            "TCombobox",
            fieldbackground=cls.BG_INPUT,
            background=cls.BG_INPUT,
            foreground=cls.TEXT,
            bordercolor=cls.BORDER,
            lightcolor=cls.BORDER,
            darkcolor=cls.BORDER,
            arrowsize=14,
            padding=7,
            font=cls.FONT,
        )
        style.map("TCombobox", fieldbackground=[("readonly", cls.BG_INPUT)], foreground=[("readonly", cls.TEXT)])
        style.configure("TLabelframe", background=cls.BG_ROOT, foreground=cls.TEXT, bordercolor=cls.BORDER)
        style.configure("TLabelframe.Label", background=cls.BG_ROOT, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)
        style.configure("Card.TLabelframe", background=cls.BG_CARD, foreground=cls.TEXT, bordercolor=cls.BORDER)
        style.configure("Card.TLabelframe.Label", background=cls.BG_CARD, foreground=cls.TEXT, font=cls.FONT_CARD_TITLE)

        style.configure(
            "Horizontal.TProgressbar",
            background=cls.ACCENT_PURPLE,
            troughcolor=cls.BG_INPUT,
            borderwidth=0,
            lightcolor=cls.ACCENT_PURPLE,
            darkcolor=cls.ACCENT_PURPLE,
        )
        style.configure(
            "Teal.Horizontal.TProgressbar",
            background=cls.ACCENT_PURPLE,
            troughcolor=cls.BG_INPUT,
            borderwidth=0,
            lightcolor=cls.ACCENT_PURPLE,
            darkcolor=cls.ACCENT_PURPLE,
        )
        for orient in (
            "Vertical.TScrollbar",
            "Horizontal.TScrollbar",
            "Dark.Vertical.TScrollbar",
            "Dark.Horizontal.TScrollbar",
        ):
            style.configure(
                orient,
                background="#151C2C",
                troughcolor=cls.BG_CARD,
                bordercolor=cls.BG_CARD,
                lightcolor="#151C2C",
                darkcolor="#151C2C",
                arrowcolor=cls.BG_CARD,
                relief=tk.FLAT,
                borderwidth=0,
                arrowsize=0,
                width=7,
            )
            style.map(
                orient,
                background=[("active", "#1E2740"), ("pressed", "#263150")],
                arrowcolor=[("active", cls.BG_CARD)],
            )

    @classmethod
    def _button(cls, style: ttk.Style, name: str, bg: str, fg: str, hover: str) -> None:
        # Rounded look on Windows comes from layout + padding (~34px height, radius ≈8 via theme).
        bordered = name in {"Secondary.TButton", "Ghost.TButton", "Danger.TButton"}
        style.configure(
            name,
            background=bg,
            foreground=fg,
            borderwidth=1 if bordered else 0,
            relief=tk.FLAT,
            padding=(15, 7),
            font=cls.FONT_BUTTON,
            focusthickness=0,
            focuscolor=bg,
        )
        if bordered:
            style.configure(
                name,
                bordercolor=cls.BORDER if name != "Danger.TButton" else "#5A2430",
                lightcolor=bg,
                darkcolor=bg,
            )
        style.map(
            name,
            background=[("active", hover), ("pressed", hover), ("disabled", cls.BG_ELEVATED)],
            foreground=[("disabled", cls.TEXT_MUTED)],
            bordercolor=[("active", cls.BORDER_LIGHT), ("pressed", cls.BORDER_LIGHT)],
            lightcolor=[("active", hover), ("pressed", hover)],
            darkcolor=[("active", hover), ("pressed", hover)],
        )

    @classmethod
    def card_frame(
        cls,
        parent: tk.Misc,
        *,
        elevated: bool = False,
        radius: int | None = None,
        shrink: bool = False,
        **kwargs,
    ) -> tk.Frame:
        """Rounded card. Returns content body; geometry managers target the outer shell."""
        padx = int(kwargs.pop("padx", cls.CARD_PADDING))
        pady = int(kwargs.pop("pady", cls.CARD_PADDING))
        kwargs.pop("highlightthickness", None)
        kwargs.pop("highlightbackground", None)
        kwargs.pop("bg", None)
        kwargs.pop("background", None)
        shell = RoundedCard(
            parent,
            radius=cls.RADIUS_MEDIUM if radius is None else radius,
            elevated=elevated,
            padx=padx,
            pady=pady,
            border=cls.BORDER_LIGHT if elevated else cls.BORDER,
            shrink=shrink,
        )
        return _proxy_card_body(shell)

    @classmethod
    def card_shell(cls, widget: tk.Misc) -> tk.Misc:
        """Outer RoundedCard shell for Panedwindow.add (body proxy is not a direct child)."""
        return getattr(widget, "_rounded_shell", widget)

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
            # Soft corner feel via padding; true radius needs Canvas (used for cards).
        }
        options.update(kwargs)
        entry = tk.Entry(parent, **options)
        try:
            from ui.clipboard import bind_entry

            state = str(options.get("state") or entry.cget("state") or "normal")
            bind_entry(entry, readonly=state == "disabled")
        except Exception:
            pass
        return entry

    @classmethod
    def text_widget(cls, parent: tk.Misc, **kwargs) -> tk.Text:
        options = {
            "bg": cls.BG_INPUT,
            "fg": cls.TEXT_BODY,
            "insertbackground": cls.TEXT,
            "selectbackground": cls.ACCENT_PURPLE_SOFT,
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
        text = tk.Text(parent, **options)
        try:
            from ui.clipboard import bind_text

            state = str(options.get("state") or "normal")
            bind_text(text, readonly=state in {"disabled"})
        except Exception:
            pass
        return text


def _proxy_card_body(shell: "RoundedCard") -> tk.Frame:
    """Return card body whose grid/pack/place/configure(width) target the outer shell."""
    body = shell.body
    body._rounded_shell = shell  # type: ignore[attr-defined]

    def _grid(*args, **kwargs):
        return shell.grid(*args, **kwargs)

    def _pack(*args, **kwargs):
        return shell.pack(*args, **kwargs)

    def _place(*args, **kwargs):
        return shell.place(*args, **kwargs)

    def _grid_forget():
        return shell.grid_forget()

    def _pack_forget():
        return shell.pack_forget()

    def _place_forget():
        return shell.place_forget()

    def _configure(*args, **kwargs):
        geometry = {}
        rest = {}
        for key, value in kwargs.items():
            if key in {"width", "height"}:
                geometry[key] = value
            else:
                rest[key] = value
        if geometry:
            shell.configure(**geometry)
        if args or rest:
            return tk.Frame.configure(body, *args, **rest)
        return None

    def _cget(key):
        if key in {"width", "height"}:
            return shell.cget(key)
        return tk.Frame.cget(body, key)

    def _grid_propagate(flag):
        shell.grid_propagate(flag)
        return tk.Frame.grid_propagate(body, flag)

    def _pack_propagate(flag):
        shell.pack_propagate(flag)
        return tk.Frame.pack_propagate(body, flag)

    def _winfo_exists():
        return shell.winfo_exists()

    body.grid = _grid  # type: ignore[method-assign]
    body.pack = _pack  # type: ignore[method-assign]
    body.place = _place  # type: ignore[method-assign]
    body.grid_forget = _grid_forget  # type: ignore[method-assign]
    body.pack_forget = _pack_forget  # type: ignore[method-assign]
    body.place_forget = _place_forget  # type: ignore[method-assign]
    body.configure = _configure  # type: ignore[method-assign]
    body.config = _configure  # type: ignore[method-assign]
    body.cget = _cget  # type: ignore[method-assign]
    body.grid_propagate = _grid_propagate  # type: ignore[method-assign]
    body.pack_propagate = _pack_propagate  # type: ignore[method-assign]
    return body


class RoundedCard(tk.Frame):
    """Card with a Canvas-drawn rounded background for softer edges."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        radius: int | None = None,
        bg: str | None = None,
        border: str | None = None,
        padx: int = 14,
        pady: int = 14,
        elevated: bool = False,
        accent: str | None = None,
        hoverable: bool = False,
        shrink: bool = False,
    ) -> None:
        host_bg = StyleManager.BG_ROOT
        try:
            if hasattr(parent, "cget"):
                try:
                    host_bg = parent.cget("bg")
                except tk.TclError:
                    # ttk widgets use style, not -bg
                    host_bg = StyleManager.BG_ROOT
            if str(host_bg).startswith("System"):
                host_bg = StyleManager.BG_ROOT
        except Exception:
            host_bg = StyleManager.BG_ROOT
        super().__init__(parent, bg=host_bg)
        self._radius = radius if radius is not None else StyleManager.RADIUS_LARGE
        self._fill = bg or (StyleManager.BG_CARD_ELEVATED if elevated else StyleManager.BG_CARD)
        self._border = border or StyleManager.BORDER_SOFT
        self._border_default = self._border
        self._accent = accent
        self._shrink = shrink
        self._padx = padx
        self._pady = pady
        self._canvas = tk.Canvas(self, bg=host_bg, highlightthickness=0, bd=0)
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self.body = tk.Frame(self._canvas, bg=self._fill)
        self._window = self._canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.configure(padx=padx, pady=pady)
        self.bind("<Configure>", self._redraw)
        self._canvas.bind("<Configure>", self._redraw)
        self.body.bind("<Configure>", self._on_body_configure)
        if hoverable:
            self.bind("<Enter>", lambda _e: self.set_border(StyleManager.BORDER_ACTIVE))
            self.bind("<Leave>", lambda _e: self.set_border(self._border_default))

    def set_border(self, color: str) -> None:
        self._border = color
        self._redraw()

    def set_selected(self, selected: bool) -> None:
        self._border = StyleManager.ACCENT_PURPLE if selected else self._border_default
        self._redraw()

    def _inset(self) -> int:
        return max(3, min(max(self._radius - 2, 3), 8))

    def _on_body_configure(self, _event=None) -> None:
        if not self._shrink:
            return
        inset = self._inset()
        req_h = max(self.body.winfo_reqheight() + inset * 2, 36)
        # Shrink-wrap height so toolbars don't become tall empty voids.
        if abs(self.winfo_reqheight() - req_h) > 1 or abs(int(self.cget("height") or 0) - req_h) > 1:
            self.configure(height=req_h)
            try:
                self.grid_propagate(False)
                self.pack_propagate(False)
            except tk.TclError:
                pass
        self._redraw()

    def _redraw(self, _event=None) -> None:
        w = max(self.winfo_width(), 2)
        h = max(self.winfo_height(), 2)
        self._canvas.configure(width=w, height=h)
        self._canvas.delete("shape")
        r = min(self._radius, w // 2, h // 2)
        self._round_rect(1, 1, w - 2, h - 2, r, fill=self._border, tag="shape")
        self._round_rect(2, 2, w - 3, h - 3, max(1, r - 1), fill=self._fill, tag="shape")
        if self._accent:
            self._canvas.create_rectangle(6, 8, 9, h - 8, fill=self._accent, outline="", tags="shape")
        inset = self._inset()
        self._canvas.coords(self._window, inset, inset)
        body_w = max(1, w - 2 * inset)
        if self._shrink:
            # Width follows card; height follows content (no vertical stretch void).
            self._canvas.itemconfigure(self._window, width=body_w)
        else:
            self._canvas.itemconfigure(self._window, width=body_w, height=max(1, h - 2 * inset))
        self._canvas.tag_lower("shape")

    def _round_rect(self, x1: int, y1: int, x2: int, y2: int, r: int, *, fill: str, tag: str) -> None:
        points = [
            x1 + r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1,
        ]
        self._canvas.create_polygon(points, smooth=True, fill=fill, outline="", tags=tag)


class SoftButton(tk.Canvas):
    """Canvas button with real border-radius (ttk cannot round on Windows)."""

    _STYLES = {
        "Primary.TButton": ("accent", StyleManager.ACCENT_PURPLE, "#ffffff", StyleManager.ACCENT_PURPLE_HOVER, None),
        "Accent.TButton": ("accent", StyleManager.ACCENT_PURPLE, "#ffffff", StyleManager.ACCENT_PURPLE_HOVER, None),
        "Secondary.TButton": ("secondary", StyleManager.SURFACE_2, StyleManager.TEXT, StyleManager.SURFACE_HOVER, StyleManager.BORDER),
        "Ghost.TButton": ("ghost", StyleManager.BG_CARD, StyleManager.TEXT_SECONDARY, StyleManager.BG_HOVER, StyleManager.BORDER),
        "Danger.TButton": ("danger", "#3A1520", "#FFCCD2", "#4A1E2A", "#5A2430"),
        "Success.TButton": ("success", StyleManager.ACCENT_EMERALD, "#0A0E17", "#45EBA8", None),
    }

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        command=None,
        *,
        style: str = "Secondary.TButton",
        width: int | None = None,
        state: str = "normal",
        **_kwargs,
    ) -> None:
        host_bg = StyleManager.BG_ROOT
        try:
            host_bg = parent.cget("bg")
        except Exception:
            pass
        try:
            if str(host_bg).startswith("System"):
                host_bg = StyleManager.BG_ROOT
        except Exception:
            host_bg = StyleManager.BG_ROOT
        super().__init__(parent, highlightthickness=0, bd=0, bg=host_bg, cursor="hand2", height=StyleManager.CONTROL_HEIGHT)
        self._command = command
        self._text = text
        self._style = style
        self._state = str(state or "normal")
        self._width_chars = width
        self._radius = StyleManager.RADIUS_SMALL
        self._hover = False
        self._text_id = None
        self._apply_style_colors()
        self.bind("<Configure>", self._redraw)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._measure()

    def _apply_style_colors(self) -> None:
        _key, bg, fg, hover, border = self._STYLES.get(self._style, self._STYLES["Secondary.TButton"])
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover
        self._border = border

    def _measure(self) -> None:
        pad_x = 15
        if self._width_chars:
            w = max(StyleManager.CONTROL_HEIGHT + 8, int(self._width_chars) * 9 + pad_x * 2)
        else:
            tmp = self.create_text(0, 0, text=self._text or " ", font=StyleManager.FONT_BUTTON, anchor="nw")
            bbox = self.bbox(tmp) or (0, 0, 40, 12)
            self.delete(tmp)
            w = max(72, (bbox[2] - bbox[0]) + pad_x * 2)
        tk.Canvas.configure(self, width=w, height=StyleManager.CONTROL_HEIGHT)
        self._redraw()

    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        if cnf:
            kwargs = {**(cnf if isinstance(cnf, dict) else {}), **kwargs}
        rest = {}
        remasure = False
        for key, value in kwargs.items():
            if key == "text":
                self._text = str(value)
                remasure = True
            elif key == "command":
                self._command = value
            elif key == "style":
                self._style = str(value)
                self._apply_style_colors()
                remasure = True
            elif key == "state":
                self._state = str(value)
                remasure = True
            elif key == "width" and not isinstance(value, str):
                # character-width like ttk.Button
                self._width_chars = value
                remasure = True
            else:
                rest[key] = value
        if remasure:
            self._measure()
        if rest:
            return tk.Canvas.configure(self, **rest)
        return None

    config = configure  # type: ignore[assignment]

    def cget(self, key):  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "style":
            return self._style
        if key == "state":
            return self._state
        return super().cget(key)

    def _on_enter(self, _e=None) -> None:
        if self._state == "disabled":
            return
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._redraw()

    def _on_click(self, _e=None) -> None:
        if self._state == "disabled":
            return
        self._redraw(pressed=True)

    def _on_release(self, _e=None) -> None:
        if self._state == "disabled":
            return
        self._redraw()
        if self._command:
            self._command()

    def _round_poly(self, x1, y1, x2, y2, r, fill) -> None:
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.create_polygon(points, smooth=True, fill=fill, outline="")

    def _redraw(self, _e=None, pressed: bool = False) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(float(self.cget("width") or 72)))
        try:
            h = max(28, int(float(self.cget("height") or StyleManager.CONTROL_HEIGHT)))
        except Exception:
            h = StyleManager.CONTROL_HEIGHT
        r = min(self._radius, w // 2, h // 2)
        if self._state == "disabled":
            fill, fg = StyleManager.BG_ELEVATED, StyleManager.TEXT_MUTED
            border = StyleManager.BORDER
        else:
            fill = self._hover_bg if (self._hover or pressed) else self._bg
            fg = self._fg
            border = self._border
        if border:
            self._round_poly(0, 0, w - 1, h - 1, r, border)
            self._round_poly(1, 1, w - 2, h - 2, max(1, r - 1), fill)
        else:
            self._round_poly(0, 0, w - 1, h - 1, r, fill)
        self.create_text(w // 2, h // 2, text=self._text, fill=fg, font=StyleManager.FONT_BUTTON)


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

            body = tk.Frame(toast, bg=StyleManager.BG_CARD_ELEVATED, padx=14, pady=11)
            body.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)
            tk.Label(body, text="●", bg=StyleManager.BG_CARD_ELEVATED, fg=cls.COLORS.get(kind, cls.COLORS["info"])).pack(
                side=tk.LEFT, padx=(0, 9)
            )
            tk.Label(
                body,
                text=str(message),
                bg=StyleManager.BG_CARD_ELEVATED,
                fg=StyleManager.TEXT,
                font=StyleManager.FONT,
                justify=tk.LEFT,
                wraplength=420,
            ).pack(side=tk.LEFT)

            toast.update_idletasks()
            host = parent.winfo_toplevel()
            x = host.winfo_rootx() + host.winfo_width() - toast.winfo_reqwidth() - 24
            y = host.winfo_rooty() + host.winfo_height() - toast.winfo_reqheight() - 48
            toast.geometry(f"+{max(0, x)}+{max(0, y)}")
            toast.after(max(700, duration), toast.destroy)
            toast.bind("<Button-1>", lambda _event: toast.destroy())
        except tk.TclError:
            return
