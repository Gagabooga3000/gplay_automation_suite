"""Farm tab: registration consoles list, filters, selection."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from services.farm_consoles import REGISTRATION_STATUSES

from ..components import EmptyState, FilterChip
from ..icons import IconStore
from ..theme import SoftButton, StyleManager


class FarmList(ttk.Frame):
    COLUMNS = (
        ("profile", "Профиль", 160, True),
        ("geo", "GEO", 70, False),
        ("browser", "Браузер", 72, False),
        ("uuid", "Profile ID", 150, True),
        ("upload_status", "Статус", 140, False),
        ("email", "Почта", 170, True),
        ("assignee", "Ответственный", 110, False),
        ("octo", "Антидетект", 100, False),
    )

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_select: Callable[[dict | None], None] | None = None,
        on_check_change: Callable[[], None] | None = None,
        on_load: Callable[[], object] | None = None,
        icons: IconStore | None = None,
    ) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.on_select = on_select
        self.on_check_change = on_check_change
        self._icons = icons or IconStore()
        self._all_items: list[dict] = []
        self._checked_ids: set[str] = set()
        self._tree_to_row: dict[str, dict] = {}
        self._row_to_tree: dict[str, str] = {}
        self._status_filter = "all"
        self._filter_chips: dict[str, FilterChip] = {}
        self._hover_iid: str | None = None

        self.columnconfigure(0, weight=1)
        gap = 5
        row_i = 0

        filters = tk.Frame(self, bg=StyleManager.BG_CARD)
        filters.grid(row=row_i, column=0, sticky="ew", pady=(0, 4))
        row_i += 1
        for key, short, _label in REGISTRATION_STATUSES:
            chip = FilterChip(
                filters,
                short,
                active=key == "all",
                color=StyleManager.ACCENT_PURPLE if key == "all" else StyleManager.ACCENT_TEAL,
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
        self._search_var.trace_add("write", lambda *_: self._render())
        actions = tk.Frame(toolbar, bg=StyleManager.BG_CARD)
        actions.grid(row=0, column=1, sticky="e", padx=(gap, 0))
        SoftButton(actions, text="Выбрать все", style="Secondary.TButton", command=self._toggle_all).pack(side=tk.LEFT)
        self._count = tk.Label(
            actions, text="0", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY
        )
        self._count.pack(side=tk.LEFT, padx=(gap, 0))

        self._table = ttk.Frame(self, style="Card.TFrame")
        self._table.grid(row=row_i, column=0, sticky="nsew")
        self.rowconfigure(row_i, weight=1)
        self._empty_host = tk.Frame(self._table, bg=StyleManager.BG_CARD, height=168, width=400)
        self._empty_host.pack_propagate(False)
        self.tree = ttk.Treeview(
            self._table,
            columns=[c[0] for c in self.COLUMNS],
            show="tree headings",
            selectmode="extended",
        )
        self.tree.heading("#0", text="✓", anchor=tk.CENTER)
        self.tree.column("#0", width=40, minwidth=8, stretch=False, anchor=tk.CENTER)
        for key, title, width, stretch in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=60, stretch=stretch, anchor=tk.W)

        ybar = ttk.Scrollbar(self._table, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ybar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        self._table.rowconfigure(0, weight=1)
        self._table.columnconfigure(0, weight=1)

        self.tree.tag_configure("odd", background=StyleManager.BG_CARD, foreground=StyleManager.TEXT_PRIMARY)
        self.tree.tag_configure("even", background=StyleManager.BG_CARD_ALT, foreground=StyleManager.TEXT_PRIMARY)
        self.tree.tag_configure("hover", background=StyleManager.SURFACE_HOVER, foreground=StyleManager.TEXT_PRIMARY)

        self._empty = EmptyState(
            self._empty_host,
            title="Фарм пуст",
            description="Загрузите registration-consoles из CRM — профили появятся здесь.",
            icon="farm",
            icons=self._icons,
            primary_text="Загрузить фарм",
            primary_command=on_load,
            bg=StyleManager.BG_CARD,
        )
        self._empty.pack(expand=True, fill=tk.BOTH)
        self.tree.bind("<Button-1>", self._on_click, add=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select, add=True)
        self.tree.bind("<Motion>", self._on_hover, add=True)
        self.tree.bind("<Leave>", self._clear_hover, add=True)
        self._place_empty()

    @staticmethod
    def _row_id(row: dict, fallback: int = 0) -> str:
        return str(row.get("id") or row.get("profile") or fallback)

    def set_data(self, items: list[dict]) -> None:
        self._all_items = [dict(item) for item in items]
        valid = {self._row_id(row, index) for index, row in enumerate(self._all_items)}
        self._checked_ids.intersection_update(valid)
        self._render()
        if self.on_check_change:
            self.on_check_change()

    def get_checked_items(self) -> list[dict]:
        return [row for index, row in enumerate(self._all_items) if self._row_id(row, index) in self._checked_ids]

    def get_selected_items(self) -> list[dict]:
        rows: list[dict] = []
        for item_id in self.tree.selection():
            row = self._tree_to_row.get(item_id)
            if row is not None:
                rows.append(row)
        return rows

    def patch_row(self, row_id: str, **values: object) -> None:
        row_id = str(row_id)
        for index, row in enumerate(self._all_items):
            if self._row_id(row, index) == row_id:
                row.update(values)
                break
        self._render()

    def _set_status_filter(self, key: str) -> None:
        self._status_filter = key
        for chip_key, chip in self._filter_chips.items():
            chip.set_active(chip_key == key)
        self._render()

    def _passes_status(self, row: dict) -> bool:
        if self._status_filter == "all":
            return True
        key = str(row.get("status_key") or "").strip()
        if key:
            return key == self._status_filter
        # fallback: match label text
        wanted = ""
        for item_key, _short, label in REGISTRATION_STATUSES:
            if item_key == self._status_filter:
                wanted = label.casefold()
                break
        status = str(row.get("upload_status") or "").casefold()
        return bool(wanted and wanted in status)

    def _matches(self, row: dict, query: str) -> bool:
        blob = " ".join(
            str(row.get(key) or "")
            for key in ("id", "profile", "uuid", "email", "assignee", "upload_status", "geo", "notes")
        ).casefold()
        return query in blob

    def _place_empty(self) -> None:
        self.tree.grid_remove()
        self._empty_host.grid(row=0, column=0, sticky="nsew")

    def _place_tree(self) -> None:
        self._empty_host.grid_remove()
        self.tree.grid(row=0, column=0, sticky="nsew")

    def _render(self) -> None:
        query = self._search_var.get().strip().casefold()
        visible = [
            row
            for row in self._all_items
            if self._passes_status(row) and (not query or self._matches(row, query))
        ]
        self.tree.delete(*self.tree.get_children())
        self._tree_to_row.clear()
        self._row_to_tree.clear()
        if not visible:
            self._place_empty()
            self._count.configure(text="0")
            return
        self._place_tree()
        for index, row in enumerate(visible):
            row_id = self._row_id(row, index)
            values = []
            for key, _title, _w, _s in self.COLUMNS:
                value = row.get(key, "")
                if key == "uuid":
                    text = str(value or "")
                    values.append(text if len(text) <= 18 else f"{text[:8]}…{text[-6:]}")
                else:
                    values.append(value)
            checked = "☑" if row_id in self._checked_ids else "☐"
            iid = self.tree.insert(
                "",
                tk.END,
                text=checked,
                values=values,
                tags=("even" if index % 2 else "odd",),
            )
            self._tree_to_row[iid] = row
            self._row_to_tree[row_id] = iid
        self._count.configure(text=str(len(visible)))

    def _toggle_all(self) -> None:
        query = self._search_var.get().strip().casefold()
        visible_ids = {
            self._row_id(row, index)
            for index, row in enumerate(self._all_items)
            if self._passes_status(row) and (not query or self._matches(row, query))
        }
        if visible_ids and visible_ids.issubset(self._checked_ids):
            self._checked_ids.difference_update(visible_ids)
        else:
            self._checked_ids.update(visible_ids)
        self._render()
        if self.on_check_change:
            self.on_check_change()

    def _on_click(self, event: tk.Event) -> str | None:
        region = self.tree.identify("region", event.x, event.y)
        if region == "tree":
            iid = self.tree.identify_row(event.y)
            row = self._tree_to_row.get(iid or "")
            if row is None:
                return None
            row_id = self._row_id(row)
            if row_id in self._checked_ids:
                self._checked_ids.discard(row_id)
            else:
                self._checked_ids.add(row_id)
            self.tree.item(iid, text="☑" if row_id in self._checked_ids else "☐")
            if self.on_check_change:
                self.on_check_change()
            return "break"
        return None

    def _on_tree_select(self, _event=None) -> None:
        if not self.on_select:
            return
        selected = self.get_selected_items()
        self.on_select(selected[0] if selected else None)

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
