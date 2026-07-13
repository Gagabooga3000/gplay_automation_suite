from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import ttk

from .theme import StyleManager


class StatCardsBar(ttk.Frame):
    def __init__(self, parent: tk.Misc, cards: Iterable[tuple[str, str]]) -> None:
        super().__init__(parent, style="Root.TFrame")
        self._values: dict[str, tk.Label] = {}
        cards = list(cards)
        for column, (key, label) in enumerate(cards):
            self.columnconfigure(column, weight=1, uniform="stats")
            card = tk.Frame(
                self,
                bg=StyleManager.BG_CARD,
                highlightthickness=1,
                highlightbackground=StyleManager.BORDER,
                padx=15,
                pady=12,
            )
            card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 7, 0))
            tk.Label(
                card,
                text=label,
                bg=StyleManager.BG_CARD,
                fg=StyleManager.TEXT_MUTED,
                font=StyleManager.FONT_SMALL,
                anchor="w",
            ).pack(fill=tk.X)
            value = tk.Label(
                card,
                text="0",
                bg=StyleManager.BG_CARD,
                fg=StyleManager.TEXT,
                font=StyleManager.FONT_VALUE,
                anchor="w",
            )
            value.pack(fill=tk.X, pady=(4, 0))
            self._values[key] = value

    def set_values(self, values: dict[str, object]) -> None:
        for key, label in self._values.items():
            label.configure(text=str(values.get(key, 0)))


