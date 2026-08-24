from __future__ import annotations

import tkinter as tk
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime
from tkinter import ttk

from .components import DonutChart, EmptyState, FilterChip, KpiCard, LineChart, status_kind_from_text
from .icons import IconStore
from .theme import SoftButton, StyleManager


def check_status_kind(status: str) -> str:
    text = (status or "").strip().lower()
    if text in {"ошибка", "error"}:
        return "error"
    if text == "есть":
        return "ok"
    if text == "нет":
        return "unchecked"
    return status_kind_from_text(status)


def is_check_error_row(row: dict) -> bool:
    status = str(row.get("check_status") or "").strip().lower()
    if status in {"ошибка", "error"}:
        return True
    error = str(row.get("check_error") or "").strip()
    return bool(error and error not in {"—"})


def is_check_exists_row(row: dict) -> bool:
    return str(row.get("check_status") or "").strip().lower() == "есть"


class StatCardsBar(ttk.Frame):
    META = {
        "total": ("monitor", StyleManager.ACCENT_PURPLE, "Всего консолей"),
        "moderation": ("clock", StyleManager.ACCENT_AMBER, "В модерации"),
        "published": ("check", StyleManager.ACCENT_EMERALD, "Опубликовано"),
        "errors": ("error", StyleManager.ACCENT_RED, "Ошибки / проблемы"),
        "unchecked": ("question", StyleManager.ACCENT_BLUE, "Не проверено"),
        "uploaded": ("upload", StyleManager.ACCENT_PURPLE, ""),
        "banned": ("error", StyleManager.ACCENT_RED, ""),
        "ban_rate": ("warning", StyleManager.ACCENT_PURPLE, ""),
        "publish_rate": ("chart", StyleManager.ACCENT_BLUE, ""),
    }

    def __init__(self, parent: tk.Misc, cards: Iterable[tuple[str, str]], icons: IconStore | None = None) -> None:
        super().__init__(parent, style="Root.TFrame")
        self._icons = icons or IconStore()
        self._cards: dict[str, KpiCard] = {}
        self._hints: dict[str, str] = {}
        items = list(cards)
        for column, (key, label) in enumerate(items):
            self.columnconfigure(column, weight=1, uniform="stats")
            icon_name, color, hint = self.META.get(key, ("dot", StyleManager.ACCENT_TEAL, ""))
            photo = self._icons.get(icon_name, size=22, color=color)
            card = KpiCard(self, title=label, icon_photo=photo, accent=color, hint=hint)
            card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0))
            self._cards[key] = card
            self._hints[key] = hint

    def set_values(self, values: dict[str, object], hints: dict[str, str] | None = None) -> None:
        hints = hints or {}
        total = float(values.get("total", 0) or 0)
        for key, card in self._cards.items():
            value = values.get(key, 0)
            hint = hints.get(key)
            if hint is None:
                base = self._hints.get(key, "")
                if key in {"moderation", "published"} and total:
                    try:
                        pct = round(float(value) / total * 100)
                        hint = f"{pct}% {base}".strip()
                    except (TypeError, ValueError, ZeroDivisionError):
                        hint = base
                else:
                    hint = base
            card.set_value(value, hint)


