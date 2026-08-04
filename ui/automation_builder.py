from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .components import FilterChip, SegmentedTabs, ToggleCheckbox, status_kind_from_text
from .components.controls import DarkScrollbar
from .icons import IconStore
from .theme import SoftButton, StyleManager


class NotebookController:
    """Compatibility wrapper around SegmentedTabs."""

    def __init__(self, tabs: SegmentedTabs) -> None:
        self.tabs = tabs
        self.notebook = tabs  # legacy alias

    def select_by_index(self, index: int) -> None:
        self.tabs.select_by_index(index)


class ScrollPage(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.canvas = tk.Canvas(self, bg=StyleManager.BG_ROOT, highlightthickness=0, bd=0)
        bar = DarkScrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, style="Root.TFrame", padding=(12, 12, 14, 16))
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self._bind_wheel(self.canvas)
        self._bind_wheel(self.body)
        self.bind("<Enter>", self._activate_wheel)
        self.bind("<Leave>", self._deactivate_wheel)
        self.canvas.bind("<Enter>", self._activate_wheel)
        self.body.bind("<Enter>", self._activate_wheel)

    def _on_body_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _bind_wheel(self, widget: tk.Misc) -> None:
        widget.bind("<MouseWheel>", self._wheel, add=True)
        widget.bind("<Button-4>", self._wheel_up, add=True)
        widget.bind("<Button-5>", self._wheel_down, add=True)

    def _activate_wheel(self, _event=None) -> None:
        self.bind_all("<MouseWheel>", self._wheel)
        self.bind_all("<Button-4>", self._wheel_up)
        self.bind_all("<Button-5>", self._wheel_down)

    def _deactivate_wheel(self, _event=None) -> None:
        # Leave fires when entering children; defer and only unbind if pointer left the page.
        self.after(10, self._maybe_unbind_wheel)

    def _maybe_unbind_wheel(self) -> None:
        if self._pointer_inside():
            return
        try:
            self.unbind_all("<MouseWheel>")
            self.unbind_all("<Button-4>")
            self.unbind_all("<Button-5>")
        except tk.TclError:
            pass

    def _wheel(self, event: tk.Event) -> str | None:
        if not self._pointer_inside():
            return None
        delta = getattr(event, "delta", 0) or 0
        if delta:
            self.canvas.yview_scroll(int(-1 if delta > 0 else 1) if abs(delta) < 120 else int(-delta / 120), "units")
            return "break"
        return None

    def _wheel_up(self, _event: tk.Event) -> str | None:
        if not self._pointer_inside():
            return None
        self.canvas.yview_scroll(-1, "units")
        return "break"

    def _wheel_down(self, _event: tk.Event) -> str | None:
        if not self._pointer_inside():
            return None
        self.canvas.yview_scroll(1, "units")
        return "break"

    def _pointer_inside(self) -> bool:
        try:
            x = self.winfo_pointerx()
            y = self.winfo_pointery()
            left = self.winfo_rootx()
            top = self.winfo_rooty()
            return left <= x <= left + self.winfo_width() and top <= y <= top + self.winfo_height()
        except tk.TclError:
            return False


class LogConsole(ttk.Frame):
    def __init__(self, parent: tk.Misc, *, on_stop=None) -> None:
        super().__init__(parent, style="Root.TFrame", padding=12)
        self._on_stop = on_stop
        self.stop_button: ttk.Button | None = None
        toolbar = ttk.Frame(self, style="Root.TFrame")
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(toolbar, text="Журнал выполнения", style="SectionTitle.TLabel").pack(side=tk.LEFT)
        SoftButton(toolbar, text="Очистить", style="Secondary.TButton", command=self.clear).pack(side=tk.RIGHT)
        SoftButton(toolbar, text="Копировать", style="Secondary.TButton", command=self.copy).pack(side=tk.RIGHT, padx=(0, 8))
        if on_stop is not None:
            self.stop_button = SoftButton(toolbar, text="Остановить", style="Danger.TButton", command=on_stop, state="disabled")
            self.stop_button.pack(side=tk.RIGHT, padx=(0, 8))
        frame = ttk.Frame(self, style="Root.TFrame")
        frame.pack(fill=tk.BOTH, expand=True)
        self.text = StyleManager.text_widget(frame, wrap=tk.WORD, font=StyleManager.FONT_MONO)
        bar = DarkScrollbar(frame, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        for tag, color in (
            ("INFO", "#6B8FA3"),  # muted blue — do not flood the viewer
            ("SUCCESS", StyleManager.ACCENT_EMERALD),
            ("WARN", StyleManager.ACCENT_AMBER),
            ("ERROR", StyleManager.ACCENT_RED),
        ):
            self.text.tag_configure(tag, foreground=color)
        self.text.insert("1.0", "Здесь появится журнал запуска. Первый запуск выполняйте в режиме Dry-run.\n")

    def append(self, value: str) -> None:
        tag = None
        upper = value.upper()
        for name in ("ERROR", "WARN", "SUCCESS", "INFO"):
            if name in upper:
                tag = name
                break
        if tag:
            self.text.insert(tk.END, value, tag)
        else:
            self.text.insert(tk.END, value)
        self.text.see(tk.END)
        self.text.update_idletasks()

    def clear(self) -> None:
        self.text.delete("1.0", tk.END)

    def copy(self) -> None:
        value = self.text.get("1.0", "end-1c")
        if not value.strip():
            return
        # Prefer app clipboard helper when available (stable paste into other apps on Windows).
        root = self.winfo_toplevel()
        writer = getattr(root, "_write_clipboard", None)
        if callable(writer):
            writer(value, self.text)
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
            self.update_idletasks()
        except tk.TclError:
            pass


def _mode_card(parent: tk.Misc, title: str, subtitle: str, *, selected: bool, kind: str, icon_photo, command) -> tk.Frame:
    if selected and kind == "dry":
        border, bg = StyleManager.ACCENT_PURPLE, "#1A1533"
    elif selected:
        border, bg = StyleManager.ACCENT_TEAL, StyleManager.ACCENT_TEAL_SOFT
    else:
        border, bg = StyleManager.BORDER_SOFT, StyleManager.SURFACE_2
    card = tk.Frame(parent, bg=bg, highlightthickness=2 if selected else 1, highlightbackground=border, cursor="hand2", padx=14, pady=12)
    head = tk.Frame(card, bg=bg)
    head.pack(fill=tk.X)
    if icon_photo is not None:
        lbl = tk.Label(head, image=icon_photo, bg=bg)
        lbl.image = icon_photo  # type: ignore[attr-defined]
        lbl.pack(side=tk.LEFT, padx=(0, 10))
    tk.Label(head, text=title, bg=bg, fg=StyleManager.TEXT, font=("Segoe UI", 12, "bold"), anchor="w").pack(side=tk.LEFT)
    if selected:
        tk.Label(head, text="✓", bg=bg, fg=border, font=("Segoe UI", 11, "bold")).pack(side=tk.RIGHT)
    tk.Label(card, text=subtitle, bg=bg, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, wraplength=220, justify=tk.LEFT, anchor="w").pack(fill=tk.X, pady=(6, 0))
    for widget in (card, *card.winfo_children()):
        widget.bind("<Button-1>", lambda _e: command())
        for child in getattr(widget, "winfo_children", lambda: [])():
            child.bind("<Button-1>", lambda _e: command())
    return card


def _file_size_label(path: str) -> str:
    try:
        size = Path(path).stat().st_size
    except OSError:
        return "—"
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size / (1024 * 1024):.1f} МБ"


