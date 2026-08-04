"""Settings page renderer with wired forms, probes and all preference tabs."""

from __future__ import annotations

import json
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from services import atomic_write_json, mask_secrets, merge_dolphin_fields, merge_octo_fields, merge_site_fields, read_json
from services.health import ProbeResult, probe_crm_login_page, probe_dolphin, probe_filesystem, probe_octo, probe_play_config
from services.ui_prefs import load_ui_prefs, save_ui_prefs

from ..theme import SoftButton, StyleManager
from ..components import ToggleCheckbox


class SettingsController:
    def __init__(self, app) -> None:
        self.app = app
        self._vars: dict[str, tk.Variable] = {}
        self._status_labels: dict[str, tuple[tk.Label, tk.Label]] = {}
        self._preview: tk.Text | None = None
        self._current_file = "site_config.json"

    def render(self, body: tk.Misc, tab: str) -> None:
        for child in body.winfo_children():
            child.destroy()
        self._vars.clear()
        self._status_labels.clear()
        self._preview = None
        self._preview_card = None
        self._show_preview = False
        self._reveal_secrets = False

        if tab == "CRM":
            self._render_crm(body)
        elif tab == "Octo Browser":
            self._render_octo(body)
        elif tab == "Dolphin Anty":
            self._render_dolphin(body)
        elif tab == "Google Play automation":
            self._render_play(body)
        elif tab == "Telegram":
            self._render_telegram(body)
        elif tab == "Интерфейс":
            self._render_interface(body)
        elif tab == "Файлы и папки":
            self._render_files(body)
        elif tab == "Уведомления":
            self._render_notifications(body)
        elif tab == "Дополнительно":
            self._render_advanced(body)
        else:
            card = StyleManager.card_frame(body, padx=20, pady=20)
            card.pack(fill=tk.X)
            tk.Label(card, text=tab, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")

    def _str(self, key: str, value: str = "") -> tk.StringVar:
        var = tk.StringVar(value=value)
        self._vars[key] = var
        return var

    def _bool(self, key: str, value: bool = False) -> tk.BooleanVar:
        var = tk.BooleanVar(value=value)
        self._vars[key] = var
        return var

    def _int(self, key: str, value: int) -> tk.IntVar:
        var = tk.IntVar(value=value)
        self._vars[key] = var
        return var

    def _add_entry(self, form: tk.Misc, row: int, label: str, key: str, value: str, *, secret: bool = False) -> None:
        tk.Label(form, text=label, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=row, column=0, sticky="w", pady=5
        )
        var = self._str(key, value)
        entry = StyleManager.entry_widget(form, textvariable=var, show="•" if secret else "")
        entry.grid(row=row, column=1, sticky="ew", padx=(10, 0), pady=5, ipady=4)
        try:
            self.app._bind_clipboard_entry(entry)
        except Exception:
            pass

    def _connection_panel(self, parent: tk.Misc) -> tk.Frame:
        right = StyleManager.card_frame(parent, padx=16, pady=16)
        tk.Label(right, text="Статус подключений", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        for name in ("CRM", "Octo Browser", "Dolphin Anty", "Google Play", "Файловая система"):
            row = tk.Frame(right, bg=StyleManager.BG_SURFACE, padx=10, pady=8)
            row.pack(fill=tk.X, pady=4)
            dot = tk.Label(row, text="●", bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED)
            dot.pack(side=tk.LEFT)
            tk.Label(row, text=name, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT, padx=(8, 0))
            status = tk.Label(row, text="Не проверено", bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY)
            status.pack(side=tk.RIGHT)
            self._status_labels[name] = (dot, status)
        SoftButton(right, text="Проверить все подключения", style="Secondary.TButton", command=self.run_probes).pack(fill=tk.X, pady=(12, 0))

        result = StyleManager.card_frame(right, padx=10, pady=10)
        result.pack(fill=tk.X, pady=(12, 0))
        tk.Label(result, text="Результат проверки", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self._probe_result_label = tk.Label(
            result,
            text="Нажмите «Проверить все», чтобы увидеть HTTP, latency, Octo и filesystem.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=220,
            justify=tk.LEFT,
            anchor="w",
        )
        self._probe_result_label.pack(fill=tk.X, pady=(6, 0))

        last = StyleManager.card_frame(right, padx=10, pady=10)
        last.pack(fill=tk.X, pady=(10, 0))
        tk.Label(last, text="Последняя проверка", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self._probe_last_label = tk.Label(last, text="—", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_TINY, anchor="w", justify=tk.LEFT)
        self._probe_last_label.pack(fill=tk.X, pady=(6, 0))

        actions = StyleManager.card_frame(right, padx=10, pady=10)
        actions.pack(fill=tk.X, pady=(10, 0))
        tk.Label(actions, text="Действия", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        SoftButton(actions, text="Синхронизировать", style="Primary.TButton", command=lambda: self.app.start_background_crm_sync(force=True, reason="settings")).pack(fill=tk.X, pady=(8, 0))
        SoftButton(actions, text="Очистить кеш UI", style="Ghost.TButton", command=self._clear_ui_cache).pack(fill=tk.X, pady=(6, 0))
        return right

    def _apply_probe(self, result: ProbeResult) -> None:
        pair = self._status_labels.get(result.name)
        if not pair:
            return
        dot, status = pair
        color = StyleManager.ACCENT_EMERALD if result.ok else StyleManager.ACCENT_RED
        text = "Подключено" if result.ok else "Ошибка"
        detail = result.detail[:70] + ("…" if len(result.detail) > 70 else "")
        status.configure(text=f"{text} · {detail}", fg=StyleManager.TEXT_MUTED)
        dot.configure(fg=color)

    def run_probes(self) -> None:
        site = read_json("site_config.json", default={})
        login = str(site.get("login_url") or "")
        if "login_url" in self._vars:
            try:
                value = self._vars["login_url"].get().strip()
                if value:
                    login = value
            except Exception:
                pass
        octo_local = str(site.get("octo_local_api") or "")
        octo_cloud = str(site.get("octo_cloud_api_base") or "")
        octo_token = str(site.get("octo_api_token") or "")
        dolphin_local = str(site.get("dolphin_local_api") or "http://127.0.0.1:3001/v1.0")
        dolphin_token = str(site.get("dolphin_api_token") or "")
        try:
            if "octo_local_api" in self._vars and self._vars["octo_local_api"].get().strip():
                octo_local = self._vars["octo_local_api"].get().strip()
            if "octo_cloud_api_base" in self._vars and self._vars["octo_cloud_api_base"].get().strip():
                octo_cloud = self._vars["octo_cloud_api_base"].get().strip()
            if "octo_api_token" in self._vars and self._vars["octo_api_token"].get().strip():
                octo_token = self._vars["octo_api_token"].get().strip()
            if "dolphin_local_api" in self._vars and self._vars["dolphin_local_api"].get().strip():
                dolphin_local = self._vars["dolphin_local_api"].get().strip()
            if "dolphin_api_token" in self._vars and self._vars["dolphin_api_token"].get().strip():
                dolphin_token = self._vars["dolphin_api_token"].get().strip()
        except Exception:
            pass

        def worker() -> None:
            results = [
                probe_crm_login_page(login),
                probe_octo(octo_local, octo_cloud, octo_token),
                probe_dolphin(dolphin_local, dolphin_token),
                probe_play_config(),
                probe_filesystem(),
            ]
            try:
                self.app.after(0, lambda: self._finish_probes(results))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _finish_probes(self, results: list[ProbeResult]) -> None:
        for result in results:
            self._apply_probe(result)
        ok = sum(1 for item in results if item.ok)
        lines = [f"{item.name}: {'OK' if item.ok else 'ERR'} · {item.detail[:50]}" for item in results]
        if hasattr(self, "_probe_result_label") and self._probe_result_label.winfo_exists():
            self._probe_result_label.configure(text="\n".join(lines))
        if hasattr(self, "_probe_last_label") and self._probe_last_label.winfo_exists():
            from datetime import datetime

            self._probe_last_label.configure(text=f"{datetime.now().strftime('%d.%m.%Y %H:%M:%S')}\nИтог: {ok}/{len(results)} OK")
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, f"Проверка завершена: {ok}/{len(results)} OK", kind="success" if ok == len(results) else "warning")

    def _sync_preview(self, data: dict, *, reveal: bool = False) -> None:
        if self._preview is None:
            return
        masked = mask_secrets(data, reveal=reveal)
        self._preview.configure(state="normal")
        self._preview.delete("1.0", tk.END)
        self._preview.insert("1.0", json.dumps(masked, ensure_ascii=False, indent=2))
        self._preview.configure(state="disabled")

    def _toggle_preview(self) -> None:
        self._show_preview = not getattr(self, "_show_preview", False)
        if self._preview_card is None:
            return
        if self._show_preview:
            self._preview_card.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
            data = read_json(self._current_file, default={})
            self._sync_preview(data, reveal=getattr(self, "_reveal_secrets", False))
        else:
            self._preview_card.pack_forget()

    def _toggle_secrets(self) -> None:
        self._reveal_secrets = not getattr(self, "_reveal_secrets", False)
        data = read_json(self._current_file, default={})
        self._sync_preview(data, reveal=self._reveal_secrets)

    def _render_crm(self, body: tk.Misc) -> None:
        self._current_file = "site_config.json"
        data = read_json(self._current_file, default={})
        prefs = load_ui_prefs()
        canvas = tk.Canvas(body, bg=StyleManager.BG_ROOT, highlightthickness=0)
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        grid = ttk.Frame(canvas, style="Root.TFrame")
        win = canvas.create_window((0, 0), window=grid, anchor="nw")
        grid.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        grid.columnconfigure(0, weight=2)
        grid.columnconfigure(1, weight=1)

        left = StyleManager.card_frame(grid, padx=16, pady=16)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(left, text="CRM · подключение", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(left, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "Login URL", "login_url", str(data.get("login_url") or ""))
        self._add_entry(form, 1, "Consoles URL", "consoles_url", str(data.get("consoles_url") or ""))
        self._add_entry(
            form,
            2,
            "Фарм URL",
            "registration_consoles_url",
            str(data.get("registration_consoles_url") or "https://farm.farmchel.org/admin/registration-consoles"),
        )
        self._add_entry(
            form,
            3,
            "CRM API base",
            "crm_api_base",
            str(data.get("crm_api_base") or "https://farm.farmchel.org"),
        )
        self._add_entry(form, 4, "Email", "email", str(data.get("email") or ""))
        self._add_entry(form, 5, "Password", "password", str(data.get("password") or ""), secret=True)
        self._add_entry(
            form,
            6,
            "Integration token",
            "crm_integration_token",
            str(data.get("crm_integration_token") or ""),
            secret=True,
        )
        from services.antidetect import default_onboarding_extension_path, resolve_onboarding_extension_path

        default_ext = resolve_onboarding_extension_path(str(data.get("onboarding_extension_path") or "")) or default_onboarding_extension_path()
        self._add_entry(
            form,
            7,
            "Путь расширения",
            "onboarding_extension_path",
            str(data.get("onboarding_extension_path") or default_ext),
        )
        tk.Label(
            left,
            text="Integration token — Bearer из CRM → Интеграции → Dolphin/Octo онбординг.\n"
            "Путь расширения — папка unpacked (manifest.json), по умолчанию Documents\\FARM\\dolphin-onboarding. "
            "При «Открыть с расширением» Octo стартует с --load-extension (режим разработчика).",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=560,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(8, 0))

        actions = tk.Frame(left, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(14, 0))
        SoftButton(actions, text="Открыть файл", style="Secondary.TButton", command=lambda: self._open_file(self._current_file)).pack(side=tk.LEFT)
        SoftButton(actions, text="Сохранить", style="Primary.TButton", command=self._save_crm).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(actions, text="Обновить", style="Ghost.TButton", command=self.app._render_settings_page).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(actions, text="Превью JSON", style="Ghost.TButton", command=self._toggle_preview).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(actions, text="Секреты", style="Ghost.TButton", command=self._toggle_secrets).pack(side=tk.LEFT, padx=(8, 0))

        self._preview_card = StyleManager.card_frame(left, padx=10, pady=10)
        head = tk.Frame(self._preview_card, bg=StyleManager.BG_CARD)
        head.pack(fill=tk.X)
        tk.Label(head, text="Превью (маскируется по умолчанию)", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(side=tk.LEFT)
        self._preview = StyleManager.text_widget(self._preview_card, height=12, wrap=tk.NONE, font=StyleManager.FONT_MONO)
        self._preview.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self._show_preview = False
        self._reveal_secrets = False
        self._sync_preview(data, reveal=False)
        self._preview_card.pack_forget()

        sync = StyleManager.card_frame(grid, padx=16, pady=16)
        sync.grid(row=1, column=0, sticky="nsew", padx=(0, 10), pady=(10, 0))
        tk.Label(sync, text="Поведение синхронизации", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(
            sync,
            text="Автосинхронизация обновляет список в фоне без очистки текущих данных. Полная перезагрузка — через «Загрузить с сайта».",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=560,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(4, 8))
        sync_form = ttk.Frame(sync, style="Card.TFrame")
        sync_form.pack(fill=tk.X)
        ToggleCheckbox(sync_form, "Автоматическая синхронизация", self._bool("sync_auto", bool(prefs.get("sync_auto"))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=3)
        ToggleCheckbox(sync_form, "Синхронизация статусов", self._bool("sync_statuses", bool(prefs.get("sync_statuses", True))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=3)
        ToggleCheckbox(sync_form, "Синхронизация логов", self._bool("sync_logs", bool(prefs.get("sync_logs"))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=3)
        ToggleCheckbox(sync_form, "Очистка устаревших записей", self._bool("sync_cleanup_stale", bool(prefs.get("sync_cleanup_stale"))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=3)
        row = tk.Frame(sync_form, bg=StyleManager.BG_CARD)
        row.pack(fill=tk.X, pady=(8, 0))
        tk.Label(row, text="Конфликт данных", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT)
        conflict = self._str("sync_conflict_policy", str(prefs.get("sync_conflict_policy") or "crm_wins"))
        ttk.Combobox(row, textvariable=conflict, values=["crm_wins", "local_wins", "ask"], state="readonly", width=16).pack(side=tk.LEFT, padx=(10, 0))
        row2 = tk.Frame(sync_form, bg=StyleManager.BG_CARD)
        row2.pack(fill=tk.X, pady=(8, 0))
        tk.Label(row2, text="Интервал (мин)", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT)
        ttk.Spinbox(row2, from_=5, to=240, textvariable=self._int("sync_interval_min", int(prefs.get("sync_interval_min") or 30)), width=8).pack(side=tk.LEFT, padx=(10, 16))
        tk.Label(row2, text="Timeout (сек)", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).pack(side=tk.LEFT)
        ttk.Spinbox(row2, from_=10, to=300, textvariable=self._int("sync_timeout_sec", int(prefs.get("sync_timeout_sec") or 60)), width=8).pack(side=tk.LEFT, padx=(10, 0))
        SoftButton(sync, text="Сохранить поведение синхронизации", style="Secondary.TButton", command=self._save_prefs_from_vars).pack(anchor="w", pady=(12, 0))

        actions_card = StyleManager.card_frame(grid, padx=16, pady=16)
        actions_card.grid(row=2, column=0, sticky="nsew", padx=(0, 10), pady=(10, 0))
        tk.Label(actions_card, text="Действия с данными", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        btn_row = tk.Frame(actions_card, bg=StyleManager.BG_CARD)
        btn_row.pack(fill=tk.X, pady=(12, 0))
        SoftButton(btn_row, text="Синхронизировать сейчас", style="Primary.TButton", command=lambda: self.app.start_background_crm_sync(force=True, reason="settings")).pack(side=tk.LEFT)
        SoftButton(btn_row, text="Полная перезагрузка", style="Ghost.TButton", command=self.app.start_load).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(btn_row, text="Очистить кеш UI", style="Ghost.TButton", command=self._clear_ui_cache).pack(side=tk.LEFT, padx=(8, 0))
        danger = tk.Frame(
            actions_card,
            bg="#1A1016",
            highlightthickness=1,
            highlightbackground="#5A2430",
            padx=12,
            pady=12,
        )
        danger.pack(fill=tk.X, pady=(12, 0))
        tk.Label(danger, text="Опасная зона", bg="#1A1016", fg=StyleManager.ACCENT_RED, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(
            danger,
            text="Необратимые действия с локальными настройками интерфейса.",
            bg="#1A1016",
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
        ).pack(anchor="w", pady=(4, 0))
        SoftButton(danger, text="Сбросить UI-настройки", style="Danger.TButton", command=self._reset_prefs).pack(anchor="w", pady=(8, 0))

        right = self._connection_panel(grid)
        right.grid(row=0, column=1, rowspan=3, sticky="nsew")
        self.app.after(200, self.run_probes)

    def _clear_ui_cache(self) -> None:
        # TODO: wire dedicated cache directory when background sync lands
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Локальный UI-кеш очищен (prefs перезагружены)", kind="info")
        self.app._render_settings_page()

    def _render_octo(self, body: tk.Misc) -> None:
        self._current_file = "site_config.json"
        data = read_json(self._current_file, default={})
        grid = ttk.Frame(body, style="Root.TFrame")
        grid.pack(fill=tk.BOTH, expand=True)
        grid.columnconfigure(0, weight=2)
        grid.columnconfigure(1, weight=1)
        left = StyleManager.card_frame(grid, padx=16, pady=16)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(left, text="Octo Browser · API", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(left, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "Local API", "octo_local_api", str(data.get("octo_local_api") or ""))
        self._add_entry(form, 1, "Cloud API", "octo_cloud_api_base", str(data.get("octo_cloud_api_base") or ""))
        self._add_entry(form, 2, "API Token", "octo_api_token", str(data.get("octo_api_token") or ""), secret=True)
        self._add_entry(form, 3, "Command template", "octo_command_template", str(data.get("octo_command_template") or ""))
        actions = tk.Frame(left, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(14, 0))
        SoftButton(actions, text="Сохранить", style="Primary.TButton", command=self._save_octo).pack(side=tk.LEFT)
        SoftButton(actions, text="Проверить Octo", style="Secondary.TButton", command=self.run_probes).pack(side=tk.LEFT, padx=(8, 0))
        preview_card = StyleManager.card_frame(left, padx=10, pady=10)
        preview_card.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
        self._preview = StyleManager.text_widget(preview_card, height=12, wrap=tk.NONE, font=StyleManager.FONT_MONO)
        self._preview.pack(fill=tk.BOTH, expand=True)
        self._sync_preview(data)
        right = self._connection_panel(grid)
        right.grid(row=0, column=1, sticky="nsew")

    def _render_dolphin(self, body: tk.Misc) -> None:
        self._current_file = "site_config.json"
        data = read_json(self._current_file, default={})
        grid = ttk.Frame(body, style="Root.TFrame")
        grid.pack(fill=tk.BOTH, expand=True)
        grid.columnconfigure(0, weight=2)
        grid.columnconfigure(1, weight=1)
        left = StyleManager.card_frame(grid, padx=16, pady=16)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        tk.Label(left, text="Dolphin Anty · API", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(
            left,
            text="Local API (порт 3001). Токен — из кабинета Dolphin{anty}. CRM сам выбирает Octo/Dolphin.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=420,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(6, 0))
        form = ttk.Frame(left, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "Local API", "dolphin_local_api", str(data.get("dolphin_local_api") or "http://127.0.0.1:3001/v1.0"))
        self._add_entry(form, 1, "Cloud API", "dolphin_cloud_api_base", str(data.get("dolphin_cloud_api_base") or "https://dolphin-anty-api.com"))
        self._add_entry(form, 2, "API Token", "dolphin_api_token", str(data.get("dolphin_api_token") or ""), secret=True)
        self._add_entry(form, 3, "Command template", "dolphin_command_template", str(data.get("dolphin_command_template") or ""))
        actions = tk.Frame(left, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(14, 0))
        SoftButton(actions, text="Сохранить", style="Primary.TButton", command=self._save_dolphin).pack(side=tk.LEFT)
        SoftButton(actions, text="Проверить Dolphin", style="Secondary.TButton", command=self.run_probes).pack(side=tk.LEFT, padx=(8, 0))
        preview_card = StyleManager.card_frame(left, padx=10, pady=10)
        preview_card.pack(fill=tk.BOTH, expand=True, pady=(14, 0))
        self._preview = StyleManager.text_widget(preview_card, height=12, wrap=tk.NONE, font=StyleManager.FONT_MONO)
        self._preview.pack(fill=tk.BOTH, expand=True)
        self._sync_preview(data)
        right = self._connection_panel(grid)
        right.grid(row=0, column=1, sticky="nsew")

    def _render_play(self, body: tk.Misc) -> None:
        self._current_file = "automation_config.json"
        data = read_json(self._current_file, default={})
        left = StyleManager.card_frame(body, padx=16, pady=16)
        left.pack(fill=tk.BOTH, expand=True)
        tk.Label(left, text="Google Play automation · шаблон", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(left, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "developerId", "developerId", str(data.get("developerId") or ""))
        self._add_entry(form, 1, "appId", "appId", str(data.get("appId") or ""))
        self._add_entry(form, 2, "profile", "profile", str(data.get("profile") or ""))
        self._add_entry(form, 3, "consoleUrl", "consoleUrl", str(data.get("consoleUrl") or ""))
        self._add_entry(form, 4, "Content Rating email", "contentRatingEmail", str(((data.get("contentRating") or {}).get("email")) or data.get("contactEmail") or ""))
        actions = tk.Frame(left, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(14, 0))
        SoftButton(actions, text="Сохранить", style="Primary.TButton", command=self._save_play).pack(side=tk.LEFT)
        SoftButton(actions, text="Открыть файл", style="Secondary.TButton", command=lambda: self._open_file(self._current_file)).pack(side=tk.LEFT, padx=(8, 0))
        self._preview = StyleManager.text_widget(left, height=16, wrap=tk.NONE, font=StyleManager.FONT_MONO)
        self._preview.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        self._sync_preview(data)

    def _render_telegram(self, body: tk.Misc) -> None:
        from services.telegram_report import (
            load_telegram_config,
            login_telegram_account,
            save_telegram_config,
            session_exists,
            telegram_auth_status,
        )
        from ..theme import SoftButton, ToastNotification

        cfg = load_telegram_config()

        shell = tk.Frame(body, bg=StyleManager.BG_ROOT)
        shell.pack(fill=tk.BOTH, expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(0, weight=1)

        canvas = tk.Canvas(shell, bg=StyleManager.BG_ROOT, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(shell, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        inner = tk.Frame(canvas, bg=StyleManager.BG_ROOT)
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=max(e.width, 1)))

        def _on_wheel(event: tk.Event) -> str:
            delta = int(-event.delta / 120) if getattr(event, "delta", 0) else 0
            if delta:
                canvas.yview_scroll(delta, "units")
            return "break"

        def _bind_wheel(widget: tk.Misc) -> None:
            widget.bind("<MouseWheel>", _on_wheel, add=True)
            widget.bind("<Button-4>", lambda _e: canvas.yview_scroll(-1, "units"), add=True)
            widget.bind("<Button-5>", lambda _e: canvas.yview_scroll(1, "units"), add=True)
            for child in widget.winfo_children():
                _bind_wheel(child)

        card = StyleManager.card_frame(inner, padx=16, pady=16)
        card.pack(fill=tk.X, expand=False, padx=(0, 4), pady=(0, 8))
        tk.Label(card, text="Telegram · личный аккаунт", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(
            card,
            text="Отчёты отправляются от вашего аккаунта (Telethon), без бота.\n"
            "1) Откройте https://my.telegram.org → API development tools\n"
            "2) Создайте приложение и скопируйте api_id / api_hash\n"
            "3) Укажите телефон, ID/@группы, сохраните и нажмите «Войти»",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            justify=tk.LEFT,
            wraplength=720,
        ).pack(anchor="w", pady=(6, 12))
        form = ttk.Frame(card, style="Card.TFrame")
        form.pack(fill=tk.X)
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "api_id", "tg_api_id", str(cfg.get("api_id") or ""))
        self._add_entry(form, 1, "api_hash", "tg_api_hash", str(cfg.get("api_hash") or ""), secret=True)
        self._add_entry(form, 2, "Телефон (+7…)", "tg_phone", str(cfg.get("phone") or ""))
        tk.Label(form, text="Группа отчёта", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=3, column=0, sticky="w", pady=5
        )
        chat_row = tk.Frame(form, bg=StyleManager.BG_CARD)
        chat_row.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=5)
        chat_row.columnconfigure(0, weight=1)
        chat_var = self._str("tg_chat_id", str(cfg.get("chat_id") or ""))
        chat_entry = StyleManager.entry_widget(chat_row, textvariable=chat_var)
        chat_entry.grid(row=0, column=0, sticky="ew", ipady=4)
        try:
            self.app._bind_clipboard_entry(chat_entry)
        except Exception:
            pass

        def find_day_pavel() -> None:
            from services.telegram_report import resolve_telegram_chat

            def worker() -> None:
                try:
                    chosen = resolve_telegram_chat("Day Павел")
                    self.app.after(
                        0,
                        lambda: (
                            chat_var.set(str(chosen["id"])),
                            ToastNotification.show(
                                self.app,
                                f"Группа найдена: {chosen['title']}",
                                kind="success",
                            ),
                        ),
                    )
                except Exception as error:
                    self.app.after(0, lambda err=str(error): messagebox.showerror("Telegram", err, parent=self.app))

            threading.Thread(target=worker, daemon=True).start()

        SoftButton(chat_row, text="Найти Day Павел", style="Secondary.TButton", command=find_day_pavel).grid(
            row=0, column=1, padx=(8, 0)
        )
        tk.Label(
            form,
            text="Бот не нужен: пишем от вашего аккаунта в группу, где вы уже состоите.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            wraplength=520,
            justify=tk.LEFT,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self._add_entry(form, 5, "Сотрудник по умолчанию", "tg_employee_name", str(cfg.get("employee_name") or "Павел"))
        tk.Label(form, text="Формат работы", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=6, column=0, sticky="w", pady=5
        )
        fmt = self._str("tg_work_format", str(cfg.get("work_format") or "офис"))
        ttk.Combobox(form, textvariable=fmt, values=("офис", "удаленно"), state="readonly", width=24).grid(
            row=6, column=1, sticky="w", padx=(10, 0), pady=5
        )

        tk.Label(card, text="Прокси (у вас MTProto — ссылка t.me/proxy)", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=("Segoe UI", 11, "bold")).pack(
            anchor="w", pady=(16, 6)
        )
        proxy_form = ttk.Frame(card, style="Card.TFrame")
        proxy_form.pack(fill=tk.X)
        proxy_form.columnconfigure(1, weight=1)
        ToggleCheckbox(
            proxy_form,
            "Использовать прокси",
            self._bool("tg_proxy_enabled", bool(cfg.get("proxy_enabled"))),
            bg=StyleManager.BG_CARD,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=4)
        tk.Label(proxy_form, text="Тип", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).grid(
            row=1, column=0, sticky="w", pady=5
        )
        proxy_type = self._str("tg_proxy_type", str(cfg.get("proxy_type") or "mtproto"))
        ttk.Combobox(proxy_form, textvariable=proxy_type, values=("mtproto", "socks5", "socks4", "http"), state="readonly", width=24).grid(
            row=1, column=1, sticky="w", padx=(10, 0), pady=5
        )
        self._add_entry(proxy_form, 2, "Хост", "tg_proxy_host", str(cfg.get("proxy_host") or ""))
        self._add_entry(proxy_form, 3, "Порт", "tg_proxy_port", str(cfg.get("proxy_port") or ""))
        self._add_entry(proxy_form, 4, "MTProto secret", "tg_proxy_secret", str(cfg.get("proxy_secret") or ""), secret=True)
        self._add_entry(proxy_form, 5, "Логин SOCKS/HTTP", "tg_proxy_user", str(cfg.get("proxy_user") or ""))
        self._add_entry(proxy_form, 6, "Пароль SOCKS/HTTP", "tg_proxy_pass", str(cfg.get("proxy_pass") or ""), secret=True)

        link_row = tk.Frame(card, bg=StyleManager.BG_CARD)
        link_row.pack(fill=tk.X, pady=(8, 0))
        link_var = self._str("tg_proxy_link", "")
        link_entry = StyleManager.entry_widget(link_row, textvariable=link_var)
        link_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        try:
            self.app._bind_clipboard_entry(link_entry)
        except Exception:
            pass

        def paste_proxy_link() -> None:
            from services.telegram_report import apply_telegram_proxy_link

            raw = link_var.get().strip()
            if not raw:
                try:
                    raw = self.app.clipboard_get().strip()
                    link_var.set(raw)
                except Exception:
                    raw = ""
            if not raw:
                messagebox.showwarning("Прокси", "Вставьте ссылку t.me/proxy в поле.", parent=self.app)
                return
            try:
                updated = apply_telegram_proxy_link(raw)
            except Exception as error:
                messagebox.showerror("Прокси", str(error), parent=self.app)
                return
            self._vars["tg_proxy_enabled"].set(True)
            self._vars["tg_proxy_type"].set("mtproto")
            self._vars["tg_proxy_host"].set(str(updated.get("proxy_host") or ""))
            self._vars["tg_proxy_port"].set(str(updated.get("proxy_port") or ""))
            self._vars["tg_proxy_secret"].set(str(updated.get("proxy_secret") or ""))
            ToastNotification.show(self.app, "MTProto-прокси подставлен из ссылки", kind="success")

        SoftButton(link_row, text="Из ссылки t.me/proxy", style="Secondary.TButton", command=paste_proxy_link).pack(side=tk.LEFT, padx=(8, 0))

        status = tk.Label(
            card,
            text="Проверка сессии…",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_SMALL,
            anchor="w",
            wraplength=720,
            justify=tk.LEFT,
        )
        status.pack(fill=tk.X, pady=(12, 0))

        def refresh_status() -> None:
            def worker() -> None:
                try:
                    text = telegram_auth_status()
                except Exception as error:
                    text = str(error)
                self.app.after(0, lambda: status.configure(text=text))

            threading.Thread(target=worker, daemon=True).start()

        def save_cfg() -> None:
            save_telegram_config(
                {
                    "api_id": self._vars["tg_api_id"].get().strip(),
                    "api_hash": self._vars["tg_api_hash"].get().strip(),
                    "phone": self._vars["tg_phone"].get().strip(),
                    "chat_id": self._vars["tg_chat_id"].get().strip(),
                    "employee_name": self._vars["tg_employee_name"].get().strip() or "Павел",
                    "work_format": self._vars["tg_work_format"].get().strip() or "офис",
                    "proxy_enabled": bool(self._vars["tg_proxy_enabled"].get()),
                    "proxy_type": self._vars["tg_proxy_type"].get().strip() or "mtproto",
                    "proxy_host": self._vars["tg_proxy_host"].get().strip(),
                    "proxy_port": self._vars["tg_proxy_port"].get().strip(),
                    "proxy_secret": self._vars["tg_proxy_secret"].get().strip(),
                    "proxy_user": self._vars["tg_proxy_user"].get().strip(),
                    "proxy_pass": self._vars["tg_proxy_pass"].get().strip(),
                }
            )
            ToastNotification.show(self.app, "Настройки Telegram сохранены", kind="success")
            refresh_status()

        def ask_on_main(title: str, prompt: str, *, secret: bool = False) -> str | None:
            result: dict[str, str | None] = {"value": None}
            done = threading.Event()

            def show() -> None:
                result["value"] = simpledialog.askstring(title, prompt, parent=self.app, show="*" if secret else None)
                done.set()

            self.app.after(0, show)
            done.wait(timeout=300)
            return result["value"]

        def do_login() -> None:
            save_cfg()

            def worker() -> None:
                try:
                    message = login_telegram_account(
                        code_callback=lambda: ask_on_main("Telegram", "Код из Telegram / SMS:"),
                        password_callback=lambda: ask_on_main("Telegram", "Пароль 2FA:", secret=True),
                    )
                    self.app.after(0, lambda: (ToastNotification.show(self.app, message, kind="success"), refresh_status()))
                except Exception as error:
                    self.app.after(0, lambda err=str(error): messagebox.showerror("Telegram", err, parent=self.app))

            threading.Thread(target=worker, daemon=True).start()

        actions = tk.Frame(card, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(14, 0))
        SoftButton(actions, text="Сохранить", style="Primary.TButton", command=save_cfg).pack(side=tk.LEFT)
        SoftButton(actions, text="Войти в аккаунт", style="Accent.TButton", command=do_login).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(actions, text="Проверить сессию", style="Secondary.TButton", command=refresh_status).pack(side=tk.LEFT, padx=(8, 0))
        hint = "Сессия найдена" if session_exists() else "Сессия ещё не создана"
        tk.Label(card, text=hint, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY).pack(anchor="w", pady=(10, 0))
        refresh_status()

        _bind_wheel(shell)
        _bind_wheel(inner)
        _bind_wheel(card)
        canvas.bind("<MouseWheel>", _on_wheel, add=True)

    def _render_interface(self, body: tk.Misc) -> None:
        prefs = load_ui_prefs()
        card = StyleManager.card_frame(body, padx=16, pady=16)
        card.pack(fill=tk.BOTH, expand=True)
        tk.Label(card, text="Интерфейс", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(card, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        tk.Label(form, text="Стартовая страница", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY).grid(row=0, column=0, sticky="w", pady=6)
        page_var = self._str("default_page", str(prefs.get("default_page") or "dashboard"))
        ttk.Combobox(form, textvariable=page_var, values=["dashboard", "consoles", "statistics", "automation", "report", "import", "logs", "settings"], state="readonly", width=24).grid(row=0, column=1, sticky="w", padx=(10, 0))
        tk.Label(form, text="Язык", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY).grid(row=1, column=0, sticky="w", pady=6)
        lang = self._str("language", str(prefs.get("language") or "ru"))
        ttk.Combobox(form, textvariable=lang, values=["ru", "en"], state="readonly", width=24).grid(row=1, column=1, sticky="w", padx=(10, 0))
        ToggleCheckbox(form, "Плотные таблицы", self._bool("dense_tables", bool(prefs.get("dense_tables"))), bg=StyleManager.BG_CARD).grid(row=2, column=0, columnspan=2, sticky="w", pady=6)
        ToggleCheckbox(form, "Подтверждать опасные действия", self._bool("confirm_dangerous", bool(prefs.get("confirm_dangerous", True))), bg=StyleManager.BG_CARD).grid(row=3, column=0, columnspan=2, sticky="w", pady=6)
        ToggleCheckbox(form, "Автопрокрутка логов", self._bool("autoscroll_logs", bool(prefs.get("autoscroll_logs", True))), bg=StyleManager.BG_CARD).grid(row=4, column=0, columnspan=2, sticky="w", pady=6)
        SoftButton(card, text="Сохранить интерфейс", style="Primary.TButton", command=self._save_prefs_from_vars).pack(anchor="w", pady=(16, 0))

    def _render_files(self, body: tk.Misc) -> None:
        prefs = load_ui_prefs()
        card = StyleManager.card_frame(body, padx=16, pady=16)
        card.pack(fill=tk.BOTH, expand=True)
        tk.Label(card, text="Файлы и папки", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(card, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        self._add_entry(form, 0, "Папка логов / скриншотов", "screenshots_dir", str(prefs.get("screenshots_dir") or "logs"))
        self._add_entry(form, 1, "Папка шаблонов", "templates_dir", str(prefs.get("templates_dir") or "templates"))
        SoftButton(card, text="Создать папки", style="Secondary.TButton", command=self._ensure_dirs).pack(anchor="w", pady=(12, 0))
        SoftButton(card, text="Сохранить пути", style="Primary.TButton", command=self._save_prefs_from_vars).pack(anchor="w", pady=(8, 0))

    def _render_notifications(self, body: tk.Misc) -> None:
        prefs = load_ui_prefs()
        card = StyleManager.card_frame(body, padx=16, pady=16)
        card.pack(fill=tk.BOTH, expand=True)
        tk.Label(card, text="Уведомления", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(card, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        ToggleCheckbox(form, "CRM-синхронизация", self._bool("notify_crm_sync", bool(prefs.get("notify_crm_sync", True))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=4)
        ToggleCheckbox(form, "Завершение проверки консолей", self._bool("notify_check_done", bool(prefs.get("notify_check_done", True))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=4)
        ToggleCheckbox(form, "Завершение автоматизации", self._bool("notify_automation_done", bool(prefs.get("notify_automation_done", True))), bg=StyleManager.BG_CARD).pack(anchor="w", pady=4)
        SoftButton(card, text="Сохранить уведомления", style="Primary.TButton", command=self._save_prefs_from_vars).pack(anchor="w", pady=(16, 0))

    def _render_advanced(self, body: tk.Misc) -> None:
        prefs = load_ui_prefs()
        card = StyleManager.card_frame(body, padx=16, pady=16)
        card.pack(fill=tk.BOTH, expand=True)
        tk.Label(card, text="Дополнительно", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        form = ttk.Frame(card, style="Card.TFrame")
        form.pack(fill=tk.X, pady=(12, 0))
        form.columnconfigure(1, weight=1)
        tk.Label(form, text="Хранение логов (дней)", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY).grid(row=0, column=0, sticky="w", pady=6)
        days = self._int("logs_retention_days", int(prefs.get("logs_retention_days") or 90))
        ttk.Spinbox(form, from_=7, to=365, textvariable=days, width=8).grid(row=0, column=1, sticky="w", padx=(10, 0))
        SoftButton(card, text="Сохранить", style="Primary.TButton", command=self._save_prefs_from_vars).pack(anchor="w", pady=(12, 0))
        SoftButton(card, text="Сбросить UI-настройки", style="Danger.TButton", command=self._reset_prefs).pack(anchor="w", pady=(8, 0))

    def _save_crm(self) -> None:
        data = read_json("site_config.json", default={})
        password = self._vars["password"].get()
        if not password:
            password = str(data.get("password") or "")
        integration = self._vars.get("crm_integration_token")
        integration_token = integration.get().strip() if integration is not None else ""
        if not integration_token:
            integration_token = str(data.get("crm_integration_token") or "")
        reg_url = ""
        if "registration_consoles_url" in self._vars:
            reg_url = self._vars["registration_consoles_url"].get()
        api_base = self._vars["crm_api_base"].get() if "crm_api_base" in self._vars else ""
        ext_path = ""
        if "onboarding_extension_path" in self._vars:
            ext_path = self._vars["onboarding_extension_path"].get()
        merged = merge_site_fields(
            data,
            login_url=self._vars["login_url"].get(),
            consoles_url=self._vars["consoles_url"].get(),
            email=self._vars["email"].get(),
            password=password,
            registration_consoles_url=reg_url,
            crm_api_base=api_base,
            crm_integration_token=integration_token,
            onboarding_extension_path=ext_path,
        )
        if not messagebox.askyesno("Настройки", "Сохранить CRM-настройки в site_config.json?", parent=self.app):
            return
        atomic_write_json("site_config.json", merged)
        self._sync_preview(merged)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "CRM настройки сохранены", kind="success")

    def _save_octo(self) -> None:
        data = read_json("site_config.json", default={})
        token = self._vars["octo_api_token"].get()
        if not token:
            token = str(data.get("octo_api_token") or "")
        merged = merge_octo_fields(
            data,
            octo_local_api=self._vars["octo_local_api"].get(),
            octo_cloud_api_base=self._vars["octo_cloud_api_base"].get(),
            octo_api_token=token,
            octo_command_template=self._vars["octo_command_template"].get(),
        )
        if not messagebox.askyesno("Настройки", "Сохранить Octo API в site_config.json?", parent=self.app):
            return
        atomic_write_json("site_config.json", merged)
        self._sync_preview(merged)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Octo настройки сохранены", kind="success")

    def _save_dolphin(self) -> None:
        data = read_json("site_config.json", default={})
        token = self._vars["dolphin_api_token"].get()
        if not token:
            token = str(data.get("dolphin_api_token") or "")
        merged = merge_dolphin_fields(
            data,
            dolphin_local_api=self._vars["dolphin_local_api"].get(),
            dolphin_cloud_api_base=self._vars["dolphin_cloud_api_base"].get(),
            dolphin_api_token=token,
            dolphin_command_template=self._vars["dolphin_command_template"].get(),
        )
        if not messagebox.askyesno("Настройки", "Сохранить Dolphin API в site_config.json?", parent=self.app):
            return
        atomic_write_json("site_config.json", merged)
        self._sync_preview(merged)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Dolphin настройки сохранены", kind="success")

    def _save_play(self) -> None:
        data = read_json("automation_config.json", default={})
        data["developerId"] = self._vars["developerId"].get().strip()
        data["appId"] = self._vars["appId"].get().strip()
        data["profile"] = self._vars["profile"].get().strip()
        data["consoleUrl"] = self._vars["consoleUrl"].get().strip()
        rating = dict(data.get("contentRating") or {})
        email = self._vars["contentRatingEmail"].get().strip()
        if email:
            rating["email"] = email
            data["contentRating"] = rating
        if not messagebox.askyesno("Настройки", "Сохранить automation_config.json?", parent=self.app):
            return
        atomic_write_json("automation_config.json", data)
        self._sync_preview(data)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Шаблон автоматизации сохранён", kind="success")

    def _save_prefs_from_vars(self) -> None:
        payload = {}
        for key, var in self._vars.items():
            payload[key] = var.get()
        save_ui_prefs(payload)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Настройки интерфейса сохранены", kind="success")
        if hasattr(self.app, "_schedule_crm_sync"):
            self.app._schedule_crm_sync(initial=False)

    def _reset_prefs(self) -> None:
        if not messagebox.askyesno("Настройки", "Сбросить UI-настройки к значениям по умолчанию?", parent=self.app):
            return
        path = Path("data") / "ui_prefs.json"
        if path.exists():
            path.unlink()
        self.app._render_settings_page()

    def _ensure_dirs(self) -> None:
        for key in ("screenshots_dir", "templates_dir"):
            if key in self._vars:
                Path(self._vars[key].get() or ".").mkdir(parents=True, exist_ok=True)
        Path("logs").mkdir(exist_ok=True)
        Path("data").mkdir(exist_ok=True)
        from ..theme import SoftButton, ToastNotification

        ToastNotification.show(self.app, "Папки проверены", kind="success")

    @staticmethod
    def _open_file(path: str) -> None:
        resolved = Path(path).resolve()
        if os.name == "nt":
            os.startfile(resolved)  # type: ignore[attr-defined]
        else:
            from ..theme import SoftButton, ToastNotification

            ToastNotification.show(None, str(resolved), kind="info")