class DashboardList(ttk.Frame):
    CONSOLE_COLUMNS = (
        ("profile", "Профиль", 180, False),
        ("uuid", "Octo UUID", 210, False),
        ("upload_status", "Статус", 130, False),
        ("octo", "Octo", 190, False),
        ("uploaded_at", "Залито", 135, False),
        ("last_checked_at", "Проверено", 145, False),
    )
    RESULT_COLUMNS = (
        ("profile", "Профиль", 170, False),
        ("status", "Итог", 80, False),
        ("apps", "Приложения", 340, True),
        ("error", "Ошибка", 220, True),
        ("checked_at", "Проверено", 145, False),
    )

    def __init__(
        self,
        parent: tk.Misc,
        *,
        mode: str,
        show_checkboxes: bool = False,
        empty_text: str = "Нет данных",
        on_double_click: Callable[[dict], None] | None = None,
    ) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.mode = mode
        self.show_checkboxes = show_checkboxes
        self.empty_text = empty_text
        self.on_double_click = on_double_click
        self._all_items: list[dict] = []
        self._visible_items: list[dict] = []
        self._checked_ids: set[str] = set()
        self._tree_to_row: dict[str, dict] = {}
        self._row_to_tree: dict[str, str] = {}
        self._sort_column = ""
        self._sort_reverse = False
        self._filter_job: str | None = None

        toolbar = ttk.Frame(self, style="Card.TFrame")
        toolbar.pack(fill=tk.X, pady=(0, 9))
        self._search_var = tk.StringVar()
        search = StyleManager.entry_widget(toolbar, textvariable=self._search_var)
        search.pack(side=tk.LEFT, fill=tk.X, expand=True)
        search.insert(0, "")
        self._search_var.trace_add("write", self._schedule_render)
        self._count = ttk.Label(toolbar, text="0", style="CardMuted.TLabel")
        self._count.pack(side=tk.RIGHT, padx=(10, 0))
        if show_checkboxes:
            ttk.Button(toolbar, text="Выбрать все", style="Secondary.TButton", command=self._toggle_all).pack(side=tk.RIGHT, padx=(8, 0))

        columns = self.CONSOLE_COLUMNS if mode == "console" else self.RESULT_COLUMNS
        table = ttk.Frame(self, style="Card.TFrame")
        table.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="✓" if show_checkboxes else "", anchor=tk.CENTER)
        self.tree.column("#0", width=40 if show_checkboxes else 8, minwidth=8, stretch=False, anchor=tk.CENTER)
        for key, title, width, stretch in columns:
            self.tree.heading(key, text=title, command=lambda value=key: self._sort(value))
            self.tree.column(key, width=width, minwidth=65, stretch=stretch, anchor=tk.W)

        ybar = ttk.Scrollbar(table, orient=tk.VERTICAL, command=self.tree.yview)
        xbar = ttk.Scrollbar(table, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)

        self._empty = tk.Label(
            table,
            text=empty_text,
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT,
            justify=tk.CENTER,
            wraplength=420,
        )
        self.tree.bind("<Button-1>", self._on_click, add=True)
        self.tree.bind("<Double-1>", self._on_double_click, add=True)

    @staticmethod
    def _row_id(row: dict, fallback: int = 0) -> str:
        return str(row.get("id") or row.get("profile") or fallback)

    def set_data(self, items: Iterable[dict]) -> None:
        self._all_items = [dict(item) for item in items]
        valid = {self._row_id(row, index) for index, row in enumerate(self._all_items)}
        self._checked_ids.intersection_update(valid)
        self._render()

    def append_item(self, item: dict) -> None:
        self._all_items.append(dict(item))
        query = self._search_var.get().strip().casefold()
        if not query or self._matches(item, query):
            self._insert_row(dict(item), len(self._all_items) - 1)
            self._visible_items.append(dict(item))
        self._update_count()
        self._place_empty()

    def patch_row(self, row_id: str, **values: object) -> None:
        row_id = str(row_id)
        changed = False
        for index, row in enumerate(self._all_items):
            if self._row_id(row, index) == row_id:
                row.update(values)
                changed = True
                break
        if changed:
            query = self._search_var.get().strip().casefold()
            if query or self._sort_column in values:
                self._render()
                return
            iid = self._row_to_tree.get(row_id)
            if iid and self.tree.exists(iid):
                columns = self.CONSOLE_COLUMNS if self.mode == "console" else self.RESULT_COLUMNS
                self.tree.item(iid, values=[row.get(column[0], "") for column in columns])

    def get_checked_items(self) -> list[dict]:
        return [row for index, row in enumerate(self._all_items) if self._row_id(row, index) in self._checked_ids]

    def get_selected_items(self) -> list[dict]:
        rows: list[dict] = []
        for item_id in self.tree.selection():
            row = self._tree_to_row.get(item_id)
            if row is not None:
                rows.append(row)
        return rows

    def _schedule_render(self, *_args) -> None:
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(180, self._render)

    def _render(self) -> None:
        self._filter_job = None
        self.tree.delete(*self.tree.get_children())
        self._tree_to_row.clear()
        self._row_to_tree.clear()
        query = self._search_var.get().strip().casefold()
        items = [(index, row) for index, row in enumerate(self._all_items) if not query or self._matches(row, query)]
        if self._sort_column:
            items.sort(key=lambda pair: str(pair[1].get(self._sort_column, "")).casefold(), reverse=self._sort_reverse)
        self._visible_items = [row for _, row in items]
        for index, row in items:
            self._insert_row(row, index)
        self._update_count()
        self._place_empty()

    @staticmethod
    def _matches(row: dict, query: str) -> bool:
        return query in " ".join(str(value) for value in row.values()).casefold()

    def _insert_row(self, row: dict, index: int) -> None:
        columns = self.CONSOLE_COLUMNS if self.mode == "console" else self.RESULT_COLUMNS
        row_id = self._row_id(row, index)
        checked = row_id in self._checked_ids
        iid = self.tree.insert(
            "",
            tk.END,
            text="☑" if checked else ("☐" if self.show_checkboxes else ""),
            values=[row.get(column[0], "") for column in columns],
        )
        self._tree_to_row[iid] = row
        self._row_to_tree[row_id] = iid

    def _update_count(self) -> None:
        visible = len(self.tree.get_children())
        total = len(self._all_items)
        self._count.configure(text=str(total) if visible == total else f"{visible} из {total}")

    def _place_empty(self) -> None:
        if self.tree.get_children():
            self._empty.place_forget()
        else:
            self._empty.place(relx=0.5, rely=0.48, anchor=tk.CENTER)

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

    def _toggle_all(self) -> None:
        visible_ids = {self._row_id(row) for row in self._visible_items}
        if visible_ids and visible_ids.issubset(self._checked_ids):
            self._checked_ids.difference_update(visible_ids)
        else:
            self._checked_ids.update(visible_ids)
        self._render()

    def _on_double_click(self, event: tk.Event) -> None:
        if self.on_double_click is None:
            return
        iid = self.tree.identify_row(event.y)
        row = self._tree_to_row.get(iid)
        if row is not None:
            self.on_double_click(row)