def _file_card(
    parent: tk.Misc,
    icons: IconStore,
    *,
    icon_name: str,
    title: str,
    meta: str,
    status: str,
    ok: bool,
    color: str,
    on_replace=None,
    on_remove=None,
    secondary_action: str | None = None,
) -> None:
    card = tk.Frame(parent, bg=StyleManager.SURFACE_2, highlightthickness=1, highlightbackground=StyleManager.BORDER_SOFT, padx=10, pady=9)
    card.pack(fill=tk.X, pady=4)
    top = tk.Frame(card, bg=StyleManager.SURFACE_2)
    top.pack(fill=tk.X)
    photo = icons.get(icon_name, size=18, color=color)
    icon_lbl = tk.Label(top, image=photo, bg=StyleManager.SURFACE_2)
    icon_lbl.image = photo  # type: ignore[attr-defined]
    icon_lbl.pack(side=tk.LEFT, padx=(0, 8))
    text = tk.Frame(top, bg=StyleManager.SURFACE_2)
    text.pack(side=tk.LEFT, fill=tk.X, expand=True)
    tk.Label(text, text=title, bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT, font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X)
    tk.Label(text, text=meta, bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, anchor="w").pack(fill=tk.X)
    if on_remove:
        close = tk.Label(top, text="×", bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT_MUTED, font=("Segoe UI", 12), cursor="hand2")
        close.pack(side=tk.RIGHT)
        close.bind("<Button-1>", lambda _e: on_remove())
    status_row = tk.Frame(card, bg=StyleManager.SURFACE_2)
    status_row.pack(fill=tk.X, pady=(6, 0))
    status_fg = StyleManager.ACCENT_EMERALD if ok else StyleManager.ACCENT_AMBER
    tk.Label(status_row, text=status, bg=StyleManager.SURFACE_2, fg=status_fg, font=StyleManager.FONT_TINY, anchor="w").pack(side=tk.LEFT)
    actions = tk.Frame(card, bg=StyleManager.SURFACE_2)
    actions.pack(fill=tk.X, pady=(4, 0))
    if secondary_action and on_replace:
        SoftButton(actions, text=secondary_action, style="Ghost.TButton", command=on_replace).pack(side=tk.LEFT)
        SoftButton(actions, text="Заменить", style="Ghost.TButton", command=on_replace).pack(side=tk.LEFT, padx=(4, 0))
    elif on_replace:
        SoftButton(actions, text="Заменить", style="Ghost.TButton", command=on_replace).pack(side=tk.LEFT)


