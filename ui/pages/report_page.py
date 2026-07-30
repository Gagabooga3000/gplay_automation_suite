"""Daily work report page."""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog, ttk

from services.telegram_report import (
    DailyReport,
    default_work_times,
    format_daily_report,
    format_worked_duration,
    load_report_draft,
    load_telegram_config,
    save_report_draft,
    save_telegram_config,
    send_report_message,
)

from ..components import DarkScrollbar
from ..theme import SoftButton, StyleManager, ToastNotification


class ReportPage(ttk.Frame):
    def __init__(self, parent: tk.Misc, app) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.app = app
        self._tasks: list[str] = []
        self._task_widgets: list[tuple[tk.Frame, tk.StringVar]] = []
        self._sending = False

        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)

        left = StyleManager.card_frame(self, padx=18, pady=18)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.columnconfigure(1, weight=1)
        left.rowconfigure(8, weight=1)

        tk.Label(left, text="Ежедневный отчёт", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        tk.Label(
            left,
            text="Заполните смену и задачи, затем отправьте в группу от своего Telegram-аккаунта.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_SMALL,
            wraplength=560,
            justify=tk.LEFT,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 14))

        self.date_var = tk.StringVar()
        self.employee_var = tk.StringVar()
        self.format_var = tk.StringVar()
        self.start_var = tk.StringVar()
        self.end_var = tk.StringVar()
        self.worked_var = tk.StringVar(value="—")

        self._add_field(left, 2, "Дата", self.date_var)
        self._add_field(left, 3, "Сотрудник", self.employee_var)
        tk.Label(left, text="Формат работы", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=4, column=0, sticky="w", pady=5
        )
        ttk.Combobox(left, textvariable=self.format_var, values=("офис", "удаленно"), state="readonly", width=24).grid(
            row=4, column=1, sticky="w", padx=(12, 0), pady=5
        )
        self._add_field(left, 5, "Начало", self.start_var)
        self._add_field(left, 6, "Конец", self.end_var)
        tk.Label(left, text="Отработано", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=7, column=0, sticky="w", pady=5
        )
        tk.Label(
            left,
            textvariable=self.worked_var,
            bg=StyleManager.BG_CARD,
            fg=StyleManager.ACCENT_EMERALD,
            font=(StyleManager.FONT_FAMILY, 12, "bold"),
        ).grid(row=7, column=1, sticky="w", padx=(12, 0), pady=5)

        tasks_card = tk.Frame(left, bg=StyleManager.SURFACE_2, highlightthickness=1, highlightbackground=StyleManager.BORDER_SOFT, padx=12, pady=12)
        tasks_card.grid(row=8, column=0, columnspan=2, sticky="nsew", pady=(14, 0))
        tasks_card.columnconfigure(0, weight=1)
        tasks_card.rowconfigure(1, weight=1)
        head = tk.Frame(tasks_card, bg=StyleManager.SURFACE_2)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(head, text="Движение по задачам", bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT, font=("Segoe UI", 11, "bold")).pack(side=tk.LEFT)
        SoftButton(head, text="+ Добавить", style="Secondary.TButton", command=self._add_task).pack(side=tk.RIGHT)

        list_wrap = tk.Frame(tasks_card, bg=StyleManager.SURFACE_2)
        list_wrap.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        list_wrap.columnconfigure(0, weight=1)
        list_wrap.rowconfigure(0, weight=1)
        self._tasks_canvas = tk.Canvas(list_wrap, bg=StyleManager.SURFACE_2, highlightthickness=0, bd=0, height=220)
        bar = DarkScrollbar(list_wrap, orient=tk.VERTICAL, command=self._tasks_canvas.yview)
        self._tasks_canvas.configure(yscrollcommand=bar.set)
        self._tasks_canvas.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self._tasks_host = tk.Frame(self._tasks_canvas, bg=StyleManager.SURFACE_2)
        self._tasks_window = self._tasks_canvas.create_window((0, 0), window=self._tasks_host, anchor="nw")
        self._tasks_host.bind("<Configure>", lambda _e: self._tasks_canvas.configure(scrollregion=self._tasks_canvas.bbox("all")))
        self._tasks_canvas.bind("<Configure>", lambda e: self._tasks_canvas.itemconfigure(self._tasks_window, width=e.width))

        actions = tk.Frame(left, bg=StyleManager.BG_CARD)
        actions.grid(row=9, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        SoftButton(actions, text="Сохранить черновик", style="Secondary.TButton", command=self._save_draft).pack(side=tk.LEFT)
        SoftButton(actions, text="Очистить задачи", style="Ghost.TButton", command=self._clear_tasks).pack(side=tk.LEFT, padx=(8, 0))
        self._send_button = SoftButton(actions, text="Отправить в Telegram", style="Accent.TButton", command=self._send_report)
        self._send_button.pack(side=tk.RIGHT)

        right = StyleManager.card_frame(self, padx=16, pady=16)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        tk.Label(right, text="Предпросмотр", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, sticky="w")
        self._preview = StyleManager.text_widget(right, wrap=tk.WORD, font=("Segoe UI", 11))
        self._preview.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        self._preview.configure(state="disabled")
        SoftButton(right, text="Обновить предпросмотр", style="Ghost.TButton", command=self._refresh_preview).grid(row=2, column=0, sticky="ew", pady=(10, 0))

        for var in (self.start_var, self.end_var, self.date_var, self.employee_var, self.format_var):
            var.trace_add("write", lambda *_: self._on_meta_change())

        self.reload_from_storage()

    def _add_field(self, parent: tk.Misc, row: int, label: str, variable: tk.StringVar) -> None:
        tk.Label(parent, text=label, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=row, column=0, sticky="w", pady=5
        )
        entry = StyleManager.entry_widget(parent, textvariable=variable)
        entry.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5, ipady=4)
        try:
            self.app._bind_clipboard_entry(entry)
        except Exception:
            pass

    def reload_from_storage(self) -> None:
        cfg = load_telegram_config()
        draft = load_report_draft()
        today = datetime.now().strftime("%d.%m.%Y")
        self.date_var.set(str(draft.get("date") or today))
        self.employee_var.set(str(draft.get("employee") or cfg.get("employee_name") or "Павел"))
        fmt = str(draft.get("work_format") or cfg.get("work_format") or "офис")
        self.format_var.set(fmt if fmt in {"офис", "удаленно"} else "офис")

        draft_date = str(draft.get("date") or "")
        if draft_date == today and draft.get("start_time") and draft.get("end_time"):
            self.start_var.set(str(draft.get("start_time")))
            self.end_var.set(str(draft.get("end_time")))
        else:
            start, end = default_work_times()
            self.start_var.set(start)
            self.end_var.set(end)

        self._tasks = [str(item) for item in (draft.get("tasks") or []) if str(item).strip()]
        self._rebuild_tasks()
        self._on_meta_change()

    def _on_meta_change(self) -> None:
        self.worked_var.set(format_worked_duration(self.start_var.get(), self.end_var.get()))
        self._refresh_preview()

    def _collect_tasks(self) -> list[str]:
        return [var.get().strip() for _, var in self._task_widgets if var.get().strip()]

    def _rebuild_tasks(self) -> None:
        for child in self._tasks_host.winfo_children():
            child.destroy()
        self._task_widgets.clear()
        items = self._tasks or [""]
        for index, text in enumerate(items, 1):
            self._append_task_row(index, text)
        if not self._tasks:
            self._tasks = [""]

    def _append_task_row(self, index: int, text: str = "") -> None:
        row = tk.Frame(self._tasks_host, bg=StyleManager.SURFACE_2)
        row.pack(fill=tk.X, pady=4)
        tk.Label(row, text=f"{index}.", bg=StyleManager.SURFACE_2, fg=StyleManager.TEXT_MUTED, width=3, anchor="e").pack(side=tk.LEFT)
        var = tk.StringVar(value=text)
        entry = StyleManager.entry_widget(row, textvariable=var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 8), ipady=4)
        var.trace_add("write", lambda *_: self._refresh_preview())
        SoftButton(row, text="×", style="Ghost.TButton", command=lambda r=row: self._remove_task_row(r)).pack(side=tk.RIGHT)
        self._task_widgets.append((row, var))
        try:
            self.app._bind_clipboard_entry(entry)
        except Exception:
            pass

    def _add_task(self) -> None:
        self._tasks = self._collect_tasks()
        self._tasks.append("")
        self._rebuild_tasks()
        self._refresh_preview()

    def _remove_task_row(self, row: tk.Frame) -> None:
        kept = []
        for widget, var in self._task_widgets:
            if widget is row:
                continue
            kept.append(var.get())
        self._tasks = kept or [""]
        self._rebuild_tasks()
        self._refresh_preview()

    def _clear_tasks(self) -> None:
        self._tasks = [""]
        self._rebuild_tasks()
        self._refresh_preview()

    def _build_report(self) -> DailyReport:
        return DailyReport(
            date=self.date_var.get().strip() or datetime.now().strftime("%d.%m.%Y"),
            employee=self.employee_var.get().strip() or "Павел",
            work_format=self.format_var.get().strip() or "офис",
            start_time=self.start_var.get().strip() or "00:00",
            end_time=self.end_var.get().strip() or "00:00",
            tasks=self._collect_tasks(),
        )

    def _refresh_preview(self) -> None:
        text = format_daily_report(self._build_report())
        self._preview.configure(state="normal")
        self._preview.delete("1.0", tk.END)
        self._preview.insert("1.0", text)
        self._preview.configure(state="disabled")

    def _save_draft(self, *, silent: bool = False) -> None:
        report = self._build_report()
        save_report_draft(
            {
                "date": report.date,
                "employee": report.employee,
                "work_format": report.work_format,
                "start_time": report.start_time,
                "end_time": report.end_time,
                "tasks": report.tasks,
            }
        )
        save_telegram_config({"employee_name": report.employee, "work_format": report.work_format})
        if not silent:
            ToastNotification.show(self.app, "Черновик отчёта сохранён", kind="success")

    def _send_report(self) -> None:
        if self._sending:
            return
        report = self._build_report()
        if not report.tasks:
            messagebox.showwarning("Отчёт", "Добавьте хотя бы одну задачу.", parent=self.app)
            return
        text = format_daily_report(report)
        self._save_draft(silent=True)
        self._sending = True
        self._send_button.configure(state="disabled", text="Отправка…")

        def worker() -> None:
            try:
                message = send_report_message(text)
                self.app.after(0, lambda: self._on_send_done(True, message))
            except Exception as error:
                self.app.after(0, lambda err=str(error): self._on_send_done(False, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_send_done(self, ok: bool, message: str) -> None:
        self._sending = False
        self._send_button.configure(state="normal", text="Отправить в Telegram")
        if ok:
            ToastNotification.show(self.app, message, kind="success")
        else:
            messagebox.showerror("Telegram", message, parent=self.app)
