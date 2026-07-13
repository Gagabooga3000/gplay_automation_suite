from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .theme import StyleManager


class NotebookController:
    def __init__(self, notebook: ttk.Notebook) -> None:
        self.notebook = notebook

    def select_by_index(self, index: int) -> None:
        tabs = self.notebook.tabs()
        if 0 <= index < len(tabs):
            self.notebook.select(tabs[index])


class ScrollPage(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, style="Root.TFrame")
        self.canvas = tk.Canvas(self, bg=StyleManager.BG_ROOT, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, style="Root.TFrame", padding=(14, 14, 18, 20))
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self.body.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.body.bind("<MouseWheel>", self._wheel)

    def _wheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


class LogConsole(ttk.Frame):
    def __init__(self, parent: tk.Misc, *, on_stop=None) -> None:
        super().__init__(parent, style="Root.TFrame", padding=14)
        self._on_stop = on_stop
        self.stop_button: ttk.Button | None = None
        toolbar = ttk.Frame(self, style="Root.TFrame")
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(toolbar, text="Журнал выполнения", style="SectionTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Очистить", style="Secondary.TButton", command=self.clear).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Копировать", style="Secondary.TButton", command=self.copy).pack(side=tk.RIGHT, padx=(0, 8))
        if on_stop is not None:
            self.stop_button = ttk.Button(
                toolbar,
                text="Остановить",
                style="Danger.TButton",
                command=on_stop,
                state="disabled",
            )
            self.stop_button.pack(side=tk.RIGHT, padx=(0, 8))
        frame = ttk.Frame(self, style="Root.TFrame")
        frame.pack(fill=tk.BOTH, expand=True)
        self.text = StyleManager.text_widget(frame, wrap=tk.WORD, font=("Cascadia Mono", 9))
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.insert("1.0", "Здесь появится журнал запуска. Первый запуск выполняйте в режиме Dry-run.\n")

    def append(self, value: str) -> None:
        self.text.insert(tk.END, value)
        self.text.see(tk.END)
        self.text.update_idletasks()

    def clear(self) -> None:
        self.text.delete("1.0", tk.END)

    def copy(self) -> None:
        value = self.text.get("1.0", tk.END).strip()
        if value:
            self.clipboard_clear()
            self.clipboard_append(value)


