"""Modal dialog: build copyable stats report for day / week / month."""

from __future__ import annotations

import threading
import tkinter as tk
from collections.abc import Callable
from datetime import date
from tkinter import ttk

from services.efficiency import EfficiencyDashboard
from services.stats_report import (
    format_full_stats_report,
    parse_date,
    period_for_anchor,
)
from ui.components import FilterChip
from ui.theme import SoftButton, StyleManager, ToastNotification


class StatsReportDialog(tk.Toplevel):
    """Pick period → load efficiency data → show formatted report with Copy."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        fetch_dashboard: Callable[[date, date], EfficiencyDashboard],
        get_geo_counts: Callable[[date, date], dict[str, int]] | None = None,
        initial_dashboard: EfficiencyDashboard | None = None,
    ) -> None:
        super().__init__(master)
        self.title("Отчёт по статистике")
        self.configure(bg=StyleManager.BG_ROOT)
        self.geometry("720x720")
        self.minsize(560, 520)
        self.transient(master.winfo_toplevel())
        self.grab_set()

        self._fetch_dashboard = fetch_dashboard
        self._get_geo_counts = get_geo_counts
        self._mode = "week"
        self._mode_chips: dict[str, FilterChip] = {}
        self._busy = False
        self._report_text = ""

        shell = tk.Frame(self, bg=StyleManager.BG_ROOT, padx=16, pady=14)
        shell.pack(fill=tk.BOTH, expand=True)
        shell.rowconfigure(3, weight=1)
        shell.columnconfigure(0, weight=1)

        tk.Label(
            shell,
            text="Сводный отчёт",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT,
            font=StyleManager.FONT_SECTION_TITLE,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")
        tk.Label(
            shell,
            text="Баны · вышло приложений · в публикацию. Удобно копировать в Telegram / чат.",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_SMALL,
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", pady=(2, 10))

        controls = StyleManager.card_frame(shell, padx=12, pady=10, shrink=True)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 10))

        modes = tk.Frame(controls, bg=StyleManager.BG_CARD)
        modes.pack(fill=tk.X)
        tk.Label(
            modes,
            text="Период",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
        ).pack(side=tk.LEFT, padx=(0, 8))
        for key, label in (("day", "День"), ("week", "Неделя"), ("month", "Месяц")):
            chip = FilterChip(
                modes,
                label,
                active=key == self._mode,
                color=StyleManager.ACCENT_PURPLE,
                command=lambda k=key: self._set_mode(k),
            )
            chip.pack(side=tk.LEFT, padx=(0, 6))
            self._mode_chips[key] = chip

        row = tk.Frame(controls, bg=StyleManager.BG_CARD)
        row.pack(fill=tk.X, pady=(10, 0))
        tk.Label(
            row,
            text="Дата",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_SMALL,
        ).pack(side=tk.LEFT)
        self.date_var = tk.StringVar(value=date.today().strftime("%d.%m.%Y"))
        StyleManager.entry_widget(row, textvariable=self.date_var, width=12).pack(side=tk.LEFT, padx=(8, 10), ipady=3)
        self.period_hint = tk.Label(
            row,
            text="",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_TINY,
        )
        self.period_hint.pack(side=tk.LEFT, padx=(0, 10))
        SoftButton(row, text="Сформировать", style="Primary.TButton", command=self._generate).pack(side=tk.RIGHT)

        body = StyleManager.card_frame(shell, padx=10, pady=10)
        body.grid(row=3, column=0, sticky="nsew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        self.text = StyleManager.text_widget(body, wrap=tk.WORD, font=("Cascadia Mono", 11))
        self.text.grid(row=0, column=0, sticky="nsew")
        ybar = ttk.Scrollbar(body, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=self.text.yview)
        ybar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=ybar.set)

        actions = tk.Frame(shell, bg=StyleManager.BG_ROOT)
        actions.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.status_label = tk.Label(
            actions,
            text="",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            anchor="w",
        )
        self.status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        SoftButton(actions, text="Копировать", style="Accent.TButton", command=self._copy).pack(side=tk.RIGHT, padx=(8, 0))
        SoftButton(actions, text="Закрыть", style="Ghost.TButton", command=self.destroy).pack(side=tk.RIGHT)

        self._update_period_hint()
        self.date_var.trace_add("write", lambda *_: self._update_period_hint())

        if initial_dashboard is not None:
            self._render_from_dashboard(initial_dashboard)
        else:
            self._set_text("Выберите период и нажмите «Сформировать».")

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(60, lambda: self.lift())

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        for key, chip in self._mode_chips.items():
            chip.set_active(key == mode)
        self._update_period_hint()

    def _resolve_period(self) -> tuple[date, date]:
        anchor = parse_date(self.date_var.get()) or date.today()
        return period_for_anchor(anchor, self._mode)

    def _update_period_hint(self) -> None:
        start, end = self._resolve_period()
        if start == end:
            self.period_hint.configure(text=f"→ {start.strftime('%d.%m.%Y')}")
        else:
            self.period_hint.configure(text=f"→ {start.strftime('%d.%m.%Y')} – {end.strftime('%d.%m.%Y')}")

    def _set_text(self, value: str) -> None:
        self._report_text = value
        self.text.configure(state="normal")
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", value)
        self.text.configure(state="normal")

    def _generate(self) -> None:
        if self._busy:
            return
        start, end = self._resolve_period()
        self._busy = True
        self.status_label.configure(text="Загрузка данных с CRM…")
        self._set_text("Формирую отчёт…\nПодождите, идёт запрос к efficiency-dashboard.")

        def worker() -> None:
            error: Exception | None = None
            dashboard: EfficiencyDashboard | None = None
            geo: dict[str, int] = {}
            try:
                dashboard = self._fetch_dashboard(start, end)
                if self._get_geo_counts is not None:
                    try:
                        geo = self._get_geo_counts(start, end) or {}
                    except Exception:
                        geo = {}
            except Exception as exc:
                error = exc

            def apply() -> None:
                self._busy = False
                if error is not None or dashboard is None:
                    self.status_label.configure(text="Ошибка загрузки")
                    self._set_text(f"Не удалось сформировать отчёт.\n\n{error}")
                    return
                self._render_from_dashboard(dashboard, geo_counts=geo, start=start, end=end)
                self.status_label.configure(text="Готово — можно копировать")

            try:
                self.after(0, apply)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _render_from_dashboard(
        self,
        dashboard: EfficiencyDashboard,
        *,
        geo_counts: dict[str, int] | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> None:
        if start is None or end is None:
            start, end = self._resolve_period()
        report = format_full_stats_report(dashboard, geo_counts=geo_counts, start=start, end=end)
        self._set_text(report)

    def _copy(self) -> None:
        text = self.text.get("1.0", tk.END).strip()
        if not text:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except tk.TclError:
            ToastNotification.show(self, "Не удалось скопировать", kind="error")
            return
        self.status_label.configure(text="Скопировано в буфер обмена")
        ToastNotification.show(self, "Отчёт скопирован", kind="success")
