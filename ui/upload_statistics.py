from __future__ import annotations

import tkinter as tk
from collections import Counter, defaultdict
from datetime import date, timedelta
from tkinter import ttk

from .dashboard import StatCardsBar
from .theme import StyleManager

MONTH_NAMES_RU = (
    "", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)

def _month_key(value: date) -> str:
    return value.strftime("%Y-%m")


def _month_title(key: str) -> str:
    year, month = key.split("-")
    return f"{MONTH_NAMES_RU[int(month)]} {year}"


def _week_start(value: date) -> date:
    return value - timedelta(days=value.weekday())


class UploadStatisticsWindow(tk.Toplevel):
    """Fast, local aggregation view for the full CRM uploads table."""

    def __init__(self, parent: tk.Misc, records: list[dict[str, object]], *, source_text: str = "") -> None:
        super().__init__(parent)
        self.title("Статистика загрузок")
        self.geometry("1220x780")
        self.minsize(950, 650)
        self.configure(bg=StyleManager.BG_ROOT)
        self.transient(parent.winfo_toplevel())
        all_records = [
            record
            for record in records
            if isinstance(record.get("uploaded_on"), date) or record.get("source") == "warehouse"
        ]
        self.records = [record for record in all_records if record.get("source", "upload") != "warehouse"]
        self.publications = [record for record in all_records if record.get("source") == "warehouse"]
        self._month_var = tk.StringVar()

        root = ttk.Frame(self, style="Root.TFrame", padding=18)
        root.pack(fill=tk.BOTH, expand=True)
        root.rowconfigure(5, weight=1)
        root.columnconfigure(0, weight=1)

        header = ttk.Frame(root, style="Root.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Статистика загрузок", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text=source_text or "Отправка в модерку берётся из CRM; публикации — только из склада по статусам «С прилой» и «Продано · с прилой».",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))

        controls = ttk.Frame(header, style="Root.TFrame")
        controls.grid(row=0, column=1, rowspan=2, sticky="e")
        ttk.Label(controls, text="Период:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 7))
        self.month_picker = ttk.Combobox(controls, textvariable=self._month_var, state="readonly", width=22)
        self.month_picker.pack(side=tk.LEFT)
        self.month_picker.bind("<<ComboboxSelected>>", lambda _event: self._render())

        self.cards = StatCardsBar(
            root,
            [
                ("uploaded", "Залито"),
                ("moderation", "В модерку"),
                ("banned", "В бане"),
                ("published", "Опубликовано"),
                ("ban_rate", "Баны / залито"),
                ("publish_rate", "Публикации / в модерку"),
            ],
        )
        self.cards.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        ratio_card = tk.Frame(
            root, bg=StyleManager.BG_CARD, highlightthickness=1, highlightbackground=StyleManager.BORDER, padx=16, pady=12
        )
        ratio_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        self.ratio_title = tk.Label(
            ratio_card, text="Соотношение статусов", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE
        )
        self.ratio_title.pack(anchor=tk.W)
        self.ratio_bar = ttk.Progressbar(ratio_card, style="Horizontal.TProgressbar", maximum=100)
        self.ratio_bar.pack(fill=tk.X, pady=(8, 5))
        self.ratio_text = tk.Label(
            ratio_card, text="", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_SMALL, anchor="w"
        )
        self.ratio_text.pack(fill=tk.X)

        insight_card = tk.Frame(
            root, bg=StyleManager.BG_ELEVATED, highlightthickness=1, highlightbackground=StyleManager.BORDER, padx=16, pady=10
        )
        insight_card.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        self.insight_text = tk.Label(
            insight_card, text="", bg=StyleManager.BG_ELEVATED, fg=StyleManager.TEXT, font=StyleManager.FONT_SMALL,
            justify=tk.LEFT, anchor="w"
        )
        self.insight_text.pack(fill=tk.X)

        notebook = ttk.Notebook(root)
        notebook.grid(row=5, column=0, sticky="nsew")
        self.monthly_tree = self._create_table(
            notebook, "По месяцам", ("month", "uploaded", "moderation", "banned", "published", "ban_rate"),
            ("Месяц", "Залито", "В модерку", "Бан", "Опубликовано", "Доля банов"),
        )
        self.daily_tree = self._create_table(
            notebook, "По дням", ("day", "uploaded", "moderation", "banned", "published"),
            ("Дата", "Залито", "В модерку", "Бан", "Опубликовано"),
        )
        self.weekly_tree = self._create_table(
            notebook, "По неделям", ("week", "uploaded", "moderation", "banned", "published"),
            ("Неделя с", "Залито", "В модерку", "Бан", "Опубликовано"),
        )
        self.status_tree = self._create_table(
            notebook, "Статусы", ("status", "count", "share"),
            ("Статус CRM", "Количество", "Доля"),
        )
        self.funnel_tree = self._create_table(
            notebook, "Этапы", ("stage", "count", "conversion"),
            ("Этап / источник", "Приложений", "Доля от отправленных в модерку"),
        )
        self.geo_tree = self._create_table(
            notebook, "GEO и ответственные", ("group", "uploaded", "banned", "published", "ban_rate"),
            ("GEO / ответственный", "В модерку", "Бан", "Опубликовано", "Доля банов"),
        )
        self.geo_bans_tree = self._create_table(
            notebook, "Баны по GEO", ("geo", "uploaded", "moderation", "banned", "ban_rate", "ban_share"),
            ("GEO", "Залито", "В модерку", "Бан", "Бан-рейт", "Доля всех банов"),
        )
        self.problem_tree = self._create_table(
            notebook, "Требуют внимания", ("id", "geo", "status", "age", "reason"),
            ("Консоль", "GEO", "Статус", "Дней с заливки", "Причина"),
        )
        self.problem_tree.bind("<Double-1>", self._open_problem)
        chart_frame = ttk.Frame(notebook, style="Card.TFrame", padding=12)
        notebook.add(chart_frame, text="Динамика")
        chart_frame.rowconfigure(1, weight=1)
        chart_frame.columnconfigure(0, weight=1)
        ttk.Label(chart_frame, text="Отправлено в модерку / баны / публикации по дням выбранного периода", style="CardMuted.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.trend_canvas = tk.Canvas(chart_frame, bg=StyleManager.BG_CARD, highlightthickness=0)
        self.trend_canvas.grid(row=1, column=0, sticky="nsew")
        self.trend_canvas.bind(
            "<Configure>",
            lambda _event: self._draw_trend([*self._selected_records(), *self._selected_publications()]),
        )

        self._set_months()
        self._render()

    def _create_table(
        self, notebook: ttk.Notebook, tab_name: str, columns: tuple[str, ...], titles: tuple[str, ...]
    ) -> ttk.Treeview:
        frame = ttk.Frame(notebook, style="Card.TFrame", padding=12)
        notebook.add(frame, text=tab_name)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings")
        for index, (column, title) in enumerate(zip(columns, titles)):
            tree.heading(column, text=title)
            tree.column(column, anchor=tk.W if index == 0 else tk.CENTER, width=220 if index == 0 else 130, stretch=index == 0)
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        return tree

    def _set_months(self) -> None:
        keys = sorted(
            {
                *(_month_key(record["uploaded_on"]) for record in self.records),
                *(_month_key(self._period_date(record)) for record in [*self.records, *self.publications] if self._period_date(record)),
            },
            reverse=True,
        )
        options = ["Все месяцы", *[_month_title(key) for key in keys]]
        self._month_to_key = {title: key for title, key in zip(options[1:], keys)}
        self.month_picker.configure(values=options)
        self._month_var.set(options[0] if options else "Все месяцы")

    @staticmethod
    def _classify(record: dict[str, object]) -> str:
        return str(record.get("outcome") or "Другое")

    def _selected_records(self) -> list[dict[str, object]]:
        key = self._month_to_key.get(self._month_var.get())
        return [record for record in self.records if self._period_date(record) and (not key or _month_key(self._period_date(record)) == key)]

    def _selected_uploads(self) -> list[dict[str, object]]:
        key = self._month_to_key.get(self._month_var.get())
        return [record for record in self.records if not key or _month_key(record["uploaded_on"]) == key]

    def _selected_publications(self) -> list[dict[str, object]]:
        key = self._month_to_key.get(self._month_var.get())
        return [
            record
            for record in self.publications
            if not key or (self._period_date(record) and _month_key(self._period_date(record)) == key)
        ]

    @staticmethod
    def _period_date(record: dict[str, object]) -> date | None:
        value = record.get("moderation_on") if record.get("source", "upload") != "warehouse" else record.get("uploaded_on")
        return value if isinstance(value, date) else None

    @staticmethod
    def _replace(tree: ttk.Treeview, rows: list[tuple[object, ...]]) -> None:
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert("", tk.END, values=row)

    def _open_problem(self, _event=None) -> None:
        selection = self.problem_tree.selection()
        if not selection:
            return
        console_id = str(self.problem_tree.item(selection[0], "values")[0])
        record = next((item for item in self.records if str(item.get("console_id")) == console_id), None)
        if record and record.get("url"):
            import webbrowser
            webbrowser.open(str(record["url"]))

    def _draw_trend(self, records: list[dict[str, object]]) -> None:
        canvas = self.trend_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 80 or height < 80:
            return
        daily: dict[date, Counter] = defaultdict(Counter)
        for record in records:
            period_date = self._period_date(record)
            if period_date:
                daily[period_date][self._classify(record)] += 1
        if not daily:
            canvas.create_text(width / 2, height / 2, text="Нет данных за выбранный период", fill=StyleManager.TEXT_MUTED, font=StyleManager.FONT)
            return
        values = sorted(daily.items())
        maximum = max(sum(counts.values()) for _, counts in values) or 1
        left, right, top, bottom = 40, width - 20, 20, height - 38
        canvas.create_line(left, bottom, right, bottom, fill=StyleManager.BORDER)
        canvas.create_line(left, top, left, bottom, fill=StyleManager.BORDER)
        colors = (("В модерку", StyleManager.STATUS_INFO, lambda counts: sum(counts.values()) - counts["Опубликовано"]), ("Бан", StyleManager.STATUS_ERR, lambda counts: counts["Бан"]), ("Опубликовано", StyleManager.STATUS_OK, lambda counts: counts["Опубликовано"]))
        for name, color, getter in colors:
            points = []
            for index, (_, counts) in enumerate(values):
                x = left + (right - left) * index / max(1, len(values) - 1)
                y = bottom - (bottom - top) * getter(counts) / maximum
                points.extend((x, y))
            if len(points) >= 4:
                canvas.create_line(*points, fill=color, width=2, smooth=True)
            elif points:
                canvas.create_oval(points[0] - 3, points[1] - 3, points[0] + 3, points[1] + 3, fill=color, outline="")
        for index, (name, color, _) in enumerate(colors):
            x = left + index * 130
            canvas.create_rectangle(x, height - 20, x + 9, height - 11, fill=color, outline="")
            canvas.create_text(x + 15, height - 15, text=name, fill=StyleManager.TEXT_MUTED, anchor="w", font=StyleManager.FONT_SMALL)

    def _render(self) -> None:
        selected = self._selected_records()
        selected_uploads = self._selected_uploads()
        selected_publications = self._selected_publications()
        outcomes = Counter(self._classify(record) for record in selected)
        total = len(selected)
        banned = sum(self._classify(record) == "Бан" for record in selected_uploads)
        published = len(selected_publications)
        outcomes["Опубликовано"] = published
        self.cards.set_values(
            {
                "uploaded": len(selected_uploads),
                "moderation": total,
                "banned": banned,
                "published": published,
                "ban_rate": f"{banned / len(selected_uploads):.0%}" if selected_uploads else "—",
                "publish_rate": f"{published / total:.0%}" if total else "—",
            }
        )
        decided = banned + published
        self.ratio_bar.configure(value=(published / decided * 100) if decided else 0)
        self.ratio_text.configure(
            text=(
                f"На складе с приложением: {published} · Бан в app-upload-consoles: {banned}. "
                f"Это сравнение двух реестров, не конверсия одной и той же консоли."
                if decided
                else "Нет публикаций на складе и банов среди отправленных в модерку."
            )
        )
        today = date.today()
        today_count = sum(self._period_date(record) == today for record in self.records)
        week_count = sum(
            bool(self._period_date(record) and self._period_date(record) >= today - timedelta(days=6))
            for record in self.records
        )
        month_count = sum(
            bool(self._period_date(record) and self._period_date(record) >= today - timedelta(days=29))
            for record in self.records
        )
        moderation_times = [
            (record["moderation_on"] - record["uploaded_on"]).days
            for record in selected
            if isinstance(record.get("moderation_on"), date) and record["moderation_on"] >= record["uploaded_on"]
        ]
        average = f"{sum(moderation_times) / len(moderation_times):.1f} дн." if moderation_times else "нет данных"
        self.insight_text.configure(
            text=(
                f"В модерку: сегодня {today_count} · 7 дней {week_count} · 30 дней {month_count}   |   "
                f"Среднее до модерации: {average}   |   Прогноз публикаций появится, когда CRM свяжет записи двух реестров."
            )
        )

        monthly: dict[str, Counter] = defaultdict(Counter)
        monthly_uploads: Counter = Counter()
        for record in self.records:
            monthly_uploads[_month_key(record["uploaded_on"])] += 1
        for record in self.records:
            period_date = self._period_date(record)
            if period_date:
                monthly[_month_key(period_date)][self._classify(record)] += 1
        for record in self.publications:
            if isinstance(record.get("uploaded_on"), date):
                monthly[_month_key(record["uploaded_on"])]["Опубликовано"] += 1
        self._replace(
            self.monthly_tree,
            [
                (
                    _month_title(key), monthly_uploads[key], sum(counts.values()) - counts["Опубликовано"], counts["Бан"], counts["Опубликовано"],
                    f"{counts['Бан'] / (sum(counts.values()) - counts['Опубликовано']):.0%}" if sum(counts.values()) > counts["Опубликовано"] else "—",
                )
                for key, counts in sorted({**monthly, **{key: monthly[key] for key in monthly_uploads}}.items(), reverse=True)
            ],
        )

        daily: dict[date, Counter] = defaultdict(Counter)
        weekly: dict[date, Counter] = defaultdict(Counter)
        daily_uploads: Counter = Counter(record["uploaded_on"] for record in selected_uploads)
        weekly_uploads: Counter = Counter(_week_start(record["uploaded_on"]) for record in selected_uploads)
        for record in selected:
            value = self._period_date(record)
            outcome = self._classify(record)
            if value:
                daily[value][outcome] += 1
                weekly[_week_start(value)][outcome] += 1
        for record in selected_publications:
            value = record["uploaded_on"]
            if not isinstance(value, date):
                continue
            daily[value]["Опубликовано"] += 1
            weekly[_week_start(value)]["Опубликовано"] += 1
        self._replace(
            self.daily_tree,
            [
                (value.strftime("%d.%m.%Y"), daily_uploads[value], sum(counts.values()) - counts["Опубликовано"], counts["Бан"], counts["Опубликовано"])
                for value, counts in sorted({**daily, **{key: daily[key] for key in daily_uploads}}.items(), reverse=True)
            ],
        )
        self._replace(
            self.weekly_tree,
            [
                (value.strftime("%d.%m.%Y"), weekly_uploads[value], sum(counts.values()) - counts["Опубликовано"], counts["Бан"], counts["Опубликовано"])
                for value, counts in sorted({**weekly, **{key: weekly[key] for key in weekly_uploads}}.items(), reverse=True)
            ],
        )
        self._replace(
            self.status_tree,
            [
                (status, count, f"{count / total:.0%}" if total else "—")
                for status, count in Counter(str(record.get("status") or "Без статуса") for record in selected).most_common()
            ],
        )
        funnel_order = ("В модерку", "На модерации", "В публикацию", "Опубликовано", "Бан", "Апелляция")
        funnel_counts = Counter(self._classify(record) for record in selected)
        funnel_counts["Опубликовано"] = published
        self._replace(
            self.funnel_tree,
            [(stage, total if stage == "В модерку" else funnel_counts[stage], f"{(total if stage == 'В модерку' else funnel_counts[stage]) / total:.0%}" if total else "—") for stage in funnel_order],
        )
        grouped: dict[str, Counter] = defaultdict(Counter)
        for record in selected:
            for label in (f"GEO: {record.get('geo') or '—'}", f"Ответственный: {record.get('responsible') or 'Не назначен'}"):
                grouped[label][self._classify(record)] += 1
        for record in selected_publications:
            for label in (f"GEO: {record.get('geo') or '—'}", f"Ответственный: {record.get('responsible') or 'Не назначен'}"):
                grouped[label]["Опубликовано"] += 1
        self._replace(
            self.geo_tree,
            [
                (label, sum(counts.values()) - counts["Опубликовано"], counts["Бан"], counts["Опубликовано"], f"{counts['Бан'] / (sum(counts.values()) - counts['Опубликовано']):.0%}" if sum(counts.values()) > counts["Опубликовано"] else "—")
                for label, counts in sorted(grouped.items(), key=lambda item: (-sum(item[1].values()), item[0]))
            ],
        )
        geo_bans: dict[str, Counter] = defaultdict(Counter)
        for record in selected_uploads:
            counts = geo_bans[str(record.get("geo") or "—")]
            counts["uploads"] += 1
            if self._classify(record) == "Бан":
                counts["banned"] += 1
        for record in selected:
            geo_bans[str(record.get("geo") or "—")]["moderation"] += 1
        self._replace(
            self.geo_bans_tree,
            [
                (
                    geo,
                    counts["uploads"],
                    counts["moderation"],
                    counts["banned"],
                    f"{counts['banned'] / counts['uploads']:.0%}" if counts["uploads"] else "—",
                    f"{counts['banned'] / banned:.0%}" if banned else "—",
                )
                for geo, counts in sorted(
                    geo_bans.items(),
                    key=lambda item: (
                        -(item[1]["banned"] / item[1]["uploads"]) if item[1]["uploads"] else 0,
                        -item[1]["banned"],
                        item[0],
                    ),
                )
            ],
        )
        problems = []
        for record in selected:
            age = (today - record["uploaded_on"]).days
            outcome = self._classify(record)
            reason = ""
            if outcome == "Апелляция":
                reason = "Апелляция требует контроля"
            elif outcome in ("На модерации", "В публикацию", "Другое") and age >= 7:
                reason = "Нет финального статуса более 7 дней"
            if reason:
                problems.append((str(record["console_id"]), str(record.get("geo") or "—"), str(record.get("status") or "—"), age, reason))
        self._replace(self.problem_tree, sorted(problems, key=lambda item: item[3], reverse=True))
        self._draw_trend([*selected, *selected_publications])