def build_automation_ui(owner, win: tk.Toplevel, selected, parsed_ids: tuple[str, str] | None) -> None:
    """Build the automation editor expected by AppChecker."""
    root = ttk.Frame(win, style="Root.TFrame", padding=16)
    root.pack(fill=tk.BOTH, expand=True)
    root.rowconfigure(1, weight=1)
    root.columnconfigure(0, weight=1)

    header = tk.Frame(
        root,
        bg=StyleManager.BG_CARD,
        highlightthickness=1,
        highlightbackground=StyleManager.BORDER,
        padx=16,
        pady=13,
    )
    header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
    header.columnconfigure(0, weight=1)
    tk.Label(
        header,
        text="Google Play — автоматизация",
        bg=StyleManager.BG_CARD,
        fg=StyleManager.TEXT,
        font=("Segoe UI Semibold", 16),
        anchor="w",
    ).grid(row=0, column=0, sticky="w")
    target_text = "Консоль не выбрана"
    if selected is not None:
        target_text = f"#{selected.console_id} · {selected.profile} · Octo {selected.uuid}"
    tk.Label(
        header,
        text=target_text,
        bg=StyleManager.BG_CARD,
        fg=StyleManager.TEXT_MUTED,
        font=StyleManager.FONT_SMALL,
        anchor="w",
    ).grid(row=1, column=0, sticky="w", pady=(4, 0))
    tk.Label(
        header,
        text="DRY-RUN ПО УМОЛЧАНИЮ",
        bg="#183a35",
        fg=StyleManager.STATUS_OK,
        font=("Segoe UI Semibold", 9),
        padx=10,
        pady=5,
    ).grid(row=0, column=1, rowspan=2, sticky="e")

    notebook = ttk.Notebook(root)
    notebook.grid(row=1, column=0, sticky="nsew")
    overview = ScrollPage(notebook)
    policies = ScrollPage(notebook)
    listing = ScrollPage(notebook)
    release = ScrollPage(notebook)
    logs = LogConsole(notebook, on_stop=owner._automation_stop_from_ui)
    notebook.add(overview, text="1. Подключение")
    notebook.add(policies, text="2. Контент и политики")
    notebook.add(listing, text="3. Store listing")
    notebook.add(release, text="4. AAB / релиз")
    notebook.add(logs, text="5. Логи")
    owner._automation_tabs = NotebookController(notebook)
    owner._automation_log_console = logs
    owner._automation_log_text = logs.text
    owner._automation_stop_buttons = []
    if logs.stop_button is not None:
        owner._automation_stop_buttons.append(logs.stop_button)

    owner._automation_vars = {}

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
        "startOcto": bool(uuid_value),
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

    def card(parent: tk.Misc, title: str, subtitle: str = "") -> ttk.Frame:
        outer = tk.Frame(
            parent,
            bg=StyleManager.BG_CARD,
            highlightthickness=1,
            highlightbackground=StyleManager.BORDER,
        )
        outer.pack(fill=tk.X, pady=(0, 12))
        body = ttk.Frame(outer, style="Card.TFrame", padding=15)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text=title, style="CardTitle.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        offset = 1
        if subtitle:
            ttk.Label(body, text=subtitle, style="CardMuted.TLabel", wraplength=1000).grid(
                row=1, column=0, columnspan=3, sticky="w", pady=(4, 10)
            )
            offset = 2
        body._content_row = offset  # type: ignore[attr-defined]
        return body

    def add_entry(parent: ttk.Frame, row: int, label: str, name: str, *, readonly: bool = False, secret: bool = False) -> tk.Entry:
        ttk.Label(parent, text=label, style="CardStat.TLabel").grid(row=row, column=0, sticky="w", pady=5)
        entry = StyleManager.entry_widget(parent, textvariable=owner._automation_vars[name], show="•" if secret else "")
        if readonly:
            entry.configure(state="readonly")
        entry.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5, ipady=5)
        try:
            owner._bind_clipboard_entry(entry, readonly=readonly)
        except Exception:
            pass
        return entry

    def add_check(parent: tk.Misc, text: str, name: str, *, row: int, column: int = 0, colspan: int = 1) -> ttk.Checkbutton:
        check = ttk.Checkbutton(parent, text=text, variable=owner._automation_vars[name], style="Card.TCheckbutton")
        check.grid(row=row, column=column, columnspan=colspan, sticky="w", padx=(0, 10), pady=3)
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

        ttk.Button(parent, text="Выбрать", style="Secondary.TButton", command=browse).grid(row=row, column=2, padx=(8, 0), pady=5)

    connection = card(
        overview.body,
        "Консоль и профиль Octo",
        "Нужна ссылка из Play Console с developerId/appId. Публичная страница разработчика для автоматизации не подходит.",
    )
    row = connection._content_row  # type: ignore[attr-defined]
    add_entry(connection, row, "Octo UUID", "uuid")
    add_entry(connection, row + 1, "Профиль", "profile", readonly=True)
    add_entry(connection, row + 2, "Play Console URL", "consoleUrl")
    url_buttons = ttk.Frame(connection, style="Card.TFrame")
    url_buttons.grid(row=row + 2, column=2, padx=(8, 0), pady=5)
    ttk.Button(url_buttons, text="Открыть", style="Secondary.TButton", command=owner._automation_open_console_url).pack(side=tk.LEFT)
    ttk.Button(url_buttons, text="Извлечь ID", style="Primary.TButton", command=owner._automation_parse_console_url).pack(side=tk.LEFT, padx=(6, 0))
    add_entry(connection, row + 3, "developerId", "developerId")
    add_entry(connection, row + 4, "appId", "appId")

    sections = card(overview.body, "Разделы запуска", "Снимите галки с уже заполненных разделов — это заметно ускоряет запуск.")
    grid = ttk.Frame(sections, style="Card.TFrame")
    grid.grid(row=sections._content_row, column=0, columnspan=3, sticky="ew")  # type: ignore[attr-defined]
    section_items = [
        ("Privacy policy", "sectionPrivacy"), ("App access", "sectionAppAccess"),
        ("Ads", "sectionAds"), ("Content rating", "sectionContentRating"),
        ("Target audience", "sectionTargetAudience"), ("Data safety", "sectionDataSafety"),
        ("Government apps", "sectionGovernment"), ("Financial features", "sectionFinance"),
        ("Advertising ID", "sectionAdId"), ("Health", "sectionHealth"),
        ("Store settings", "sectionStoreSettings"), ("Store listing", "sectionStoreListing"),
        ("Release upload", "sectionReleaseUpload"),
    ]
    for index, (text, name) in enumerate(section_items):
        add_check(grid, text, name, row=index // 4, column=index % 4)

    safety = card(overview.body, "Режим запуска", "Реальный режим сохраняет изменения. Отправка на проверку дополнительно подтверждается отдельно.")
    row = safety._content_row  # type: ignore[attr-defined]
    add_check(safety, "Dry-run: только проверить элементы, ничего не изменять", "dryRun", row=row, colspan=3)
    add_check(safety, "Сохранять скриншоты каждого шага", "screenshots", row=row + 1, colspan=3)
    add_check(safety, "Запустить выбранный Octo-профиль перед автоматизацией", "startOcto", row=row + 2, colspan=3)

    basics = card(policies.body, "Основные сведения")
    row = basics._content_row  # type: ignore[attr-defined]
    add_entry(basics, row, "Privacy policy URL", "privacyPolicyUrl")
    add_entry(basics, row + 1, "Контактный email", "contactEmail")
    add_entry(basics, row + 2, "Email Content rating", "contentRatingEmail")
    add_entry(basics, row + 3, "Категория Content rating", "contentRatingCategory")

    answers = card(policies.body, "Ответы деклараций", "Галка означает Yes/включено. Проверьте ответы для конкретного приложения перед реальным запуском.")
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

    access = card(policies.body, "Инструкции App access", "Заполняется только если включено «Требуется специальный доступ».")
    row = access._content_row  # type: ignore[attr-defined]
    add_entry(access, row, "Логин/email", "loginUsername")
    add_entry(access, row + 1, "Пароль", "loginPassword", secret=True)
    ttk.Label(access, text="Инструкция", style="CardStat.TLabel").grid(row=row + 2, column=0, sticky="nw", pady=5)
    owner._automation_login_instructions = StyleManager.text_widget(access, height=5, wrap=tk.WORD)
    owner._automation_login_instructions.grid(row=row + 2, column=1, columnspan=2, sticky="ew", padx=(12, 0), pady=5)

    features = card(policies.body, "Дополнительные функции", "Перечисляйте несколько значений через точку с запятой.")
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

    media = card(listing.body, "Графика", "PNG/JPG. Для нескольких скриншотов выбирайте все файлы в одном диалоге.")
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

    release_card = card(release.body, "Пакет и трек", "Загрузка AAB по умолчанию выключена. Отправка на проверку требует отдельного подтверждения.")
    row = release_card._content_row  # type: ignore[attr-defined]
    add_entry(release_card, row, "Трек", "track")
    add_file(release_card, row + 1, "AAB-файл", "aabPath", kinds=[("Android App Bundle", "*.aab"), ("Все файлы", "*.*")])
    add_entry(release_card, row + 2, "Название релиза", "releaseName")
    ttk.Label(release_card, text="Примечания к релизу", style="CardStat.TLabel").grid(row=row + 3, column=0, sticky="nw", pady=5)
    owner._automation_release_notes = StyleManager.text_widget(release_card, height=9, wrap=tk.WORD)
    owner._automation_release_notes.grid(row=row + 3, column=1, columnspan=2, sticky="ew", padx=(12, 0), pady=5)
    add_check(release_card, "Сохранить черновик релиза", "saveRelease", row=row + 4, column=1, colspan=2)
    add_check(release_card, "Перейти к отправке изменений на проверку", "releaseSubmit", row=row + 5, column=1, colspan=2)

    footer = ttk.Frame(root, style="Root.TFrame", padding=(0, 12, 0, 0))
    footer.grid(row=2, column=0, sticky="ew")
    ttk.Label(footer, text="Перед реальным запуском проверьте пути к файлам и ответы.", style="Muted.TLabel").pack(side=tk.LEFT)
    ttk.Button(footer, text="Загрузить шаблон", style="Secondary.TButton", command=owner._automation_load_template).pack(side=tk.RIGHT, padx=(8, 0))
    ttk.Button(footer, text="Сохранить шаблон", style="Secondary.TButton", command=owner._automation_save_template).pack(side=tk.RIGHT, padx=(8, 0))
    owner._automation_start_button = ttk.Button(footer, text="Запустить", style="Primary.TButton", command=owner._automation_start_from_ui)
    owner._automation_start_button.pack(side=tk.RIGHT, padx=(8, 0))
    stop_button = ttk.Button(
        footer,
        text="Остановить",
        style="Danger.TButton",
        command=owner._automation_stop_from_ui,
        state="disabled",
    )
    stop_button.pack(side=tk.RIGHT)
    owner._automation_stop_buttons.append(stop_button)
    owner._automation_update_run_buttons()

    if not uuid_value:
        owner._automation_vars["startOcto"].set(False)
    Path("templates").mkdir(exist_ok=True)

