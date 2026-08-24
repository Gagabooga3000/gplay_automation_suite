"""Application chrome: sidebar, topbar, status bar — matched to design/0*.png."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from .icons import IconStore
from .theme import SoftButton, StyleManager


NAV_ITEMS = (
    ("dashboard", "Дашборд", "dashboard"),
    ("consoles", "Консоли", "consoles"),
    ("farm", "Фарм", "farm"),
    ("statistics", "Статистика", "statistics"),
    ("automation", "Автоматизация", "automation"),
    ("report", "Отчёт", "report"),
    ("import", "Импорт/экспорт", "import"),
    ("logs", "Логи", "logs"),
    ("settings", "Настройки", "settings"),
)


class Sidebar(tk.Frame):
    def __init__(self, parent: tk.Misc, icons: IconStore, on_nav: Callable[[str], None]) -> None:
        super().__init__(parent, bg=StyleManager.BG_SIDEBAR, width=StyleManager.SIDEBAR_WIDTH)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.configure(width=StyleManager.SIDEBAR_WIDTH)
        self._icons = icons
        self._on_nav = on_nav
        self._buttons: dict[str, tk.Frame] = {}
        self._current = "dashboard"

        brand = tk.Frame(self, bg=StyleManager.BG_SIDEBAR, padx=16, pady=16)
        brand.pack(fill=tk.X)
        mark = tk.Canvas(brand, width=36, height=36, bg=StyleManager.BG_SIDEBAR, highlightthickness=0)
        mark.pack(side=tk.LEFT)
        mark.create_oval(1, 1, 35, 35, fill=StyleManager.ACCENT_PURPLE, outline="")
        mark.create_polygon(13, 10, 13, 26, 28, 18, fill="#ffffff", outline="")
        text = tk.Frame(brand, bg=StyleManager.BG_SIDEBAR)
        text.pack(side=tk.LEFT, padx=(10, 0), fill=tk.X, expand=True)
        tk.Label(
            text,
            text="Google Play",
            bg=StyleManager.BG_SIDEBAR,
            fg=StyleManager.TEXT_PRIMARY,
            font=(StyleManager.FONT_FAMILY, 13, "bold"),
            anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            text,
            text="Automation Suite",
            bg=StyleManager.BG_SIDEBAR,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_TINY,
            anchor="w",
        ).pack(fill=tk.X)

        tk.Frame(self, bg=StyleManager.DIVIDER, height=1).pack(fill=tk.X, padx=14, pady=(0, 8))

        nav = tk.Frame(self, bg=StyleManager.BG_SIDEBAR, padx=10)
        nav.pack(fill=tk.BOTH, expand=True, pady=(0, 0))
        for key, label, icon in NAV_ITEMS:
            self._buttons[key] = self._nav_button(nav, key, label, icon)

        sync = StyleManager.card_frame(self, padx=12, pady=10, radius=StyleManager.RADIUS_MEDIUM)
        sync.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=12)
        head = tk.Frame(sync, bg=StyleManager.BG_CARD)
        head.pack(fill=tk.X)
        tk.Label(head, text="●", bg=StyleManager.BG_CARD, fg=StyleManager.ACCENT_EMERALD, font=("Segoe UI", 9)).pack(
            side=tk.LEFT
        )
        self.crm_label = tk.Label(
            head,
            text="CRM синхронизирован",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_PRIMARY,
            font=(StyleManager.FONT_FAMILY, 9, "bold"),
            anchor="w",
        )
        self.crm_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))
        refresh_photo = icons.get("refresh", size=14, color=StyleManager.TEXT_SECONDARY)
        refresh = tk.Label(head, image=refresh_photo, bg=StyleManager.BG_CARD, cursor="hand2")
        refresh.image = refresh_photo  # type: ignore[attr-defined]
        refresh.pack(side=tk.RIGHT)
        self.crm_time = tk.Label(
            sync,
            text="—",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            anchor="w",
        )
        self.crm_time.pack(fill=tk.X, pady=(6, 0))
        self._crm_refresh = refresh
        self._current = ""
        self.set_active("dashboard")

    def _nav_button(self, parent: tk.Misc, key: str, label: str, icon: str) -> tk.Frame:
        # Outer shell for purple border when active
        shell = tk.Frame(parent, bg=StyleManager.BG_SIDEBAR, highlightthickness=0)
        shell.pack(fill=tk.X, pady=2)
        frame = tk.Frame(shell, bg=StyleManager.BG_SIDEBAR, cursor="hand2")
        frame.pack(fill=tk.X)
        accent = tk.Frame(frame, bg=StyleManager.BG_SIDEBAR, width=3)
        accent.pack(side=tk.LEFT, fill=tk.Y)
        inner = tk.Frame(frame, bg=StyleManager.BG_SIDEBAR, padx=10, pady=9)
        inner.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        photo = self._icons.get(icon, size=18, color=StyleManager.TEXT_SECONDARY)
        icon_lbl = tk.Label(inner, image=photo, bg=StyleManager.BG_SIDEBAR)
        icon_lbl.image = photo  # type: ignore[attr-defined]
        icon_lbl.pack(side=tk.LEFT)
        text_lbl = tk.Label(
            inner,
            text=label,
            bg=StyleManager.BG_SIDEBAR,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_NAV,
            anchor="w",
        )
        text_lbl.pack(side=tk.LEFT, padx=(10, 0))
        shell._frame = frame  # type: ignore[attr-defined]
        shell._accent = accent  # type: ignore[attr-defined]
        shell._inner = inner  # type: ignore[attr-defined]
        shell._icon_lbl = icon_lbl  # type: ignore[attr-defined]
        shell._text_lbl = text_lbl  # type: ignore[attr-defined]
        shell._icon_name = icon  # type: ignore[attr-defined]

        def activate(_event=None, k=key):
            self._on_nav(k)

        for widget in (shell, frame, accent, inner, icon_lbl, text_lbl):
            widget.bind("<Button-1>", activate)
            widget.bind("<Enter>", lambda _e, s=shell: self._hover(s, True))
            widget.bind("<Leave>", lambda _e, s=shell, k=key: self._hover(s, False) if self._current != k else None)
        return shell

    def _hover(self, shell: tk.Frame, active: bool) -> None:
        if shell == self._buttons.get(self._current):
            return
        bg = StyleManager.SURFACE_HOVER if active else StyleManager.BG_SIDEBAR
        shell.configure(bg=StyleManager.BG_SIDEBAR, highlightthickness=0)
        shell._frame.configure(bg=bg)  # type: ignore[attr-defined]
        shell._inner.configure(bg=bg)  # type: ignore[attr-defined]
        shell._icon_lbl.configure(bg=bg)  # type: ignore[attr-defined]
        shell._text_lbl.configure(bg=bg)  # type: ignore[attr-defined]
        shell._accent.configure(bg=bg)  # type: ignore[attr-defined]

    def set_active(self, key: str) -> None:
        if key == self._current:
            return
        previous = self._current
        self._current = key
        for nav_key in (previous, key):
            shell = self._buttons.get(nav_key)
            if shell is None:
                continue
            active = nav_key == key
            if active:
                bg = StyleManager.ACCENT_PURPLE_SOFT
                fg = StyleManager.TEXT_PRIMARY
                icon_color = StyleManager.ACCENT_PURPLE_LIGHT
                accent = StyleManager.ACCENT_PURPLE
                # Soft rounded active item (tk highlight ≈ radius via padding shell)
                shell.configure(
                    highlightthickness=1,
                    highlightbackground=StyleManager.ACCENT_PURPLE,
                    highlightcolor=StyleManager.ACCENT_PURPLE,
                )
            else:
                bg = StyleManager.BG_SIDEBAR
                fg = StyleManager.TEXT_SECONDARY
                icon_color = StyleManager.TEXT_SECONDARY
                accent = StyleManager.BG_SIDEBAR
                shell.configure(highlightthickness=0)
            photo = self._icons.get(shell._icon_name, size=18, color=icon_color)  # type: ignore[attr-defined]
            shell._frame.configure(bg=bg)  # type: ignore[attr-defined]
            shell._accent.configure(bg=accent, width=3)  # type: ignore[attr-defined]
            shell._inner.configure(bg=bg)  # type: ignore[attr-defined]
            shell._icon_lbl.configure(bg=bg, image=photo)  # type: ignore[attr-defined]
            shell._icon_lbl.image = photo  # type: ignore[attr-defined]
            shell._text_lbl.configure(  # type: ignore[attr-defined]
                bg=bg,
                fg=fg,
                font=(StyleManager.FONT_FAMILY, 12, "bold") if active else StyleManager.FONT_NAV,
            )


class TopBar(tk.Frame):
    def __init__(self, parent: tk.Misc, icons: IconStore, app) -> None:
        super().__init__(parent, bg=StyleManager.BG_ROOT)
        self.app = app
        self.icons = icons
        self._context = ""
        self.columnconfigure(0, weight=1)

        titles = tk.Frame(self, bg=StyleManager.BG_ROOT)
        titles.grid(row=0, column=0, sticky="w")
        self.page_title = tk.Label(
            titles,
            text="Дашборд",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT_PRIMARY,
            font=StyleManager.FONT_TITLE,
            anchor="w",
        )
        self.page_title.pack(anchor="w")
        self.page_subtitle = tk.Label(
            titles,
            text="",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT_SECONDARY,
            font=(StyleManager.FONT_FAMILY, 11, "normal"),
            anchor="w",
        )
        self.page_subtitle.pack(anchor="w", pady=(1, 0))

        actions = tk.Frame(self, bg=StyleManager.BG_ROOT)
        actions.grid(row=0, column=1, sticky="e")
        self.check_button = SoftButton(actions, text="Проверить все", style="Primary.TButton", command=app.start_check)
        self.check_button.pack(side=tk.LEFT, padx=(0, 8))
        self.load_button = SoftButton(actions, text="Загрузить с сайта", style="Secondary.TButton", command=app.start_load)
        self.load_button.pack(side=tk.LEFT, padx=(0, 8))
        self.more_button = SoftButton(actions, text="Ещё ▾", style="Ghost.TButton", command=self._show_more)
        self.more_button.pack(side=tk.LEFT, padx=(0, 10))

        for icon_name in ("refresh", "settings"):
            photo = icons.get(icon_name, size=15, color=StyleManager.TEXT_SECONDARY)
            wrap = tk.Frame(
                actions,
                bg=StyleManager.BG_CARD,
                highlightthickness=1,
                highlightbackground=StyleManager.BORDER,
                padx=7,
                pady=6,
                cursor="hand2",
            )
            wrap.pack(side=tk.LEFT, padx=(0, 6))
            lbl = tk.Label(wrap, image=photo, bg=StyleManager.BG_CARD)
            lbl.image = photo  # type: ignore[attr-defined]
            lbl.pack()
            if icon_name == "settings":
                wrap.bind("<Button-1>", lambda _e: app._activate_nav("settings"))
                lbl.bind("<Button-1>", lambda _e: app._activate_nav("settings"))
            elif icon_name == "refresh":
                wrap.bind("<Button-1>", lambda _e: app.start_load())
                lbl.bind("<Button-1>", lambda _e: app.start_load())

        account = tk.Frame(actions, bg=StyleManager.BG_ROOT)
        account.pack(side=tk.LEFT, padx=(4, 0))
        avatar = tk.Label(
            account,
            text="AD",
            bg=StyleManager.ACCENT_PURPLE,
            fg="#fff",
            font=(StyleManager.FONT_FAMILY, 9, "bold"),
            width=3,
            padx=2,
            pady=4,
        )
        avatar.pack(side=tk.LEFT)
        tk.Label(
            account,
            text="Аккаунт\nadmin@company.com",
            bg=StyleManager.BG_ROOT,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_TINY,
            justify=tk.LEFT,
        ).pack(side=tk.LEFT, padx=(8, 0))

        app.check_button = self.check_button
        app.load_button = self.load_button
        app.manual_load_button = self.more_button
        app.page_title = self.page_title
        app.page_subtitle = self.page_subtitle

    def set_context(self, key: str) -> None:
        if key == self._context:
            return
        self._context = key
        if key == "consoles":
            self.load_button.configure(text="Загрузить с сайта", style="Secondary.TButton", command=self.app.start_load)
            self.check_button.configure(
                text="Проверить выбранные", style="Primary.TButton", command=self.app.start_check
            )
        elif key == "farm":
            self.load_button.configure(text="Загрузить фарм", style="Secondary.TButton", command=self.app.start_load_farm)
            self.check_button.configure(
                text="Открыть с расширением", style="Primary.TButton", command=self.app.start_open_farm
            )
        elif key == "statistics":
            self.load_button.configure(
                text="Обновить статистику", style="Secondary.TButton", command=self.app.start_load_statistics
            )
            self.check_button.configure(text="Проверить все", style="Primary.TButton", command=self.app.start_check)
        elif key == "import":
            self.load_button.configure(text="Импорт CSV", style="Secondary.TButton", command=self.app.import_from_csv)
            self.check_button.configure(text="Проверить все", style="Primary.TButton", command=self.app.start_check)
        else:
            self.load_button.configure(text="Загрузить с сайта", style="Secondary.TButton", command=self.app.start_load)
            self.check_button.configure(text="Проверить все", style="Primary.TButton", command=self.app.start_check)

    def _show_more(self) -> None:
        from tkinter import messagebox

        from .components import PopupMenu

        menu = PopupMenu(self, self.icons)
        menu.add_command("Загрузить CSV", self.app.import_from_csv, icon="upload")
        menu.add_command("Ручной ввод", lambda: self.app._activate_nav("import"), icon="edit")
        menu.add_command("Открыть профиль", self.app.start_open_octo, icon="external")
        menu.add_command("Проверить запуск", self.app.start_check_launch, icon="check")
        menu.add_command("Экспорт CSV", self.app.export_to_csv, icon="download")
        menu.add_separator()

        def clear_with_confirm() -> None:
            if messagebox.askyesno("Очистить", "Удалить все загруженные консоли из списка?", parent=self.app):
                self.app.clear_all()

        menu.add_command("Очистить", clear_with_confirm, icon="trash", danger=True)
        menu.show(anchor=self.more_button)


class StatusBar(tk.Frame):
    """Bottom metrics strip — fixed height, outside page scroll."""

    def __init__(self, parent: tk.Misc, icons: IconStore, app) -> None:
        super().__init__(
            parent,
            bg=StyleManager.BG_CARD,
            highlightthickness=1,
            highlightbackground=StyleManager.BORDER_SOFT,
            height=StyleManager.STATUSBAR_HEIGHT,
        )
        self.pack_propagate(False)
        self.grid_propagate(False)
        self._shell = self
        self.app = app
        _ = icons

        left = tk.Frame(self, bg=StyleManager.BG_CARD)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=12, pady=6)

        specs = (
            ("В модерации", "moderation_value", StyleManager.TEXT_PRIMARY),
            ("7 дней", "days7_value", StyleManager.TEXT_SECONDARY),
            ("30 дней", "days30_value", StyleManager.TEXT_SECONDARY),
            ("Бан", "ban_value", StyleManager.ACCENT_RED),
            ("Склад", "stock_value", StyleManager.ACCENT_PURPLE),
        )
        for index, (label, key, color) in enumerate(specs):
            cell = tk.Frame(left, bg=StyleManager.BG_CARD)
            cell.pack(side=tk.LEFT, padx=(0, 14 if index < len(specs) - 1 else 0))
            tk.Label(
                cell,
                text=f"{label}: ",
                bg=StyleManager.BG_CARD,
                fg=StyleManager.TEXT_MUTED,
                font=StyleManager.FONT_TINY,
            ).pack(side=tk.LEFT)
            value = tk.Label(
                cell,
                text="—",
                bg=StyleManager.BG_CARD,
                fg=color,
                font=(StyleManager.FONT_FAMILY, 11, "bold"),
            )
            value.pack(side=tk.LEFT)
            setattr(self, key, value)

        self.moderation_label = self.moderation_value
        self.ban_label = self.ban_value
        self.stock_label = self.stock_value

        right = tk.Frame(self, bg=StyleManager.BG_CARD)
        right.pack(side=tk.RIGHT, padx=12, pady=5)
        self.last_check_label = tk.Label(
            right,
            text="Последняя проверка: —",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
        )
        self.last_check_label.pack(side=tk.LEFT, padx=(0, 10))
        stats_btn = SoftButton(right, text="Статистика", style="Secondary.TButton", command=app.start_load_statistics)
        stats_btn.pack(side=tk.LEFT)
        try:
            tk.Canvas.configure(stats_btn, height=28)
            stats_btn._radius = StyleManager.RADIUS_CHIP  # type: ignore[attr-defined]
            stats_btn._redraw()
        except Exception:
            pass

        app.status_label = tk.Label(self)
        app.quick_stat_label = self.moderation_label
        app.progress_var = tk.DoubleVar()
        app.progress_bar = ttk.Progressbar(self, variable=app.progress_var, maximum=100)

    def update_metrics(
        self,
        *,
        moderation: object = "—",
        days7: object = "—",
        days30: object = "—",
        banned: object = "—",
        stock: object = "—",
        last_check: object = "—",
    ) -> None:
        self.moderation_value.configure(text=str(moderation))
        self.days7_value.configure(text=str(days7))
        self.days30_value.configure(text=str(days30))
        self.ban_value.configure(text=str(banned))
        self.stock_value.configure(text=str(stock))
        self.last_check_label.configure(text=f"Последняя проверка: {last_check}")
