from datetime import date
from pathlib import Path

from services.efficiency import parse_efficiency_dashboard_html
from services.stats_report import (
    collapse_zero_ranges,
    format_ban_report,
    format_full_stats_report,
    format_moderation_report,
    format_period_human,
    format_uploads_table,
    format_with_app_report,
    period_for_anchor,
    plural_ban,
)


FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "efficiency_dashboard.html"


def _dashboard():
    return parse_efficiency_dashboard_html(FIXTURE.read_text(encoding="utf-8"))


def test_period_for_anchor_modes():
    anchor = date(2026, 7, 15)  # Wednesday
    assert period_for_anchor(anchor, "day") == (anchor, anchor)
    start, end = period_for_anchor(anchor, "week")
    assert start == date(2026, 7, 13)
    assert end == date(2026, 7, 19)
    start, end = period_for_anchor(anchor, "month")
    assert start == date(2026, 7, 1)
    assert end == date(2026, 7, 31)


def test_format_period_human_russian():
    text = format_period_human(date(2026, 7, 13), date(2026, 7, 20))
    assert "июля" in text
    assert "2026" in text
    assert "13" in text and "20" in text


def test_plural_ban():
    assert plural_ban(1) == "бан"
    assert plural_ban(2) == "бана"
    assert plural_ban(5) == "банов"
    assert plural_ban(21) == "бан"


def test_collapse_zero_ranges():
    rows = [
        (date(2026, 7, 14), 4),
        (date(2026, 7, 15), 3),
        (date(2026, 7, 16), 1),
        (date(2026, 7, 17), 0),
        (date(2026, 7, 18), 0),
        (date(2026, 7, 19), 0),
        (date(2026, 7, 20), 10),
    ]
    lines = collapse_zero_ranges(rows)
    assert "14.07 — 4" in lines
    assert "17.07–19.07 — 0" in lines
    assert "20.07 — 10" in lines


def test_ban_and_uploads_from_fixture():
    dashboard = _dashboard()
    ban = format_ban_report(
        dashboard,
        geo_counts={"UK": 10, "CZ": 6, "LV": 2},
        start=date(2026, 7, 1),
        end=date(2026, 7, 20),
    )
    assert "Отчёт по банам" in ban
    assert "UK" in ban
    assert "банов" in ban or "бана" in ban
    assert "efficiency-dashboard" not in ban

    ban_empty_geo = format_ban_report(dashboard, geo_counts=None, start=date(2026, 7, 1), end=date(2026, 7, 20))
    assert "По GEO" not in ban_empty_geo

    uploads = format_uploads_table(dashboard, start=date(2026, 7, 1), end=date(2026, 7, 20))
    assert "Вышло приложений" in uploads
    assert "Всего" in uploads

    moderation = format_moderation_report(dashboard)
    assert "публикац" in moderation.casefold()

    full = format_full_stats_report(dashboard, geo_counts={"UK": 3})
    assert "СВОДНЫЙ ОТЧЁТ" in full
    assert "БАНЫ" in full
    assert "ВЫШЛО ПРИЛОЖЕНИЙ" in full
    assert "В ПУБЛИКАЦИЮ" in full
    assert "ПРИЛОЙ" not in full