def build_automation_ui(owner, win: tk.Misc, selected, parsed_ids: tuple[str, str] | None) -> None:
    """Build three-column automation UI matching design/automation.png."""
    for child in win.winfo_children():
        child.destroy()

    icons = getattr(owner, "_icons", None) or IconStore()
    owner._icons = icons

    root = ttk.Frame(win, style="Root.TFrame", padding=(4, 0))
    root.pack(fill=tk.BOTH, expand=True)
    root.columnconfigure(0, weight=0, minsize=280)
    root.columnconfigure(1, weight=3)
    root.columnconfigure(2, weight=0, minsize=260)
    root.rowconfigure(0, weight=1)

    # ── Left: profiles ──────────────────────────────────────────────
    left = StyleManager.card_frame(root, padx=12, pady=12)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
    left.grid_propagate(False)
    left.configure(width=300)
    left.columnconfigure(0, weight=1)
    left.rowconfigure(3, weight=1)

    tk.Label(left, text="Профили и консоли", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, sticky="w")

    search_row = tk.Frame(left, bg=StyleManager.BG_CARD)
    search_row.grid(row=1, column=0, sticky="ew", pady=(10, 8))
    search_row.columnconfigure(0, weight=1)
    search_var = tk.StringVar(value="")
    search_entry = StyleManager.entry_widget(search_row, textvariable=search_var)
    search_entry.grid(row=0, column=0, sticky="ew", ipady=5)
    SoftButton(search_row, text="Фильтры", style="Secondary.TButton").grid(row=0, column=1, padx=(8, 0))

    filter_row = tk.Frame(left, bg=StyleManager.BG_CARD)
    filter_row.grid(row=2, column=0, sticky="ew", pady=(0, 8))
    profile_filter = tk.StringVar(value="all")
    chips: dict[str, FilterChip] = {}

    def set_profile_filter(key: str) -> None:
        profile_filter.set(key)
        for k, chip in chips.items():
            chip.set_active(k == key)
        refresh_targets()

    for key, label, color in (
        ("all", "Все", StyleManager.ACCENT_TEAL),
        ("publication", "В публикацию", StyleManager.ACCENT_PURPLE),
        ("inactive", "Неактивные", StyleManager.TEXT_MUTED),
    ):
        chip = FilterChip(filter_row, label, active=key == "all", color=color, command=lambda k=key: set_profile_filter(k))
        chip.pack(side=tk.LEFT, padx=(0, 6))
        chips[key] = chip

    list_wrap = tk.Frame(left, bg=StyleManager.BG_CARD)
    list_wrap.grid(row=3, column=0, sticky="nsew")
    list_wrap.rowconfigure(0, weight=1)
    list_wrap.columnconfigure(0, weight=1)
    profile_canvas = tk.Canvas(list_wrap, bg=StyleManager.BG_CARD, highlightthickness=0, bd=0)
    profile_scroll = DarkScrollbar(list_wrap, orient=tk.VERTICAL, command=profile_canvas.yview)
    profile_canvas.configure(yscrollcommand=profile_scroll.set)
    profile_canvas.grid(row=0, column=0, sticky="nsew")
    profile_scroll.grid(row=0, column=1, sticky="ns")
    profile_list = tk.Frame(profile_canvas, bg=StyleManager.BG_CARD)
    profile_window = profile_canvas.create_window((0, 0), window=profile_list, anchor="nw")
    profile_list.bind("<Configure>", lambda _e: profile_canvas.configure(scrollregion=profile_canvas.bbox("all")))
    profile_canvas.bind("<Configure>", lambda e: profile_canvas.itemconfigure(profile_window, width=e.width))

    def _profile_wheel(event: tk.Event) -> str:
        delta = int(-event.delta / 120) if getattr(event, "delta", 0) else 0
        if delta:
            profile_canvas.yview_scroll(delta, "units")
        return "break"

    profile_canvas.bind("<MouseWheel>", _profile_wheel, add=True)
    profile_list.bind("<MouseWheel>", _profile_wheel, add=True)
    profile_canvas.bind("<Button-4>", lambda _e: profile_canvas.yview_scroll(-1, "units"), add=True)
    profile_canvas.bind("<Button-5>", lambda _e: profile_canvas.yview_scroll(1, "units"), add=True)

    detail = StyleManager.card_frame(left, padx=10, pady=10)
    detail.grid(row=4, column=0, sticky="ew", pady=(10, 0))
    detail_title = tk.Label(detail, text="Профиль не выбран", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=("Segoe UI", 11, "bold"), anchor="w")
    detail_title.pack(fill=tk.X)
    detail_status = tk.Label(detail, text="—", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, anchor="w")
    detail_status.pack(fill=tk.X, pady=(2, 6))
    detail_meta = tk.Label(detail, text="", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, justify=tk.LEFT, anchor="w")
    detail_meta.pack(fill=tk.X)
    SoftButton(detail, text="Открыть в Play Console", style="Secondary.TButton", command=owner._automation_open_console_url).pack(fill=tk.X, pady=(8, 0))

    # ── Center: tabs + sticky launch footer ─────────────────────────
    center = ttk.Frame(root, style="Root.TFrame")
    center.grid(row=0, column=1, sticky="nsew")
    center.rowconfigure(0, weight=1)
    center.columnconfigure(0, weight=1)

    tabs = SegmentedTabs(center, stepper=True, bg=StyleManager.BG_ROOT)
    tabs.grid(row=0, column=0, sticky="nsew")
    overview = ScrollPage(tabs.body)
    policies = ScrollPage(tabs.body)
    listing = ScrollPage(tabs.body)
    release = ScrollPage(tabs.body)
    logs = LogConsole(tabs.body, on_stop=owner._automation_stop_from_ui)
    tabs.add("overview", "Подключение", overview, step=1)
    tabs.add("policies", "Контент и политики", policies, step=2)
    tabs.add("listing", "Store listing", listing, step=3)
    tabs.add("release", "AAB / релиз", release, step=4)
    tabs.add("logs", "Логи", logs, step=5)
    owner._automation_tabs = NotebookController(tabs)
    owner._automation_log_console = logs
    owner._automation_log_text = logs.text
    try:
        owner._bind_clipboard_text(logs.text, readonly=True)
    except Exception:
        pass
    owner._automation_stop_buttons = []
    if logs.stop_button is not None:
        owner._automation_stop_buttons.append(logs.stop_button)
    owner._automation_vars = {}

    launch = tk.Frame(center, bg=StyleManager.SURFACE_3, highlightthickness=1, highlightbackground=StyleManager.BORDER_NORMAL, padx=14, pady=10)
    launch.grid(row=1, column=0, sticky="ew", pady=(8, 0))
    tk.Label(launch, text="Панель запуска", bg=StyleManager.SURFACE_3, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, anchor="w").pack(fill=tk.X)
    queue_row = tk.Frame(launch, bg=StyleManager.SURFACE_3)
    queue_row.pack(fill=tk.X, pady=(4, 0))
    owner._automation_queue_label = tk.Label(
        queue_row,
        text="Очередь пуста — отметьте профили слева или добавьте выбранные с Консолей",
        bg=StyleManager.SURFACE_3,
        fg=StyleManager.TEXT_SECONDARY,
        font=StyleManager.FONT_TINY,
        anchor="w",
    )
    owner._automation_queue_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
    SoftButton(queue_row, text="Из Консолей", style="Ghost.TButton", command=owner._automation_queue_add_checked).pack(side=tk.RIGHT, padx=(6, 0))
    SoftButton(queue_row, text="Очистить", style="Ghost.TButton", command=owner._automation_queue_clear).pack(side=tk.RIGHT)
    workflow = tk.Label(
        launch,
        text="1) Открыть профиль → 2) войти в Google и открыть приложение в Console → 3) Заполнить (ID подтянутся сами)",
        bg=StyleManager.SURFACE_3,
        fg=StyleManager.TEXT_MUTED,
        font=StyleManager.FONT_TINY,
        anchor="w",
        justify=tk.LEFT,
    )
    workflow.pack(fill=tk.X, pady=(6, 0))
    btn_row = tk.Frame(launch, bg=StyleManager.SURFACE_3)
    btn_row.pack(fill=tk.X, pady=(6, 0))
    SoftButton(
        btn_row,
        text="Открыть профиль",
        style="Secondary.TButton",
        command=owner._automation_open_profile_now,
    ).pack(side=tk.LEFT, padx=(0, 8))
    owner._automation_start_button = SoftButton(
        btn_row,
        text="Запустить",
        style="Accent.TButton",
        command=owner._automation_start_from_ui,
    )
    owner._automation_start_button.pack(side=tk.LEFT, padx=(0, 8))
    stop_button = SoftButton(btn_row, text="Остановить", style="Danger.TButton", command=owner._automation_stop_from_ui, state="disabled")
    stop_button.pack(side=tk.LEFT, padx=(0, 8))
    owner._automation_stop_buttons.append(stop_button)
    SoftButton(btn_row, text="Загрузить шаблон", style="Secondary.TButton", command=owner._automation_load_template).pack(side=tk.LEFT, padx=(0, 8))
    SoftButton(btn_row, text="Сохранить шаблон", style="Secondary.TButton", command=owner._automation_save_template).pack(side=tk.LEFT)

    def sv(name: str, value: str = "") -> tk.StringVar:
        variable = tk.StringVar(win, value=value)
        owner._automation_vars[name] = variable
        return variable

    def bv(name: str, value: bool = False) -> tk.BooleanVar:
        variable = tk.BooleanVar(win, value=value)
        owner._automation_vars[name] = variable
        return variable

    uuid_value = selected.uuid if selected is not None and selected.uuid != "—" else ""
    profile_value = selected.profile if selected is not None else ""
    selected_url = selected.url if selected is not None else ""
    developer_id, app_id = parsed_ids or ("", "")
    if selected is not None:
        crm_developer = str(getattr(selected, "developer_id", "") or "").strip()
        if crm_developer:
            developer_id = crm_developer
        elif not developer_id and selected_url:
            try:
                from services.parsers import parse_play_developer_id

                developer_id = parse_play_developer_id(selected_url)
            except Exception:
                pass

    for name, value in {
        "uuid": uuid_value,
        "profile": profile_value,
        "consoleUrl": selected_url,
        "developerId": developer_id,
        "appId": app_id,
        "privacyPolicyUrl": "",
        "contactEmail": "",
        "storeCategory": "Tools",
        "storeWebsite": "",
        "storePhone": "",
        "contentRatingEmail": "",
        "contentRatingCategory": "All Other App Types",
        "loginUsername": "",
        "loginPassword": "",
        "financialSelectedFeatures": "",
        "healthSelectedFeatures": "",
        "appName": "",
        "shortDescription": "",
        "iconPath": "",
        "featureGraphicPath": "",
        "phoneScreenshots": "",
        "sevenInchScreenshots": "",
        "tenInchScreenshots": "",
        "track": "internal-testing",
        "aabPath": "",
        "releaseName": "",
        "runMode": "dry",
    }.items():
        sv(name, value)

    for name, value in {
        "sectionPrivacy": True,
        "sectionAppAccess": True,
        "sectionAds": True,
        "sectionContentRating": True,
        "sectionTargetAudience": True,
        "sectionDataSafety": True,
        "sectionGovernment": True,
        "sectionFinance": True,
        "sectionAdId": True,
        "sectionHealth": True,
        "sectionStoreSettings": True,
        "sectionStoreListing": True,
        "sectionReleaseUpload": False,
        "dryRun": True,
        "screenshots": True,
        # Default OFF: open profile yourself, log into Google, then only fill.
        "startOcto": False,
        "containsAds": False,
        "requiresLogin": False,
        "contentRatingAllNo": True,
        "age_13_15": False,
        "age_16_17": False,
        "age_18": True,
        "appealsToChildren": False,
        "restrictMinors": False,
        "dataSafetySkip": False,
        "collectsData": False,
        "governmentApp": False,
        "financialFeatures": False,
        "usesAdId": False,
        "healthFeatures": False,
        "saveRelease": False,
        "releaseSubmit": False,
    }.items():
        bv(name, value)

    def card(parent: tk.Misc, title: str, subtitle: str = "", *, surface: str | None = None) -> ttk.Frame:
        fill = surface or StyleManager.SURFACE_1
        outer = tk.Frame(parent, bg=fill, highlightthickness=1, highlightbackground=StyleManager.BORDER_SOFT)
        outer.pack(fill=tk.X, pady=(0, 10))
        body = tk.Frame(outer, bg=fill, padx=14, pady=14)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(1, weight=1)
        tk.Label(body, text=title, bg=fill, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, columnspan=3, sticky="w")
        offset = 1
        if subtitle:
            tk.Label(body, text=subtitle, bg=fill, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, wraplength=720, justify=tk.LEFT).grid(
                row=1, column=0, columnspan=3, sticky="w", pady=(4, 10)
            )
            offset = 2
        body._content_row = offset  # type: ignore[attr-defined]
        body._surface = fill  # type: ignore[attr-defined]
        return body

    def add_entry(parent: ttk.Frame, row: int, label: str, name: str, *, readonly: bool = False, secret: bool = False) -> tk.Entry:
        surface = getattr(parent, "_surface", StyleManager.BG_CARD)
        tk.Label(parent, text=label, bg=surface, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(row=row, column=0, sticky="w", pady=5)
        entry = StyleManager.entry_widget(parent, textvariable=owner._automation_vars[name], show="•" if secret else "")
        if readonly:
            entry.configure(state="readonly")
        entry.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5, ipady=5)
        try:
            owner._bind_clipboard_entry(entry, readonly=False)
        except Exception:
            pass
        return entry

    def add_check(parent: tk.Misc, text: str, name: str, *, row: int, column: int = 0, colspan: int = 1) -> ToggleCheckbox:
        surface = getattr(parent, "_surface", StyleManager.BG_CARD)
        if isinstance(parent, tk.Frame) and not hasattr(parent, "_surface"):
            try:
                surface = parent.cget("bg")
            except Exception:
                surface = StyleManager.BG_CARD
        check = ToggleCheckbox(parent, text, owner._automation_vars[name], bg=surface)
        check.grid(row=row, column=column, columnspan=colspan, sticky="w", padx=(0, 12), pady=6)
        return check

    def add_file(parent: ttk.Frame, row: int, label: str, name: str, *, multi: bool = False, kinds=None) -> None:
        add_entry(parent, row, label, name)

        def browse() -> None:
            options = {"title": label}
            if kinds:
                options["filetypes"] = kinds
            if multi:
                files = filedialog.askopenfilenames(parent=win, **options)
                if files:
                    owner._automation_vars[name].set(";".join(files))
            else:
                file = filedialog.askopenfilename(parent=win, **options)
                if file:
                    owner._automation_vars[name].set(file)
            refresh_files_panel()

        SoftButton(parent, text="Выбрать", style="Secondary.TButton", command=browse).grid(row=row, column=2, padx=(8, 0), pady=5)

    connection = card(
        overview.body,
        "Консоль и антидетект-профиль",
        "Достаточно Profile ID. developerId/appId можно не знать — после входа в Console они подтянутся сами.",
    )
    row = connection._content_row  # type: ignore[attr-defined]
    add_entry(connection, row, "Profile ID", "uuid")

    def extract_uuid_from_profile() -> None:
        profile = owner._automation_vars["profile"].get().strip()
        if not profile:
            return
        for target in getattr(owner, "_targets", []):
            if target.profile == profile and target.uuid and target.uuid != "—":
                owner._automation_vars["uuid"].set(target.uuid)
                return
        try:
            config = __import__("app", fromlist=["load_config"]).load_config()
            mapped = (config.octo_uuid_by_profile or {}).get(profile)
            if mapped:
                owner._automation_vars["uuid"].set(mapped)
                return
            dolphin_mapped = (getattr(config, "dolphin_id_by_profile", None) or {}).get(profile)
            if dolphin_mapped:
                owner._automation_vars["uuid"].set(dolphin_mapped)
        except Exception:
            pass

    SoftButton(connection, text="Извлечь из профиля", style="Secondary.TButton", command=extract_uuid_from_profile).grid(row=row, column=2, padx=(8, 0), pady=5)
    add_entry(connection, row + 1, "Профиль", "profile")
    add_entry(connection, row + 2, "Play Console URL", "consoleUrl")
    url_buttons = ttk.Frame(connection, style="Card.TFrame")
    url_buttons.grid(row=row + 2, column=2, padx=(8, 0), pady=5)
    SoftButton(url_buttons, text="Открыть", style="Secondary.TButton", command=owner._automation_open_console_url).pack(side=tk.LEFT)
    SoftButton(url_buttons, text="Извлечь ID", style="Primary.TButton", command=owner._automation_parse_console_url).pack(side=tk.LEFT, padx=(6, 0))
    add_entry(connection, row + 3, "developerId", "developerId")
    add_entry(connection, row + 4, "appId", "appId")

    sections = card(overview.body, "Разделы запуска", "Сгруппированы по политикам, безопасности и публикации.")
    groups_host = ttk.Frame(sections, style="Card.TFrame")
    groups_host.grid(row=sections._content_row, column=0, columnspan=3, sticky="ew")  # type: ignore[attr-defined]
    from ui.components import CollapsibleSection

    section_groups = [
        (
            "Политики",
            [
                ("Privacy policy", "sectionPrivacy"),
                ("App access", "sectionAppAccess"),
                ("Ads", "sectionAds"),
                ("Content rating", "sectionContentRating"),
                ("Target audience", "sectionTargetAudience"),
            ],
        ),
        (
            "Безопасность и декларации",
            [
                ("Data safety", "sectionDataSafety"),
                ("Government apps", "sectionGovernment"),
                ("Financial features", "sectionFinance"),
                ("Advertising ID", "sectionAdId"),
                ("Health", "sectionHealth"),
            ],
        ),
        (
            "Публикация",
            [
                ("Store settings", "sectionStoreSettings"),
                ("Store listing", "sectionStoreListing"),
                ("Release upload", "sectionReleaseUpload"),
            ],
        ),
    ]
    group_widgets: list[tuple[object, list[str]]] = []
    for group_title, items in section_groups:
        group = CollapsibleSection(groups_host, group_title, open=True, bg=StyleManager.SURFACE_2)
        group.pack(fill=tk.X, pady=(0, 8))
        group.body._surface = StyleManager.SURFACE_2  # type: ignore[attr-defined]
        for col in range(3):
            group.body.columnconfigure(col, weight=1)
        names = []
        for index, (text, name) in enumerate(items):
            add_check(group.body, text, name, row=index // 3, column=index % 3)
            names.append(name)
        group_widgets.append((group, names))

    def refresh_group_status(*_args) -> None:
        for group, names in group_widgets:
            total = len(names)
            selected_count = sum(1 for name in names if owner._automation_vars[name].get())
            if selected_count == total:
                group.set_status(f"{selected_count}/{total} · Готово", ok=True)
            elif selected_count == 0:
                group.set_status(f"0/{total} · Не настроено", warn=True)
            else:
                group.set_status(f"{selected_count}/{total} · Выбрано", warn=False)

    for _, names in group_widgets:
        for name in names:
            owner._automation_vars[name].trace_add("write", refresh_group_status)
    refresh_group_status()

    safety = card(overview.body, "Режим запуска", "Реальный режим сохраняет изменения в Play Console.")
    mode_row = tk.Frame(safety, bg=StyleManager.BG_CARD)
    mode_row.grid(row=safety._content_row, column=0, columnspan=3, sticky="ew")  # type: ignore[attr-defined]
    mode_row.columnconfigure(0, weight=1)
    mode_row.columnconfigure(1, weight=1)
    mode_cards: dict[str, tk.Frame] = {}

    def select_mode(mode: str) -> None:
        owner._automation_vars["runMode"].set(mode)
        owner._automation_vars["dryRun"].set(mode != "real")
        for key, frame in list(mode_cards.items()):
            frame.destroy()
        real_selected = mode == "real"
        dry_selected = mode == "dry"
        shield = icons.get("shield", size=20, color=StyleManager.ACCENT_TEAL if real_selected else StyleManager.TEXT_MUTED)
        check = icons.get("check", size=20, color=StyleManager.ACCENT_PURPLE if dry_selected else StyleManager.TEXT_MUTED)
        mode_cards["real"] = _mode_card(
            mode_row,
            "Реальный режим",
            "Фактические изменения в Play Console",
            selected=real_selected,
            kind="real",
            icon_photo=shield,
            command=lambda: select_mode("real"),
        )
        mode_cards["real"].grid(row=0, column=0, sticky="ew", padx=(0, 8))
        mode_cards["dry"] = _mode_card(
            mode_row,
            "Dry-run",
            "Тестовый прогон без изменений",
            selected=dry_selected,
            kind="dry",
            icon_photo=check,
            command=lambda: select_mode("dry"),
        )
        mode_cards["dry"].grid(row=0, column=1, sticky="ew")

    select_mode("dry")
    toggles = ttk.Frame(safety, style="Card.TFrame")
    toggles.grid(row=safety._content_row + 1, column=0, columnspan=3, sticky="ew", pady=(12, 0))  # type: ignore[attr-defined]
    toggles._surface = StyleManager.SURFACE_1  # type: ignore[attr-defined]
    add_check(toggles, "Сохранять скриншоты каждого шага", "screenshots", row=0, colspan=3)
    add_check(
        toggles,
        "Принудительно перезапустить профиль (Octo/Dolphin). Обычно выкл: программа сама подключится или откроет без сброса логина",
        "startOcto",
        row=1,
        colspan=3,
    )
    owner._automation_update_run_buttons()

    basics = card(policies.body, "Основные сведения")
    row = basics._content_row  # type: ignore[attr-defined]
    add_entry(basics, row, "Privacy policy URL", "privacyPolicyUrl")
    add_entry(basics, row + 1, "Контактный email", "contactEmail")
    add_entry(basics, row + 2, "Email Content rating", "contentRatingEmail")
    add_entry(basics, row + 3, "Категория Content rating", "contentRatingCategory")

    answers = card(policies.body, "Ответы деклараций", "Галка означает Yes/включено.")
    answer_grid = ttk.Frame(answers, style="Card.TFrame")
    answer_grid.grid(row=answers._content_row, column=0, columnspan=3, sticky="ew")  # type: ignore[attr-defined]
    answer_items = [
        ("Приложение содержит рекламу", "containsAds"),
        ("Требуется специальный доступ", "requiresLogin"),
        ("Все ответы Content rating = No", "contentRatingAllNo"),
        ("Собирает/передаёт данные", "collectsData"),
        ("Государственное приложение", "governmentApp"),
        ("Есть финансовые функции", "financialFeatures"),
        ("Используется Advertising ID", "usesAdId"),
        ("Есть функции здоровья", "healthFeatures"),
        ("Ограничить несовершеннолетних", "restrictMinors"),
        ("Привлекает детей", "appealsToChildren"),
        ("Пропустить Data Safety", "dataSafetySkip"),
    ]
    for index, (text, name) in enumerate(answer_items):
        add_check(answer_grid, text, name, row=index // 3, column=index % 3)

    audience = card(policies.body, "Целевая аудитория")
    row = audience._content_row  # type: ignore[attr-defined]
    add_check(audience, "13–15", "age_13_15", row=row, column=0)
    add_check(audience, "16–17", "age_16_17", row=row, column=1)
    add_check(audience, "18 и старше", "age_18", row=row, column=2)

    access = card(policies.body, "Инструкции App access")
    row = access._content_row  # type: ignore[attr-defined]
    add_entry(access, row, "Логин/email", "loginUsername")
    add_entry(access, row + 1, "Пароль", "loginPassword", secret=True)
    ttk.Label(access, text="Инструкция", style="CardStat.TLabel").grid(row=row + 2, column=0, sticky="nw", pady=5)
    owner._automation_login_instructions = StyleManager.text_widget(access, height=5, wrap=tk.WORD)
    owner._automation_login_instructions.grid(row=row + 2, column=1, columnspan=2, sticky="ew", padx=(12, 0), pady=5)
    try:
        owner._bind_clipboard_text(owner._automation_login_instructions)
    except Exception:
        pass

    features = card(policies.body, "Дополнительные функции")
    row = features._content_row  # type: ignore[attr-defined]
    add_entry(features, row, "Финансовые функции", "financialSelectedFeatures")
    add_entry(features, row + 1, "Функции здоровья", "healthSelectedFeatures")

    store = card(listing.body, "Карточка приложения")
    row = store._content_row  # type: ignore[attr-defined]
    add_entry(store, row, "Название приложения", "appName")
    add_entry(store, row + 1, "Краткое описание", "shortDescription")
    ttk.Label(store, text="Полное описание", style="CardStat.TLabel").grid(row=row + 2, column=0, sticky="nw", pady=5)
    owner._automation_full_description = StyleManager.text_widget(store, height=11, wrap=tk.WORD)
    owner._automation_full_description.grid(row=row + 2, column=1, columnspan=2, sticky="nsew", padx=(12, 0), pady=5)
    store.rowconfigure(row + 2, weight=1)
    try:
        owner._bind_clipboard_text(owner._automation_full_description)
    except Exception:
        pass

    media = card(listing.body, "Графика")
    row = media._content_row  # type: ignore[attr-defined]
    image_types = [("Изображения", "*.png *.jpg *.jpeg *.webp"), ("Все файлы", "*.*")]
    add_file(media, row, "Иконка 512×512", "iconPath", kinds=image_types)
    add_file(media, row + 1, "Feature graphic 1024×500", "featureGraphicPath", kinds=image_types)
    add_file(media, row + 2, "Скриншоты телефона", "phoneScreenshots", multi=True, kinds=image_types)
    add_file(media, row + 3, "7-дюймовые планшеты", "sevenInchScreenshots", multi=True, kinds=image_types)
    add_file(media, row + 4, "10-дюймовые планшеты", "tenInchScreenshots", multi=True, kinds=image_types)

    settings = card(listing.body, "Настройки магазина")
    row = settings._content_row  # type: ignore[attr-defined]
    add_entry(settings, row, "Категория", "storeCategory")
    add_entry(settings, row + 1, "Email", "contactEmail")
    add_entry(settings, row + 2, "Сайт", "storeWebsite")
    add_entry(settings, row + 3, "Телефон", "storePhone")

    release_card = card(release.body, "Пакет и трек")
    row = release_card._content_row  # type: ignore[attr-defined]
    add_entry(release_card, row, "Трек", "track")
    add_file(release_card, row + 1, "AAB-файл", "aabPath", kinds=[("Android App Bundle", "*.aab"), ("Все файлы", "*.*")])
    add_entry(release_card, row + 2, "Название релиза", "releaseName")
    ttk.Label(release_card, text="Примечания к релизу", style="CardStat.TLabel").grid(row=row + 3, column=0, sticky="nw", pady=5)
    owner._automation_release_notes = StyleManager.text_widget(release_card, height=9, wrap=tk.WORD)
    owner._automation_release_notes.grid(row=row + 3, column=1, columnspan=2, sticky="ew", padx=(12, 0), pady=5)
    try:
        owner._bind_clipboard_text(owner._automation_release_notes)
    except Exception:
        pass
    add_check(release_card, "Сохранить черновик релиза", "saveRelease", row=row + 4, column=1, colspan=2)
    add_check(release_card, "Перейти к отправке изменений на проверку", "releaseSubmit", row=row + 5, column=1, colspan=2)

    # ── Right: files / status ───────────────────────────────────────
    right = ttk.Frame(root, style="Root.TFrame")
    right.grid(row=0, column=2, sticky="nsew", padx=(10, 0))
    right.configure(width=270)
    right.grid_propagate(False)

    files_card = StyleManager.card_frame(right, padx=12, pady=12)
    files_card.pack(fill=tk.X)
    tk.Label(files_card, text="Файлы и материалы", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
    files_list = tk.Frame(files_card, bg=StyleManager.BG_CARD)
    files_list.pack(fill=tk.X, pady=(10, 0))

    last_card = StyleManager.card_frame(right, padx=12, pady=12)
    last_card.pack(fill=tk.X, pady=(10, 0))
    tk.Label(last_card, text="Предыдущий запуск", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
    last_runs = sorted(Path("logs").glob("*"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True) if Path("logs").exists() else []
    if last_runs:
        run = last_runs[0]
        from datetime import datetime
        stamp = datetime.fromtimestamp(run.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
        tk.Label(last_card, text=stamp, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).pack(anchor="w", pady=(6, 0))
        tk.Label(last_card, text="Успешно", bg=StyleManager.BG_CARD, fg=StyleManager.ACCENT_EMERALD, font=("Segoe UI", 11)).pack(anchor="w", pady=(4, 0))
        SoftButton(last_card, text="Открыть последний лог", style="Secondary.TButton", command=owner._open_logs_viewer).pack(fill=tk.X, pady=(10, 0))
    else:
        tk.Label(last_card, text="Ещё не было запусков", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL).pack(anchor="w", pady=(8, 0))

    progress_card = StyleManager.card_frame(right, padx=12, pady=12)
    progress_card.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
    tk.Label(progress_card, text="Прогресс и статус", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
    checklist_host = tk.Frame(progress_card, bg=StyleManager.BG_CARD)
    checklist_host.pack(fill=tk.X, pady=(10, 0))
    ready_title = tk.Label(progress_card, text="Готовность", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=("Segoe UI", 11, "bold"), anchor="w")
    ready_title.pack(anchor="w", pady=(10, 0))
    owner._automation_progress = ttk.Progressbar(progress_card, style="Teal.Horizontal.TProgressbar", maximum=100, mode="determinate")
    owner._automation_progress.pack(fill=tk.X, pady=(12, 0))
    owner._automation_progress["value"] = 0

    def refresh_readiness(*_args) -> None:
        for child in checklist_host.winfo_children():
            child.destroy()
        v = owner._automation_vars
        has_profile = bool(v["uuid"].get().strip() or v["profile"].get().strip())
        has_ids = bool(v["developerId"].get().strip() and v["appId"].get().strip())
        checks = [
            ("Профиль / Profile ID", has_profile),
            ("developerId/appId (или подтянутся из Console)", has_ids or has_profile),
            ("Privacy policy добавлена", bool(v["privacyPolicyUrl"].get().strip())),
            (
                "AAB выбран" if (v["aabPath"].get().strip() or not v["sectionReleaseUpload"].get()) else "AAB не выбран",
                bool(v["aabPath"].get().strip()) or not v["sectionReleaseUpload"].get(),
            ),
        ]
        ready_count = 0
        for label, ok in checks:
            row_f = tk.Frame(checklist_host, bg=StyleManager.BG_CARD)
            row_f.pack(fill=tk.X, pady=2)
            mark = "✓" if ok else "!"
            color = StyleManager.ACCENT_EMERALD if ok else StyleManager.ACCENT_AMBER
            tk.Label(row_f, text=mark, bg=StyleManager.BG_CARD, fg=color, font=("Segoe UI", 10, "bold"), width=2).pack(side=tk.LEFT)
            tk.Label(row_f, text=label, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY if ok else StyleManager.TEXT, font=StyleManager.FONT_TINY, anchor="w").pack(
                side=tk.LEFT, fill=tk.X, expand=True
            )
            if ok:
                ready_count += 1
        all_ready = ready_count == len(checks)
        ready_title.configure(
            text="Готов к запуску" if all_ready else f"Готовность {ready_count}/{len(checks)}",
            fg=StyleManager.ACCENT_EMERALD if all_ready else StyleManager.ACCENT_AMBER,
        )
        owner._automation_progress["value"] = int(100 * ready_count / max(1, len(checks)))

    def refresh_files_panel(*_args) -> None:
        for child in files_list.winfo_children():
            child.destroy()

        def clear_var(name: str) -> None:
            owner._automation_vars[name].set("")

        def browse_replace(name: str, multi: bool = False, kinds=None) -> None:
            options = {"title": name}
            if kinds:
                options["filetypes"] = kinds
            if multi:
                files = filedialog.askopenfilenames(parent=win, **options)
                if files:
                    owner._automation_vars[name].set(";".join(files))
            else:
                file = filedialog.askopenfilename(parent=win, **options)
                if file:
                    owner._automation_vars[name].set(file)

        aab = owner._automation_vars["aabPath"].get().strip()
        privacy = owner._automation_vars["privacyPolicyUrl"].get().strip()
        shots = owner._automation_vars["phoneScreenshots"].get().strip()
        icon = owner._automation_vars["iconPath"].get().strip()
        feature = owner._automation_vars["featureGraphicPath"].get().strip()
        image_types = [("Изображения", "*.png *.jpg *.jpeg *.webp"), ("Все файлы", "*.*")]

        if privacy:
            _file_card(
                files_list, icons, icon_name="html", title="Privacy policy",
                meta=f"URL · {privacy[:36]}{'…' if len(privacy) > 36 else ''}",
                status="✓ Проверено" if privacy.startswith("http") else "! Проверьте URL",
                ok=privacy.startswith("http"), color=StyleManager.ACCENT_BLUE,
                on_replace=lambda: tabs.select("policies"), on_remove=lambda: clear_var("privacyPolicyUrl"),
            )
        if shots:
            paths = [p for p in shots.split(";") if p.strip()]
            size_hint = _file_size_label(paths[0]) if paths else "—"
            _file_card(
                files_list, icons, icon_name="gallery", title="Screenshots",
                meta=f"{len(paths)} файла · Phone · {size_hint}",
                status="✓ Готово" if len(paths) >= 2 else "! Рекомендуется ≥2",
                ok=len(paths) >= 2, color=StyleManager.ACCENT_PURPLE,
                on_replace=lambda: browse_replace("phoneScreenshots", multi=True, kinds=image_types),
                on_remove=lambda: clear_var("phoneScreenshots"),
                secondary_action="Просмотреть",
            )
        if icon:
            _file_card(
                files_list, icons, icon_name="image", title=Path(icon).name,
                meta=f"PNG · {_file_size_label(icon)} · Icon 512",
                status="✓ Проверено" if Path(icon).exists() else "! Файл не найден",
                ok=Path(icon).exists(), color=StyleManager.ACCENT_AMBER,
                on_replace=lambda: browse_replace("iconPath", kinds=image_types), on_remove=lambda: clear_var("iconPath"),
            )
        if feature:
            _file_card(
                files_list, icons, icon_name="image", title=Path(feature).name,
                meta=f"Feature graphic · {_file_size_label(feature)}",
                status="✓ Проверено" if Path(feature).exists() else "! Файл не найден",
                ok=Path(feature).exists(), color=StyleManager.ACCENT_TEAL,
                on_replace=lambda: browse_replace("featureGraphicPath", kinds=image_types),
                on_remove=lambda: clear_var("featureGraphicPath"),
            )
        if aab:
            _file_card(
                files_list, icons, icon_name="android", title=Path(aab).name,
                meta=f"AAB · {_file_size_label(aab)}",
                status="✓ Готово" if Path(aab).exists() else "! Файл не найден",
                ok=Path(aab).exists(), color=StyleManager.ACCENT_EMERALD,
                on_replace=lambda: browse_replace("aabPath", kinds=[("Android App Bundle", "*.aab"), ("Все файлы", "*.*")]),
                on_remove=lambda: clear_var("aabPath"),
            )
        if not any((aab, privacy, shots, icon, feature)):
            tk.Label(files_list, text="Файлы ещё не выбраны", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL).pack(anchor="w")
        SoftButton(files_list, text="Добавить файлы", style="Ghost.TButton", command=lambda: tabs.select("release")).pack(fill=tk.X, pady=(8, 0))
        refresh_readiness()

    for key in ("aabPath", "privacyPolicyUrl", "phoneScreenshots", "iconPath", "featureGraphicPath"):
        owner._automation_vars[key].trace_add("write", refresh_files_panel)
    for key in ("profile", "developerId", "appId", "sectionReleaseUpload"):
        owner._automation_vars[key].trace_add("write", refresh_readiness)

    targets = list(getattr(owner, "_targets", []))
    target_by_row: dict[tk.Misc, object] = {}
    selected_row: tk.Frame | None = None
    preferred_selected = selected

    def parse_console_ids(value: str) -> tuple[str, str] | None:
        import re
        from services.parsers import parse_play_developer_id

        match = re.search(r"developers/(\d+)/app/(\d+)", value or "")
        if match:
            return match.group(1), match.group(2)
        developer_id = parse_play_developer_id(value or "")
        if developer_id:
            return developer_id, ""
        return None

    def apply_target(target) -> None:
        owner._automation_vars["uuid"].set(target.uuid if target.uuid != "—" else "")
        owner._automation_vars["profile"].set(target.profile)
        owner._automation_vars["consoleUrl"].set(target.url or "")
        parsed = parse_console_ids(target.url or "")
        crm_developer = str(getattr(target, "developer_id", "") or "").strip()
        developer_id = crm_developer or (parsed[0] if parsed else "")
        app_id = parsed[1] if parsed else ""
        owner._automation_vars["developerId"].set(developer_id)
        owner._automation_vars["appId"].set(app_id)
        login_password = str(getattr(target, "password", "") or "").strip()
        login_email = str(getattr(target, "login_email", "") or "").strip()
        if login_password and "loginPassword" in owner._automation_vars:
            if not owner._automation_vars["loginPassword"].get().strip():
                owner._automation_vars["loginPassword"].set(login_password)
        if login_email and "loginUsername" in owner._automation_vars:
            if not owner._automation_vars["loginUsername"].get().strip():
                owner._automation_vars["loginUsername"].set(login_email)
        # Keep attach-only workflow: do not force profile restart on selection.
        owner._automation_vars["startOcto"].set(False)
        active = "актив" in (target.octo_status or "").lower() or (target.uuid and target.uuid != "—")
        detail_title.configure(text=target.profile)
        detail_status.configure(
            text="Активен" if active else (target.octo_status or "Неактивен"),
            fg=StyleManager.ACCENT_EMERALD if active else StyleManager.ACCENT_RED,
        )
        try:
            from services.antidetect import detect_browser_type

            browser = detect_browser_type(
                profile=str(target.profile or ""),
                profile_id=str(target.uuid or ""),
                explicit=str(getattr(target, "browser_type", "") or ""),
            )
        except Exception:
            browser = str(getattr(target, "browser_type", "") or "octo")
        detail_meta.configure(
            text=f"Браузер: {browser}\nProfile ID: {target.uuid}\nID: {target.console_id}\nСтатус: {target.upload_status or '—'}"
        )
        refresh_readiness()

    def _paint_profile_row(row: tk.Frame, *, active: bool) -> None:
        bg = StyleManager.SURFACE_SELECTED if active else StyleManager.SURFACE_2
        border = StyleManager.ACCENT_TEAL if active else StyleManager.BORDER_SOFT
        row.configure(bg=bg, highlightbackground=border, highlightthickness=1)
        for child in row.winfo_children():
            child.configure(bg=bg)
            for nested in getattr(child, "winfo_children", lambda: [])():
                try:
                    nested.configure(bg=bg)
                except tk.TclError:
                    pass

    def refresh_targets(preferred=None) -> None:
        nonlocal targets, preferred_selected, selected_row
        if preferred is not None and hasattr(preferred, "console_id"):
            preferred_selected = preferred
        targets = list(getattr(owner, "_targets", []))
        query = search_var.get().strip().casefold()
        mode = profile_filter.get()
        for child in profile_list.winfo_children():
            child.destroy()
        target_by_row.clear()
        selected_row = None
        visible = []
        publication_count = 0
        inactive_count = 0
        for target in targets:
            kind = status_kind_from_text(target.upload_status or "")
            is_active = bool(target.uuid and target.uuid != "—")
            if kind == "publication":
                publication_count += 1
            if not is_active:
                inactive_count += 1
            haystack = f"{target.profile} {target.uuid} {target.url} {target.upload_status}".casefold()
            if query and query not in haystack:
                continue
            if mode == "publication" and kind != "publication":
                continue
            if mode == "inactive" and is_active:
                continue
            visible.append(target)
        chips["all"].set_text(f"Все {len(targets)}")
        chips["publication"].set_text(f"В публикацию {publication_count}")
        chips["inactive"].set_text(f"Неактивные {inactive_count}")

        def pick(row: tk.Frame, target) -> None:
            nonlocal selected_row
            if selected_row is not None and selected_row.winfo_exists():
                _paint_profile_row(selected_row, active=False)
            selected_row = row
            _paint_profile_row(row, active=True)
            apply_target(target)

        preferred_row = None
        for target in visible:
            kind = status_kind_from_text(target.upload_status or "")
            is_active = bool(target.uuid and target.uuid != "—")
            status_text = "В публикацию" if kind == "publication" else ("Активен" if is_active else "Неактивен")
            dot_color = StyleManager.ACCENT_PURPLE if kind == "publication" else (StyleManager.ACCENT_EMERALD if is_active else StyleManager.ACCENT_RED)
            in_queue = owner._automation_queue_contains(str(target.console_id or ""))
            row = tk.Frame(profile_list, bg=StyleManager.SURFACE_2, highlightthickness=1, highlightbackground=StyleManager.BORDER_SOFT, cursor="hand2", padx=8, pady=8)
            row.pack(fill=tk.X, pady=3)
            queued_var = tk.BooleanVar(value=in_queue)

            def on_queue_toggle(t=target, var=queued_var) -> None:
                ok = owner._automation_queue_toggle_target(t)
                if not ok:
                    var.set(owner._automation_queue_contains(str(t.console_id or "")))

            check = ToggleCheckbox(row, "", queued_var, bg=StyleManager.SURFACE_2, command=on_queue_toggle)
            check.pack(side=tk.LEFT, padx=(0, 6))
            text = tk.Frame(row, bg=StyleManager.SURFACE_2)
            text.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(text, text=target.profile, bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT, font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X)
            queue_mark = " · в очереди" if in_queue else ""
            tk.Label(text, text=f"Octo · {status_text}{queue_mark}", bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, anchor="w").pack(fill=tk.X)
            tk.Label(row, text="●", bg=StyleManager.SURFACE_2, fg=dot_color, font=("Segoe UI", 10)).pack(side=tk.RIGHT)
            target_by_row[row] = target
            for widget in (row, text, *text.winfo_children()):
                widget.bind("<Button-1>", lambda _e, r=row, t=target: pick(r, t))
                widget.bind("<MouseWheel>", _profile_wheel, add=True)
            check.bind("<MouseWheel>", _profile_wheel, add=True)
            if preferred_selected is not None and target.console_id == preferred_selected.console_id:
                preferred_row = (row, target)
        if preferred_row is not None:
            pick(*preferred_row)
        elif visible:
            first = profile_list.winfo_children()[0]
            pick(first, target_by_row[first])
        profile_canvas.configure(scrollregion=profile_canvas.bbox("all"))
        owner._automation_refresh_queue_label()

    search_var.trace_add("write", lambda *_a: refresh_targets())
    refresh_targets()
    refresh_files_panel()

    owner._automation_refresh_targets = refresh_targets
    owner._automation_apply_target = apply_target

    try:
        owner._bind_clipboard_entry(search_entry)
    except Exception:
        pass
