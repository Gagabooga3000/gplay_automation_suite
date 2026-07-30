"""Format copy-friendly statistics reports from CRM efficiency dashboard."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Iterable

from services.efficiency import EfficiencyDashboard, EfficiencySeries

MONTHS_RU = (
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

GEO_FLAGS = {
    "UK": "🇬🇧",
    "GB": "🇬🇧",
    "CZ": "🇨🇿",
    "LV": "🇱🇻",
    "LT": "🇱🇹",
    "EE": "🇪🇪",
    "PL": "🇵🇱",
    "DE": "🇩🇪",
    "FR": "🇫🇷",
    "IT": "🇮🇹",
    "ES": "🇪🇸",
    "PT": "🇵🇹",
    "NL": "🇳🇱",
    "BE": "🇧🇪",
    "AT": "🇦🇹",
    "CH": "🇨🇭",
    "SE": "🇸🇪",
    "NO": "🇳🇴",
    "DK": "🇩🇰",
    "FI": "🇫🇮",
    "IE": "🇮🇪",
    "RO": "🇷🇴",
    "BG": "🇧🇬",
    "HU": "🇭🇺",
    "SK": "🇸🇰",
    "SI": "🇸🇮",
    "HR": "🇭🇷",
    "GR": "🇬🇷",
    "CY": "🇨🇾",
    "MT": "🇲🇹",
    "US": "🇺🇸",
    "CA": "🇨🇦",
    "AU": "🇦🇺",
    "NZ": "🇳🇿",
    "JP": "🇯🇵",
    "KR": "🇰🇷",
    "IN": "🇮🇳",
    "BR": "🇧🇷",
    "MX": "🇲🇽",
    "TR": "🇹🇷",
    "UA": "🇺🇦",
    "KZ": "🇰🇿",
    "AM": "🇦🇲",
    "GE": "🇬🇪",
    "AZ": "🇦🇿",
    "MD": "🇲🇩",
    "RS": "🇷🇸",
    "BA": "🇧🇦",
    "AL": "🇦🇱",
    "MK": "🇲🇰",
}


def parse_date(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def period_for_anchor(anchor: date, mode: str) -> tuple[date, date]:
    """Build inclusive [from, until] for day / week / month around anchor."""
    key = (mode or "week").strip().lower()
    if key in {"day", "день", "today", "сегодня"}:
        return anchor, anchor
    if key in {"month", "месяц"}:
        start = date(anchor.year, anchor.month, 1)
        if anchor.month == 12:
            end = date(anchor.year, 12, 31)
        else:
            end = date(anchor.year, anchor.month + 1, 1) - timedelta(days=1)
        return start, end
    # week = Monday..Sunday of the week that contains anchor
    start = anchor - timedelta(days=anchor.weekday())
    end = start + timedelta(days=6)
    return start, end


def format_period_human(start: date, end: date) -> str:
    if start == end:
        return f"{start.day} {MONTHS_RU[start.month]} {start.year} года"
    if start.year == end.year and start.month == end.month:
        return f"{start.day}–{end.day} {MONTHS_RU[start.month]} {start.year} года"
    if start.year == end.year:
        return (
            f"{start.day} {MONTHS_RU[start.month]} – "
            f"{end.day} {MONTHS_RU[end.month]} {end.year} года"
        )
    return (
        f"{start.day} {MONTHS_RU[start.month]} {start.year} – "
        f"{end.day} {MONTHS_RU[end.month]} {end.year} года"
    )


def _plural(n: int, one: str, few: str, many: str) -> str:
    n_abs = abs(int(n)) % 100
    n1 = n_abs % 10
    if 11 <= n_abs <= 19:
        return many
    if n1 == 1:
        return one
    if 2 <= n1 <= 4:
        return few
    return many


def plural_ban(n: int) -> str:
    return _plural(n, "бан", "бана", "банов")


def plural_app(n: int) -> str:
    return _plural(n, "приложение", "приложения", "приложений")


def plural_shtuka(n: int) -> str:
    return _plural(n, "штука", "штуки", "штук")


def _find_series(dashboard: EfficiencyDashboard, block_key: str, series_key: str) -> EfficiencySeries | None:
    for block in dashboard.blocks:
        if block.key != block_key:
            continue
        for series in block.series:
            if series.key == series_key:
                return series
    # fallback: search all blocks
    for block in dashboard.blocks:
        for series in block.series:
            if series.key == series_key and (not block_key or block.key == block_key):
                return series
    return None


def series_day_counts(
    series: EfficiencySeries | None,
    *,
    start: date | None = None,
    end: date | None = None,
) -> list[tuple[date, int]]:
    if series is None:
        return []
    rows: list[tuple[date, int]] = []
    for key, value in series.values.items():
        day = parse_date(key)
        if day is None:
            continue
        if start is not None and day < start:
            continue
        if end is not None and day > end:
            continue
        rows.append((day, int(value or 0)))
    rows.sort(key=lambda item: item[0])
    return rows


def collapse_zero_ranges(rows: Iterable[tuple[date, int]]) -> list[str]:
    """Format daily lines; consecutive zeros become «17–19.07 — 0»."""
    items = list(rows)
    if not items:
        return []
    lines: list[str] = []
    i = 0
    while i < len(items):
        day, value = items[i]
        if value != 0:
            lines.append(f"{day.strftime('%d.%m')} — {value}")
            i += 1
            continue
        j = i
        while j < len(items) and items[j][1] == 0:
            j += 1
        start = items[i][0]
        end = items[j - 1][0]
        if start == end:
            lines.append(f"{start.strftime('%d.%m')} — 0")
        else:
            lines.append(f"{start.strftime('%d.%m')}–{end.strftime('%d.%m')} — 0")
        i = j
    return lines


def format_geo_section(geo_counts: dict[str, int] | None) -> list[str]:
    """Only render GEO block when real counts exist — no empty hints."""
    if not geo_counts:
        return []
    ordered = sorted(
        ((str(code).upper(), int(count)) for code, count in geo_counts.items() if int(count or 0) > 0),
        key=lambda item: (-item[1], item[0]),
    )
    if not ordered:
        return []
    lines = ["По GEO:"]
    for code, count in ordered:
        flag = GEO_FLAGS.get(code, "🏳️")
        lines.append(f"{flag} {code} — {count} {plural_ban(count)}")
    top = [code for code, _ in ordered[:3]]
    if len(top) == 1:
        lines.append(f"Чаще всего по количеству улетают {top[0]}.")
    elif len(top) == 2:
        lines.append(f"Чаще всего по количеству улетают {top[0]}, затем {top[1]}.")
    else:
        lines.append(
            f"Чаще всего по количеству улетают {top[0]}, затем {top[1]}, далее {top[2]}."
        )
    return lines


def format_ban_report(
    dashboard: EfficiencyDashboard,
    *,
    geo_counts: dict[str, int] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> str:
    start = start or parse_date(dashboard.date_from) or date.today()
    end = end or parse_date(dashboard.date_until) or start
    series = _find_series(dashboard, "events_upload", "banned") or _find_series(dashboard, "upload", "banned")
    rows = series_day_counts(series, start=start, end=end)
    total = sum(v for _, v in rows) if series is not None else int(dashboard.totals.get("upload_banned") or 0)

    lines = [
        f"Отчёт по банам за {format_period_human(start, end)}",
        "",
        f"Всего получено {total} {plural_ban(total)}:",
        "",
    ]
    if rows:
        lines.extend(collapse_zero_ranges(rows))
    else:
        lines.append("нет данных по дням.")
    geo_lines = format_geo_section(geo_counts)
    if geo_lines:
        lines.append("")
        lines.extend(geo_lines)
    return "\n".join(lines).rstrip() + "\n"


def format_uploads_table(
    dashboard: EfficiencyDashboard,
    *,
    start: date | None = None,
    end: date | None = None,
) -> str:
    """«Вышло приложений» = складской статус with_app (с прилой)."""
    start = start or parse_date(dashboard.date_from) or date.today()
    end = end or parse_date(dashboard.date_until) or start
    series = _find_series(dashboard, "warehouse", "with_app")
    rows = [(d, v) for d, v in series_day_counts(series, start=start, end=end) if v > 0]
    total = sum(v for _, v in rows) if series is not None else int(dashboard.totals.get("warehouse_with_app") or 0)

    lines = [
        f"Вышло приложений за {format_period_human(start, end)}",
        "",
        f"Итого: {total} {plural_app(total)}",
        "",
    ]
    if not rows:
        lines.append("нет данных по дням.")
        return "\n".join(lines).rstrip() + "\n"

    date_width = 8
    lines.append(f"{'Дата':<{date_width}}  Вышло")
    lines.append(f"{'─' * date_width}  {'─' * 6}")
    for day, value in rows:
        lines.append(f"{day.strftime('%d.%m'):<{date_width}}  {value}")
    lines.append(f"{'Всего':<{date_width}}  {total}")
    return "\n".join(lines).rstrip() + "\n"


def format_moderation_report(
    dashboard: EfficiencyDashboard,
    *,
    start: date | None = None,
    end: date | None = None,
) -> str:
    """«В модерацию» в отчёте = переход в публикацию (to_publication)."""
    start = start or parse_date(dashboard.date_from) or date.today()
    end = end or parse_date(dashboard.date_until) or start
    series = _find_series(dashboard, "upload", "to_publication")
    rows = series_day_counts(series, start=start, end=end)
    nonzero = [(d, v) for d, v in rows if v > 0]
    total = sum(v for _, v in rows) if series is not None else int(
        dashboard.totals.get("upload_to_publication") or 0
    )

    lines = [
        f"Отправлено в публикацию за {format_period_human(start, end)}",
        "",
        f"Всего: {total} {plural_app(total)}",
        "",
    ]
    if not nonzero:
        lines.append("за период отправок в публикацию не было.")
        return "\n".join(lines).rstrip() + "\n"

    for day, value in nonzero:
        lines.append(f"• {day.strftime('%d.%m.%Y')}  —  {value} {plural_shtuka(value)}")
    lines.append("")
    lines.append(f"Среднее в день (по дням с отправками): {round(total / max(len(nonzero), 1), 1)}")
    return "\n".join(lines).rstrip() + "\n"


def format_with_app_report(
    dashboard: EfficiencyDashboard,
    *,
    start: date | None = None,
    end: date | None = None,
) -> str:
    """Alias of «вышло приложений» (warehouse with_app) — kept for compatibility."""
    return format_uploads_table(dashboard, start=start, end=end)


def format_full_stats_report(
    dashboard: EfficiencyDashboard,
    *,
    geo_counts: dict[str, int] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> str:
    start = start or parse_date(dashboard.date_from) or date.today()
    end = end or parse_date(dashboard.date_until) or start
    divider = "─" * 36
    parts = [
        "📊  СВОДНЫЙ ОТЧЁТ",
        f"Период: {format_period_human(start, end)}",
        "",
        divider,
        "🔴  БАНЫ",
        divider,
        format_ban_report(dashboard, geo_counts=geo_counts, start=start, end=end).rstrip(),
        "",
        divider,
        "📦  ВЫШЛО ПРИЛОЖЕНИЙ",
        divider,
        format_uploads_table(dashboard, start=start, end=end).rstrip(),
        "",
        divider,
        "📨  В ПУБЛИКАЦИЮ",
        divider,
        format_moderation_report(dashboard, start=start, end=end).rstrip(),
        "",
    ]
    return "\n".join(parts).rstrip() + "\n"


def geo_counts_from_records(records: Iterable[dict], *, outcome_contains: str = "бан") -> dict[str, int]:
    """Aggregate GEO from legacy upload-stat rows (status/outcome + geo)."""
    counter: Counter[str] = Counter()
    needle = outcome_contains.casefold()
    for row in records:
        status = str(row.get("outcome") or row.get("status") or "").casefold()
        if needle not in status:
            continue
        geo = str(row.get("geo") or "").strip().upper()
        if not geo or geo in {"—", "-", "N/A", "NONE"}:
            continue
        # normalize "United Kingdom" style → keep short codes only
        if len(geo) > 3 and " " in geo:
            continue
        code = geo[:2] if len(geo) >= 2 else geo
        counter[code] += 1
    return dict(counter)


def geo_from_profile_name(profile: str) -> str | None:
    parts = str(profile or "").split("_")
    if len(parts) >= 2 and len(parts[1]) == 2 and parts[1].isalpha():
        return parts[1].upper()
    return None