class DashboardList(ttk.Frame):
    CONSOLE_COLUMNS = (
        ("profile", "Профиль", 150, True),
        ("browser", "Браузер", 72, False),
        ("uuid", "Profile ID", 160, True),
        ("upload_status", "Статус", 110, False),
        ("octo", "Запуск", 120, False),
        ("check_status", "Проверка", 90, False),
        ("check_error", "Ошибка", 180, True),
        ("last_checked_at", "Проверено", 120, False),
    )
    RESULT_COLUMNS = (
        ("profile", "Профиль", 160, False),
        ("browser", "Браузер", 80, False),
        ("status", "Итог", 90, False),
        ("apps", "Приложения", 280, True),
        ("error", "Ошибка", 180, True),
        ("checked_at", "Проверено", 135, False),
    )

    def __init__(
        self,
        parent: tk.Misc,
        *,
        mode: str,
        show_checkboxes: bool = False,
        empty_text: str = "Нет данных",
        empty_title: str | None = None,
        empty_description: str | None = None,
        empty_icon: str = "monitor",
        empty_primary_text: str = "",
        empty_primary_command: Callable[[], object] | None = None,
        empty_secondary_text: str = "",
        empty_secondary_command: Callable[[], object] | None = None,
        on_double_click: Callable[[dict], None] | None = None,
        on_select: Callable[[dict | None], None] | None = None,
        on_check_change: Callable[[], None] | None = None,
        show_pagination: bool = False,
        show_status_filters: bool = False,
        icons: IconStore | None = None,
    ) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.mode = mode
        self.show_checkboxes = show_checkboxes
        self.empty_text = empty_text
        self.on_double_click = on_double_click
        self.on_select = on_select
        self.on_check_change = on_check_change
        self.show_status_filters = show_status_filters
        self._icons = icons or IconStore()
        self._all_items: list[dict] = []
        self._visible_items: list[dict] = []
        self._checked_ids: set[str] = set()
        self._tree_to_row: dict[str, dict] = {}
        self._row_to_tree: dict[str, str] = {}
        self._sort_column = ""
        self._sort_reverse = False
        self._filter_job: str | None = None
        self._status_filter = "all"
        self._browser_filter = "all"
        self._filter_chips: dict[str, FilterChip] = {}
        self._browser_chips: dict[str, FilterChip] = {}
        self._hover_iid: str | None = None
        _ = show_pagination

        gap = 5
        # Dense grid: filters → search row → table (table gets all remaining height)
        self.columnconfigure(0, weight=1)
        row_i = 0

        if show_status_filters and mode == "console":
            filters = tk.Frame(self, bg=StyleManager.BG_CARD)
            filters.grid(row=row_i, column=0, sticky="ew", pady=(0, 4))
            row_i += 1
            for key, label, color in (
                ("all", "Все", StyleManager.ACCENT_PURPLE),
                ("moderation", "В модерации", StyleManager.ACCENT_AMBER),
                ("publication", "В публикации", StyleManager.ACCENT_PURPLE),
                ("test", "В тестовый", StyleManager.ACCENT_TEAL),
                ("ok", "Проверено", StyleManager.ACCENT_EMERALD),
                ("exists", "Есть", StyleManager.ACCENT_BLUE),
                ("error", "Ошибка", StyleManager.ACCENT_RED),
                ("unchecked", "Не проверено", StyleManager.ACCENT_BLUE),
            ):
                chip = FilterChip(filters, label, active=key == "all", color=color, command=lambda k=key: self._set_status_filter(k))
                chip.pack(side=tk.LEFT, padx=(0, gap))
                self._filter_chips[key] = chip
            browser_filters = tk.Frame(self, bg=StyleManager.BG_CARD)
            browser_filters.grid(row=row_i, column=0, sticky="ew", pady=(0, 4))
            row_i += 1
            for key, label, color in (
                ("all", "Все браузеры", StyleManager.ACCENT_PURPLE),
                ("octo", "Octo", StyleManager.ACCENT_BLUE),
                ("dolphin", "Dolphin", StyleManager.ACCENT_PURPLE),
            ):
                chip = FilterChip(browser_filters, label, active=key == "all", color=color, command=lambda k=key: self._set_browser_filter(k))
                chip.pack(side=tk.LEFT, padx=(0, gap))
                self._browser_chips[key] = chip

        if mode == "result":
            result_filters = tk.Frame(self, bg=StyleManager.BG_CARD)
            result_filters.grid(row=row_i, column=0, sticky="ew", pady=(0, 4))
            row_i += 1
            for key, label, color in (
                ("all", "Все", StyleManager.ACCENT_PURPLE),
                ("error", "Ошибки", StyleManager.ACCENT_RED),
                ("ok", "Ок", StyleManager.ACCENT_EMERALD),
                ("exists", "Есть", StyleManager.ACCENT_BLUE),
                ("all_b", "Все браузеры", StyleManager.ACCENT_PURPLE),
                ("octo", "Octo", StyleManager.ACCENT_BLUE),
                ("dolphin", "Dolphin", StyleManager.ACCENT_PURPLE),
            ):
                if key in {"all_b", "octo", "dolphin"}:
                    bkey = "all" if key == "all_b" else key
                    chip = FilterChip(
                        result_filters,
                        label,
                        active=bkey == "all",
                        color=color,
                        command=lambda k=bkey: self._set_browser_filter(k),
                    )
                    chip.pack(side=tk.LEFT, padx=(0, gap))
                    self._browser_chips[bkey] = chip
                else:
                    chip = FilterChip(
                        result_filters,
                        label,
                        active=key == "all",
                        color=color,
                        command=lambda k=key: self._set_status_filter(k),
                    )
                    chip.pack(side=tk.LEFT, padx=(0, gap))
                    self._filter_chips[key] = chip

        toolbar = tk.Frame(self, bg=StyleManager.BG_CARD)
        toolbar.grid(row=row_i, column=0, sticky="ew", pady=(0, 6))
        toolbar.columnconfigure(0, weight=1)
        row_i += 1
        self._search_var = tk.StringVar()
        search = StyleManager.entry_widget(toolbar, textvariable=self._search_var)
        search.grid(row=0, column=0, sticky="ew", ipady=3)
        self._search_var.trace_add("write", self._schedule_render)
        actions = tk.Frame(toolbar, bg=StyleManager.BG_CARD)
        actions.grid(row=0, column=1, sticky="e", padx=(gap, 0))
        if show_checkboxes:
            SoftButton(actions, text="Выбрать все", style="Secondary.TButton", command=self._toggle_all).pack(
                side=tk.LEFT
            )
        self._count = tk.Label(
            actions, text="0", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY
        )
        self._count.pack(side=tk.LEFT, padx=(gap, 0))

        columns = self.CONSOLE_COLUMNS if mode == "console" else self.RESULT_COLUMNS
        self._table = ttk.Frame(self, style="Card.TFrame")
        self._table.grid(row=row_i, column=0, sticky="nsew")
        self.rowconfigure(row_i, weight=1)
        # Compact empty placeholder centered in table area
        empty_h = 140 if mode == "result" else 168
        self._empty_host = tk.Frame(self._table, bg=StyleManager.BG_CARD, height=empty_h, width=400)
        self._empty_host.pack_propagate(False)
        self.tree = ttk.Treeview(self._table, columns=[c[0] for c in columns], show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="✓" if show_checkboxes else "", anchor=tk.CENTER)
        self.tree.column("#0", width=40 if show_checkboxes else 8, minwidth=8, stretch=False, anchor=tk.CENTER)
        for key, title, width, stretch in columns:
            self.tree.heading(key, text=title, command=lambda value=key: self._sort(value))
            self.tree.column(key, width=width, minwidth=65, stretch=stretch, anchor=tk.W)

        ybar = ttk.Scrollbar(self._table, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=self.tree.yview)
        xbar = ttk.Scrollbar(self._table, orient=tk.HORIZONTAL, style="Dark.Horizontal.TScrollbar", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        self._table.rowconfigure(0, weight=1)
        self._table.columnconfigure(0, weight=1)

        self.tree.tag_configure("odd", background=StyleManager.BG_CARD, foreground=StyleManager.TEXT_PRIMARY)
        self.tree.tag_configure("even", background=StyleManager.BG_CARD_ALT, foreground=StyleManager.TEXT_PRIMARY)
        self.tree.tag_configure("hover", background=StyleManager.SURFACE_HOVER, foreground=StyleManager.TEXT_PRIMARY)

        title = empty_title or empty_text
        description = empty_description or (
            "Загрузите данные из CRM, импортируйте CSV или добавьте профили вручную."
            if mode == "console"
            else "Запустите проверку консолей, чтобы увидеть итоги."
        )
        self._empty = EmptyState(
            self._empty_host,
            title=title,
            description=description,
            icon=empty_icon,
            icons=self._icons,
            primary_text=empty_primary_text,
            primary_command=empty_primary_command,
            secondary_text=empty_secondary_text,
            secondary_command=empty_secondary_command,
            bg=StyleManager.BG_CARD,
        )
        self._empty.pack(expand=True, fill=tk.BOTH)
        self._uuid_tip_win: tk.Toplevel | None = None
        self._uuid_tip_job: str | None = None
        self._uuid_tip_text = ""
        self.tree.bind("<Button-1>", self._on_click, add=True)
        self.tree.bind("<Double-1>", self._on_double_click, add=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select, add=True)
        self.tree.bind("<Motion>", self._on_hover, add=True)
        self.tree.bind("<Leave>", self._clear_hover, add=True)
        if mode == "console":
            self.tree.bind("<Motion>", self._on_uuid_tooltip, add=True)
            self.tree.bind("<Leave>", self._hide_uuid_tooltip, add=True)

        self.pagination = None
        for widget in (self, self._table, self.tree, ybar):
            widget.bind("<MouseWheel>", self._on_tree_wheel, add=True)
            widget.bind("<Button-4>", self._on_tree_wheel_up, add=True)
            widget.bind("<Button-5>", self._on_tree_wheel_down, add=True)
        self._place_empty()

    def _wheel_steps(self, event: tk.Event) -> int:
        delta = int(getattr(event, "delta", 0) or 0)
        if not delta:
            return 0
        if abs(delta) >= 120:
            return int(-delta / 120)
        return -1 if delta > 0 else 1

    def _on_tree_wheel(self, event: tk.Event) -> str | None:
        steps = self._wheel_steps(event)
        if not steps:
            return None
        self.tree.yview_scroll(steps, "units")
        return "break"

    def _on_tree_wheel_up(self, _event: tk.Event) -> str:
        self.tree.yview_scroll(-3, "units")
        return "break"

    def _on_tree_wheel_down(self, _event: tk.Event) -> str:
        self.tree.yview_scroll(3, "units")
        return "break"

    def _on_hover(self, event: tk.Event) -> None:
        iid = self.tree.identify_row(event.y)
        if iid == self._hover_iid:
            return
        self._clear_hover()
        if not iid or iid in self.tree.selection():
            return
        tags = [t for t in self.tree.item(iid, "tags") if t != "hover"]
        self.tree.item(iid, tags=(*tags, "hover"))
        self._hover_iid = iid

    def _clear_hover(self, _event=None) -> None:
        if not self._hover_iid:
            return
        try:
            if self.tree.exists(self._hover_iid):
                tags = [t for t in self.tree.item(self._hover_iid, "tags") if t != "hover"]
                self.tree.item(self._hover_iid, tags=tuple(tags) or ("odd",))
        except tk.TclError:
            pass
        self._hover_iid = None

    @staticmethod
    def _row_id(row: dict, fallback: int = 0) -> str:
        return str(row.get("id") or row.get("profile") or fallback)

    def set_data(self, items: Iterable[dict]) -> None:
        self._all_items = [dict(item) for item in items]
        valid = {self._row_id(row, index) for index, row in enumerate(self._all_items)}
        self._checked_ids.intersection_update(valid)
        self._update_filter_counts()
        self._render()
        if self.on_check_change:
            self.on_check_change()

    def append_item(self, item: dict) -> None:
        self._all_items.append(dict(item))
        self._update_filter_counts()
        self._render()

    def patch_row(self, row_id: str, **values: object) -> None:
        row_id = str(row_id)
        changed = False
        updated_row: dict | None = None
        for index, row in enumerate(self._all_items):
            if self._row_id(row, index) == row_id:
                row.update(values)
                updated_row = row
                changed = True
                break
        if not changed or updated_row is None:
            return
        self._update_filter_counts()
        query = self._search_var.get().strip().casefold()
        still_visible = (
            self._passes_status(updated_row)
            and self._passes_browser(updated_row)
            and (not query or self._matches(updated_row, query))
        )
        iid = self._row_to_tree.get(row_id)
        if still_visible and iid and self.tree.exists(iid):
            columns = self.CONSOLE_COLUMNS if self.mode == "console" else self.RESULT_COLUMNS
            status_key = "upload_status" if self.mode == "console" else "status"
            status_value = str(updated_row.get(status_key) or "")
            kind = status_kind_from_text(status_value)
            values_list = []
            for column in columns:
                key = column[0]
                value = updated_row.get(key, "")
                if key == "uuid":
                    text = str(value or "")
                    values_list.append(text if len(text) <= 18 else f"{text[:8]}…{text[-6:]}")
                elif key == status_key:
                    values_list.append(self._format_status_cell(status_value, kind))
                elif key == "check_status":
                    check_value = str(value or "").strip()
                    values_list.append(
                        self._format_status_cell(check_value, check_status_kind(check_value)) if check_value else "—"
                    )
                elif key == "check_error":
                    error_text = str(value or "").strip()
                    values_list.append(error_text if error_text and error_text != "—" else "—")
                else:
                    values_list.append(value)
            zebra_tags = tuple(tag for tag in self.tree.item(iid, "tags") if tag in {"odd", "even"})
            self.tree.item(iid, values=values_list, tags=zebra_tags or ("odd",))
            return
        self._render()

    def get_checked_items(self) -> list[dict]:
        return [row for index, row in enumerate(self._all_items) if self._row_id(row, index) in self._checked_ids]

    def get_selected_items(self) -> list[dict]:
        rows: list[dict] = []
        for item_id in self.tree.selection():
            row = self._tree_to_row.get(item_id)
            if row is not None:
                rows.append(row)
        return rows

    def _set_status_filter(self, key: str) -> None:
        self._status_filter = key
        for chip_key, chip in self._filter_chips.items():
            chip.set_active(chip_key == key)
        self._render()

    def _set_browser_filter(self, key: str) -> None:
        self._browser_filter = key
        for chip_key, chip in self._browser_chips.items():
            chip.set_active(chip_key == key)
        self._render()

    def _passes_browser(self, row: dict) -> bool:
        if self._browser_filter == "all":
            return True
        browser = str(row.get("browser") or "").strip().casefold()
        if self._browser_filter == "dolphin":
            return "dolphin" in browser or browser.startswith("dolf")
        return "octo" in browser or (browser and "dolphin" not in browser and not browser.startswith("dolf"))

    def _passes_status(self, row: dict) -> bool:
        if self._status_filter == "all":
            return True
        if self.mode == "console":
            status = str(row.get("upload_status") or "")
            kind = status_kind_from_text(status)
            if self._status_filter == "unchecked":
                return not row.get("last_checked_at") or row.get("last_checked_at") in {"", "—"}
            if self._status_filter == "ok":
                return bool(row.get("last_checked_at") and row.get("last_checked_at") not in {"", "—"}) and kind not in {"error", "ban"}
            if self._status_filter == "publication":
                return kind == "publication"
            if self._status_filter == "test":
                return kind == "test"
            if self._status_filter == "exists":
                return is_check_exists_row(row)
            if self._status_filter == "error":
                return kind in {"error", "ban"} or is_check_error_row(row)
            return kind == self._status_filter
        status = str(row.get("status") or "")
        status_l = status.lower()
        if self._status_filter == "error":
            return status_kind_from_text(status) in {"error", "ban"} or status_l in {"ошибка", "error"}
        if self._status_filter == "exists":
            return status_l == "есть"
        if self._status_filter == "ok":
            return status_kind_from_text(status) == "ok" or status_l in {"есть", "нет", "ok"}
        return True

    def _update_filter_counts(self) -> None:
        if self._browser_chips:
            octo = 0
            dolphin = 0
            for row in self._all_items:
                browser = str(row.get("browser") or "").strip().casefold()
                if "dolphin" in browser or browser.startswith("dolf"):
                    dolphin += 1
                else:
                    octo += 1
            browser_labels = {
                "all": f"Все браузеры {len(self._all_items)}",
                "octo": f"Octo {octo}",
                "dolphin": f"Dolphin {dolphin}",
            }
            for key, chip in self._browser_chips.items():
                chip.set_text(browser_labels.get(key, key))

        if not self._filter_chips:
            return
        if self.mode == "console" and self.show_status_filters:
            counts = {
                "all": len(self._all_items),
                "moderation": 0,
                "publication": 0,
                "test": 0,
                "ok": 0,
                "exists": 0,
                "error": 0,
                "unchecked": 0,
            }
            for row in self._all_items:
                kind = status_kind_from_text(str(row.get("upload_status") or ""))
                if kind == "moderation":
                    counts["moderation"] += 1
                elif kind == "publication":
                    counts["publication"] += 1
                elif kind == "test":
                    counts["test"] += 1
                if kind in {"error", "ban"} or is_check_error_row(row):
                    counts["error"] += 1
                if is_check_exists_row(row):
                    counts["exists"] += 1
                if not row.get("last_checked_at") or row.get("last_checked_at") in {"", "—"}:
                    counts["unchecked"] += 1
                elif kind not in {"error", "ban", "test"}:
                    counts["ok"] += 1
            labels = {
                "all": f"Все {counts['all']}",
                "moderation": f"В модерации {counts['moderation']}",
                "publication": f"В публикации {counts['publication']}",
                "test": f"В тестовый {counts['test']}",
                "ok": f"Проверено {counts['ok']}",
                "exists": f"Есть {counts['exists']}",
                "error": f"Ошибка {counts['error']}",
                "unchecked": f"Не проверено {counts['unchecked']}",
            }
            for key, chip in self._filter_chips.items():
                chip.set_text(labels.get(key, key))
        elif self.mode == "result":
            errors = 0
            exists = 0
            ok = 0
            for row in self._all_items:
                status = str(row.get("status") or "")
                status_l = status.lower()
                if status_kind_from_text(status) in {"error", "ban"} or status_l in {"ошибка", "error"}:
                    errors += 1
                else:
                    ok += 1
                if status_l == "есть":
                    exists += 1
            labels = {
                "all": f"Все {len(self._all_items)}",
                "error": f"Ошибки {errors}",
                "ok": f"Ок {ok}",
                "exists": f"Есть {exists}",
            }
            for key, chip in self._filter_chips.items():
                chip.set_text(labels.get(key, key))

    def _schedule_render(self, *_args) -> None:
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(180, self._render)

    def _filtered(self) -> list[tuple[int, dict]]:
        query = self._search_var.get().strip().casefold()
        items = [
            (index, row)
            for index, row in enumerate(self._all_items)
            if self._passes_status(row) and self._passes_browser(row) and (not query or self._matches(row, query))
        ]
        if self._sort_column:
            items.sort(key=lambda pair: str(pair[1].get(self._sort_column, "")).casefold(), reverse=self._sort_reverse)
        return items

    def _render(self) -> None:
        self._filter_job = None
        self._hover_iid = None
        self.tree.delete(*self.tree.get_children())
        self._tree_to_row.clear()
        self._row_to_tree.clear()
        items = self._filtered()
        self._visible_items = [row for _, row in items]
        for offset, (index, row) in enumerate(items):
            self._insert_row(row, index, zebra=offset)
        self._update_count()
        self._place_empty()

    @staticmethod
    def _matches(row: dict, query: str) -> bool:
        return query in " ".join(str(value) for value in row.values()).casefold()

    def _insert_row(self, row: dict, index: int, zebra: int = 0) -> None:
        columns = self.CONSOLE_COLUMNS if self.mode == "console" else self.RESULT_COLUMNS
        row_id = self._row_id(row, index)
        checked = row_id in self._checked_ids
        status_key = "upload_status" if self.mode == "console" else "status"
        status_value = str(row.get(status_key) or "")
        kind = status_kind_from_text(status_value)
        values = []
        for column in columns:
            key = column[0]
            value = row.get(key, "")
            if key == "uuid":
                text = str(value or "")
                values.append(text if len(text) <= 18 else f"{text[:8]}…{text[-6:]}")
            elif key == status_key:
                values.append(self._format_status_cell(status_value, kind))
            elif key == "check_status":
                check_value = str(value or "").strip()
                values.append(
                    self._format_status_cell(check_value, check_status_kind(check_value)) if check_value else "—"
                )
            elif key == "check_error":
                error_text = str(value or "").strip()
                values.append(error_text if error_text and error_text != "—" else "—")
            else:
                values.append(value)
        tags = ("even" if zebra % 2 else "odd",)
        iid = self.tree.insert(
            "",
            tk.END,
            text="☑" if checked else ("☐" if self.show_checkboxes else ""),
            values=values,
            tags=tags,
        )
        self._tree_to_row[iid] = row
        self._row_to_tree[row_id] = iid

    @staticmethod
    def _format_status_cell(status: str, kind: str) -> str:
        marks = {
            "moderation": "●",
            "publication": "◆",
            "test": "▶",
            "ok": "●",
            "error": "●",
            "ban": "●",
            "unchecked": "○",
            "warn": "▲",
        }
        mark = marks.get(kind, "·")
        text = status.strip() or "—"
        return f"{mark}  {text}"

    def _update_count(self) -> None:
        visible = len(self._visible_items)
        total = len(self._all_items)
        self._count.configure(text=str(total) if visible == total else f"{visible} из {total}")

    def _place_empty(self) -> None:
        if self.tree.get_children():
            self._empty_host.place_forget()
            self.tree.grid()
        else:
            self.tree.grid_remove()
            # Center compact empty block in the available table area
            self._empty_host.place(relx=0.5, rely=0.42, anchor=tk.CENTER)

    def _sort(self, column: str) -> None:
        if self._sort_column == column:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_column = column
            self._sort_reverse = False
        self._render()

    def _on_click(self, event: tk.Event) -> None:
        if not self.show_checkboxes or self.tree.identify_region(event.x, event.y) != "tree":
            return
        iid = self.tree.identify_row(event.y)
        row = self._tree_to_row.get(iid)
        if row is None:
            return
        row_id = self._row_id(row)
        if row_id in self._checked_ids:
            self._checked_ids.remove(row_id)
            self.tree.item(iid, text="☐")
        else:
            self._checked_ids.add(row_id)
            self.tree.item(iid, text="☑")
        if self.on_check_change:
            self.on_check_change()

    def _toggle_all(self) -> None:
        visible_ids = {self._row_id(row) for row in self._visible_items}
        if visible_ids and visible_ids.issubset(self._checked_ids):
            self._checked_ids.difference_update(visible_ids)
        else:
            self._checked_ids.update(visible_ids)
        self._render()
        if self.on_check_change:
            self.on_check_change()

    def _on_uuid_tooltip(self, event: tk.Event) -> None:
        if self.mode != "console":
            return
        col = self.tree.identify_column(event.x)
        # #0 tree, #1 profile, #2 browser, #3 uuid
        if col != "#3":
            self._hide_uuid_tooltip()
            return
        iid = self.tree.identify_row(event.y)
        row = self._tree_to_row.get(iid or "")
        if not row:
            self._hide_uuid_tooltip()
            return
        full = str(row.get("uuid") or "")
        if not full or len(full) <= 18:
            self._hide_uuid_tooltip()
            return
        if full == self._uuid_tip_text and self._uuid_tip_win is not None:
            return
        self._uuid_tip_text = full
        if self._uuid_tip_job is not None:
            try:
                self.after_cancel(self._uuid_tip_job)
            except tk.TclError:
                pass
        x, y = event.x_root + 12, event.y_root + 14
        self._uuid_tip_job = self.after(220, lambda: self._show_uuid_tip(x, y, full))

    def _show_uuid_tip(self, x: int, y: int, text: str) -> None:
        self._uuid_tip_job = None
        self._hide_uuid_tooltip()
        tip = tk.Toplevel(self)
        tip.overrideredirect(True)
        tip.configure(bg=StyleManager.BORDER_SOFT)
        body = tk.Frame(tip, bg=StyleManager.BG_CARD_ELEVATED, padx=10, pady=6)
        body.pack(padx=1, pady=1)
        tk.Label(
            body,
            text=text,
            bg=StyleManager.BG_CARD_ELEVATED,
            fg=StyleManager.TEXT_PRIMARY,
            font=StyleManager.FONT_SMALL,
        ).pack()
        tip.geometry(f"+{x}+{y}")
        self._uuid_tip_win = tip

    def _hide_uuid_tooltip(self, _event=None) -> None:
        self._uuid_tip_text = ""
        if self._uuid_tip_job is not None:
            try:
                self.after_cancel(self._uuid_tip_job)
            except tk.TclError:
                pass
            self._uuid_tip_job = None
        if self._uuid_tip_win is not None:
            try:
                self._uuid_tip_win.destroy()
            except tk.TclError:
                pass
            self._uuid_tip_win = None

    def _on_double_click(self, event: tk.Event) -> None:
        if self.on_double_click is None:
            return
        iid = self.tree.identify_row(event.y)
        row = self._tree_to_row.get(iid)
        if row is not None:
            self.on_double_click(row)

    def _on_select(self, _event=None) -> None:
        if self.on_select is None:
            return
        items = self.get_selected_items()
        self.on_select(items[0] if items else None)


class DashboardAnalytics(ttk.Frame):
    """Bottom analytics strip used on the dashboard page."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=2)
        self.columnconfigure(2, weight=2)
        self.columnconfigure(3, weight=1)

        donut_card = StyleManager.card_frame(self, padx=12, pady=12)
        donut_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(donut_card, text="Соотношение статусов", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self.donut = DonutChart(donut_card, size=140)
        self.donut.pack(pady=8)

        line_card = StyleManager.card_frame(self, padx=12, pady=12)
        line_card.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        tk.Label(line_card, text="Проверки по дням", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self.line = LineChart(line_card, height=150)
        self.line.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        bar_card = StyleManager.card_frame(self, padx=12, pady=12)
        bar_card.grid(row=0, column=2, sticky="nsew", padx=(0, 8))
        tk.Label(bar_card, text="Динамика по месяцам", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self.bars = LineChart(bar_card, height=150)
        self.bars.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        avg_card = StyleManager.card_frame(self, padx=12, pady=12)
        avg_card.grid(row=0, column=3, sticky="nsew")
        tk.Label(avg_card, text="Среднее до модерации", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self.avg_value = tk.Label(avg_card, text="Нет данных", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_KPI)
        self.avg_value.pack(anchor="w", pady=(16, 4))
        self.avg_hint = tk.Label(
            avg_card,
            text="Среднее будет рассчитано после появления записей модерации.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=180,
            justify=tk.LEFT,
        )
        self.avg_hint.pack(anchor="w")

    def update_from_targets(self, targets: list, results: list | None = None) -> None:
        statuses = Counter()
        for target in targets:
            statuses[status_kind_from_text(getattr(target, "upload_status", "") or "")] += 1
        color_map = {
            "moderation": StyleManager.ACCENT_AMBER,
            "ok": StyleManager.ACCENT_EMERALD,
            "error": StyleManager.ACCENT_RED,
            "ban": StyleManager.ACCENT_RED,
            "unchecked": StyleManager.ACCENT_BLUE,
            "muted": StyleManager.TEXT_MUTED,
            "published": StyleManager.ACCENT_EMERALD,
            "warn": StyleManager.ACCENT_AMBER,
            "info": StyleManager.ACCENT_BLUE,
            "success": StyleManager.ACCENT_TEAL,
            "publication": StyleManager.ACCENT_PURPLE,
        }
        segments = [(key, float(count), color_map.get(key, StyleManager.TEXT_MUTED)) for key, count in statuses.items() if count]
        self.donut.set_data(segments, center_text=f"{len(targets)} всего")

        day_counts: Counter[str] = Counter()
        for result in results or []:
            checked = getattr(result, "checked_at", "") or ""
            try:
                day = datetime.strptime(checked[:16], "%d.%m.%Y %H:%M").strftime("%d.%m")
            except ValueError:
                try:
                    day = datetime.fromisoformat(checked.replace("Z", "")).strftime("%d.%m")
                except ValueError:
                    continue
            day_counts[day] += 1
        labels = sorted(day_counts.keys())[-7:]
        values = [float(day_counts[label]) for label in labels]
        self.line.set_data(labels, [("Проверки", values, StyleManager.ACCENT_TEAL)] if labels else [])

        month_counts: Counter[str] = Counter()
        for target in targets:
            raw = getattr(target, "moderation_sent_at", "") or getattr(target, "uploaded_at", "") or ""
            if len(raw) >= 7:
                month_counts[raw[3:10] if "." in raw[:5] else raw[:7]] += 1
        months = sorted(month_counts.keys())[-6:]
        self.bars.set_data(months, [("Консоли", [float(month_counts[m]) for m in months], StyleManager.ACCENT_PURPLE)] if months else [])
        if targets:
            self.avg_value.configure(text="0.0 дня", fg=StyleManager.ACCENT_AMBER)
            self.avg_hint.configure(text="На основе доступных дат модерации.")
        else:
            self.avg_value.configure(text="Нет данных", fg=StyleManager.TEXT_SECONDARY)
            self.avg_hint.configure(text="Среднее будет рассчитано после появления записей модерации.")
