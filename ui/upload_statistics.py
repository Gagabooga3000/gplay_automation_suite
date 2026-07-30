"""Efficiency dashboard statistics panel (CRM /admin/efficiency-dashboard)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import date, datetime
from tkinter import ttk

from services.efficiency import (
    GRANULARITIES,
    PRESETS,
    EfficiencyDashboard,
    format_period_label,
    period_for_preset,
)
from .components import DarkScrollbar, FilterChip, SegmentedTabs
from .theme import SoftButton, StyleManager


def _parse_iso_date(value: str) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _to_iso(value: str | date) -> str:
    if isinstance(value, date):
        return value.isoformat()
    parsed = _parse_iso_date(str(value))
    return parsed.isoformat() if parsed else str(value or "").strip()


def _to_display(value: str | date) -> str:
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    parsed = _parse_iso_date(str(value))
    return parsed.strftime("%d.%m.%Y") if parsed else str(value or "")


class UploadStatisticsPanel(ttk.Frame):
    """CRM efficiency dashboard embedded in the Statistics tab."""

    def __init__(
        self,
        parent: tk.Misc,
        dashboard: EfficiencyDashboard | dict | None = None,
        *,
        source_text: str = "",
        on_reload: Callable[[str, str, str], None] | None = None,
        on_open_report: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.on_reload = on_reload
        self.on_open_report = on_open_report
        self.source_text = source_text
        self.dashboard = EfficiencyDashboard.from_dict(dashboard) if isinstance(dashboard, dict) else dashboard
        self._preset = "month"
        self._preset_chips: dict[str, FilterChip] = {}
        self._block_trees: dict[str, ttk.Treeview] = {}

        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        shell = tk.Frame(self, bg=StyleManager.BG_ROOT)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.rowconfigure(0, weight=1)
        shell.columnconfigure(0, weight=1)

        self._page_canvas = tk.Canvas(shell, bg=StyleManager.BG_ROOT, highlightthickness=0, bd=0)
        page_bar = ttk.Scrollbar(shell, orient=tk.VERTICAL, command=self._page_canvas.yview)
        self._page_canvas.configure(yscrollcommand=page_bar.set)
        self._page_canvas.grid(row=0, column=0, sticky="nsew")
        page_bar.grid(row=0, column=1, sticky="ns")

        self._body = ttk.Frame(self._page_canvas, style="Root.TFrame")
        self._page_window = self._page_canvas.create_window((0, 0), window=self._body, anchor="nw")
        self._body.bind("<Configure>", lambda _e: self._page_canvas.configure(scrollregion=self._page_canvas.bbox("all")))
        self._page_canvas.bind("<Configure>", lambda e: self._page_canvas.itemconfigure(self._page_window, width=e.width))
        self._bind_page_wheel(self._page_canvas)
        self._bind_page_wheel(self._body)
        self.bind("<Enter>", self._activate_page_wheel)
        self.bind("<Leave>", self._deactivate_page_wheel)

        header = ttk.Frame(self._body, style="Root.TFrame")
        header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(header, text="Дашборд эффективности", style="Title.TLabel").pack(anchor="w")
        self.subtitle_label = ttk.Label(header, text=source_text or "Данные только с CRM efficiency-dashboard.", style="Muted.TLabel")
        self.subtitle_label.pack(anchor="w", pady=(4, 0))

        controls = StyleManager.card_frame(self._body, padx=12, pady=10)
        controls.pack(fill=tk.X, pady=(0, 12))

        presets = tk.Frame(controls, bg=StyleManager.BG_CARD)
        presets.pack(fill=tk.X)
        for key, label in PRESETS:
            chip = FilterChip(
                presets,
                label,
                active=key == self._preset,
                color=StyleManager.ACCENT_TEAL,
                command=lambda k=key: self._apply_preset(k),
            )
            chip.pack(side=tk.LEFT, padx=(0, 6))
            self._preset_chips[key] = chip

        row = tk.Frame(controls, bg=StyleManager.BG_CARD)
        row.pack(fill=tk.X, pady=(10, 0))
        tk.Label(row, text="С", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT)
        self.from_var = tk.StringVar()
        self.until_var = tk.StringVar()
        self.granularity_var = tk.StringVar(value="По дням")
        from_entry = StyleManager.entry_widget(row, textvariable=self.from_var, width=12)
        from_entry.pack(side=tk.LEFT, padx=(6, 10), ipady=3)
        tk.Label(row, text="по", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT)
        until_entry = StyleManager.entry_widget(row, textvariable=self.until_var, width=12)
        until_entry.pack(side=tk.LEFT, padx=(6, 10), ipady=3)
        tk.Label(row, text="Детализация", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL).pack(
            side=tk.LEFT, padx=(8, 6)
        )
        self.granularity_box = ttk.Combobox(
            row,
            textvariable=self.granularity_var,
            values=[label for _, label in GRANULARITIES],
            state="readonly",
            width=14,
        )
        self.granularity_box.pack(side=tk.LEFT)
        SoftButton(row, text="Показать", style="Primary.TButton", command=self._reload_custom).pack(side=tk.LEFT, padx=(10, 0))
        SoftButton(row, text="Обновить", style="Secondary.TButton", command=self._reload_current).pack(side=tk.LEFT, padx=(6, 0))
        SoftButton(row, text="Сформировать отчёт", style="Accent.TButton", command=self._open_report).pack(
            side=tk.RIGHT
        )

        self.period_label = tk.Label(
            controls,
            text="",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_SMALL,
            anchor="w",
            justify=tk.LEFT,
        )
        self.period_label.pack(fill=tk.X, pady=(10, 0))

        self.cards_host = tk.Frame(self._body, bg=StyleManager.BG_ROOT)
        self.cards_host.pack(fill=tk.X, pady=(0, 12))

        tables_card = StyleManager.card_frame(self._body, padx=10, pady=10)
        tables_card.pack(fill=tk.BOTH, expand=True, pady=(0, 12))
        self._tables_card = tables_card
        tk.Label(
            tables_card,
            text="Динамика по статусам",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT,
            font=StyleManager.FONT_CARD_TITLE,
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 8))
        self.notebook = SegmentedTabs(tables_card, bg=StyleManager.BG_CARD)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        if self.dashboard is not None:
            self.set_dashboard(self.dashboard, source_text=source_text)
        else:
            start, end = period_for_preset("month")
            self.from_var.set(_to_display(start))
            self.until_var.set(_to_display(end))

    def set_dataset(self, dashboard: EfficiencyDashboard | dict | list | None, source_text: str = "") -> None:
        """Compatibility wrapper used by app.py."""
        if isinstance(dashboard, list):
            # Legacy upload-records payload — ignore, wait for efficiency reload.
            if source_text:
                self.subtitle_label.configure(text=source_text)
            return
        self.set_dashboard(dashboard, source_text=source_text)

    def set_dashboard(self, dashboard: EfficiencyDashboard | dict | None, source_text: str = "") -> None:
        if isinstance(dashboard, dict):
            dashboard = EfficiencyDashboard.from_dict(dashboard)
        self.dashboard = dashboard
        if source_text:
            self.source_text = source_text
            self.subtitle_label.configure(text=source_text)
        if dashboard is None:
            return

        self.from_var.set(_to_display(dashboard.date_from))
        self.until_var.set(_to_display(dashboard.date_until))
        gran_label = next((label for key, label in GRANULARITIES if key == dashboard.granularity), "По дням")
        self.granularity_var.set(gran_label)
        period = dashboard.period_label or format_period_label(dashboard.date_from, dashboard.date_until)
        period = period.replace("Период:", "").strip()
        # CRM period text may already include the transitions note
        if "переходы" in period.casefold():
            self.period_label.configure(text=f"Период: {period}")
        else:
            self.period_label.configure(
                text=f"Период: {period} · переходы в операционные статусы (уникальные консоли)"
            )
        self._render_cards(dashboard)
        self._render_blocks(dashboard)

    def _render_cards(self, dashboard: EfficiencyDashboard) -> None:
        for child in self.cards_host.winfo_children():
            child.destroy()
        if not dashboard.cards:
            tk.Label(
                self.cards_host,
                text="Нет итоговых карточек за выбранный период",
                bg=StyleManager.BG_ROOT,
                fg=StyleManager.TEXT_MUTED,
            ).pack(anchor="w")
            return

        grid = tk.Frame(self.cards_host, bg=StyleManager.BG_ROOT)
        grid.pack(fill=tk.X)
        columns = min(4, max(1, len(dashboard.cards)))
        for index in range(columns):
            grid.columnconfigure(index, weight=1, uniform="eff_cards")

        for index, card in enumerate(dashboard.cards):
            frame = StyleManager.card_frame(grid, padx=12, pady=10, elevated=True)
            frame.grid(row=index // columns, column=index % columns, sticky="nsew", padx=(0 if index % columns == 0 else 8, 0), pady=(0, 8))
            tk.Label(frame, text=card.label, bg=StyleManager.BG_CARD_ELEVATED, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE, anchor="w").pack(
                fill=tk.X
            )
            metrics = tk.Frame(frame, bg=StyleManager.BG_CARD_ELEVATED)
            metrics.pack(fill=tk.X, pady=(8, 0))
            for item in card.items:
                cell = tk.Frame(metrics, bg=StyleManager.BG_SURFACE, padx=8, pady=6)
                cell.pack(side=tk.LEFT, padx=(0, 6), pady=2)
                color = item.color or StyleManager.ACCENT_TEAL
                tk.Label(cell, text=str(item.value), bg=StyleManager.BG_SURFACE, fg=color, font=("Segoe UI", 14, "bold")).pack(anchor="w")
                tk.Label(cell, text=item.label, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY).pack(anchor="w")

    def _render_blocks(self, dashboard: EfficiencyDashboard) -> None:
        if getattr(self, "notebook", None) is not None:
            try:
                self.notebook.destroy()
            except tk.TclError:
                pass
        self.notebook = SegmentedTabs(self._tables_card, bg=StyleManager.BG_CARD)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self._block_trees.clear()

        buckets = list(dashboard.buckets)
        if not buckets and dashboard.blocks:
            keys: list[str] = []
            for series in dashboard.blocks[0].series:
                for key in series.values:
                    if key not in keys:
                        keys.append(key)
            from services.efficiency import EfficiencyBucket

            buckets = [
                EfficiencyBucket(
                    key=key,
                    label=key[8:] if len(key) >= 10 and key[4] == "-" else key,
                )
                for key in keys
            ]

        if not dashboard.blocks:
            empty = ttk.Frame(self.notebook.body, style="Card.TFrame", padding=16)
            self.notebook.add("empty", "Нет данных", empty)
            ttk.Label(empty, text="За выбранный период нет рядов статусов.", style="Muted.TLabel").pack(anchor="w")
            return

        for block in dashboard.blocks:
            frame = ttk.Frame(self.notebook.body, style="Card.TFrame")
            tab_key = block.key or block.label
            short = block.label.replace(" — статусы", "").replace(" — даты CRM", "")
            self.notebook.add(tab_key, short[:28], frame)
            frame.rowconfigure(0, weight=1)
            frame.columnconfigure(0, weight=1)

            columns = ["day", *[series.key for series in block.series]]
            headings = ["Дата", *[series.label for series in block.series]]
            tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
            for column, heading in zip(columns, headings):
                tree.heading(column, text=heading)
                tree.column(column, width=110 if column == "day" else 90, minwidth=70, anchor=tk.CENTER if column != "day" else tk.W)
            ybar = DarkScrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
            xbar = DarkScrollbar(frame, orient=tk.HORIZONTAL, command=tree.xview)
            tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
            tree.grid(row=0, column=0, sticky="nsew")
            ybar.grid(row=0, column=1, sticky="ns")
            xbar.grid(row=1, column=0, sticky="ew")

            value_maps = {series.key: series.values for series in block.series}
            for bucket in buckets:
                values = [bucket.label]
                for series in block.series:
                    number = value_maps.get(series.key, {}).get(bucket.key, 0)
                    values.append(str(number) if number else "")
                tree.insert("", tk.END, values=values)
            self._block_trees[tab_key] = tree

        if dashboard.blocks:
            self.notebook.select(dashboard.blocks[0].key or dashboard.blocks[0].label)

    def _granularity_key(self) -> str:
        label = self.granularity_var.get()
        return next((key for key, text in GRANULARITIES if text == label), "day")

    def _apply_preset(self, preset: str) -> None:
        self._preset = preset
        for key, chip in self._preset_chips.items():
            chip.set_active(key == preset)
        start, end = period_for_preset(preset)
        self.from_var.set(_to_display(start))
        self.until_var.set(_to_display(end))
        self._request_reload(_to_iso(start), _to_iso(end), self._granularity_key())

    def _reload_custom(self) -> None:
        start = _parse_iso_date(self.from_var.get())
        end = _parse_iso_date(self.until_var.get())
        if start is None or end is None:
            self.period_label.configure(text="Укажите даты в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД")
            return
        if end < start:
            start, end = end, start
        self._preset = "custom"
        for chip in self._preset_chips.values():
            chip.set_active(False)
        self._request_reload(_to_iso(start), _to_iso(end), self._granularity_key())

    def _reload_current(self) -> None:
        if self._preset in dict(PRESETS):
            self._apply_preset(self._preset)
            return
        self._reload_custom()

    def _request_reload(self, date_from: str, date_until: str, granularity: str) -> None:
        if self.on_reload is None:
            return
        self.on_reload(date_from, date_until, granularity)

    def _open_report(self) -> None:
        if self.on_open_report is not None:
            self.on_open_report()
            return
        from tkinter import messagebox

        messagebox.showinfo("Отчёт", "Отчёт доступен после загрузки статистики из приложения.")

    def _bind_page_wheel(self, widget: tk.Misc) -> None:
        widget.bind("<Enter>", lambda _e: self._activate_page_wheel(), add="+")
        widget.bind("<Leave>", lambda _e: None, add="+")

    def _activate_page_wheel(self, _event=None) -> None:
        self._page_canvas.bind_all("<MouseWheel>", self._on_page_wheel)

    def _deactivate_page_wheel(self, _event=None) -> None:
        self._page_canvas.unbind_all("<MouseWheel>")

    def _on_page_wheel(self, event) -> str:
        self._page_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        return "break"


class UploadStatisticsWindow(tk.Toplevel):
    """Optional standalone window wrapper."""

    def __init__(self, master: tk.Misc, dashboard: EfficiencyDashboard | dict | None = None, *, source_text: str = "") -> None:
        super().__init__(master)
        self.title("Дашборд эффективности")
        self.geometry("1180x780")
        self.configure(bg=StyleManager.BG_ROOT)
        panel = UploadStatisticsPanel(self, dashboard, source_text=source_text)
        panel.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
