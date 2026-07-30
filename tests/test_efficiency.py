"""Tests for CRM efficiency dashboard parser."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from services.efficiency import (
    dashboard_from_payload,
    format_period_label,
    parse_efficiency_dashboard_html,
    period_for_preset,
    unwrap_livewire,
)


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "efficiency_dashboard.html"


def test_period_presets_match_crm():
    today = date(2026, 7, 20)
    assert period_for_preset("today", today) == (today, today)
    assert period_for_preset("week", today) == (date(2026, 7, 20), today)  # Monday
    assert period_for_preset("month", today) == (date(2026, 7, 1), today)
    assert period_for_preset("quarter", today) == (date(2026, 5, 1), today)
    assert period_for_preset("year", today) == (date(2026, 1, 1), today)


def test_format_period_label():
    assert format_period_label("2026-07-01", "2026-07-20") == "01.07.2026 — 20.07.2026"
    assert format_period_label(date(2026, 7, 1), date(2026, 7, 20)) == "01.07.2026 — 20.07.2026"


def test_unwrap_livewire_arr_object():
    payload = [{"a": 1, "b": [[{"x": 2}], {"s": "arr"}]}, {"s": "arr"}]
    assert unwrap_livewire(payload) == {"a": 1, "b": [{"x": 2}]}


def test_dashboard_from_payload_cards_and_blocks():
    payload = {
        "from": "01.07.2026",
        "until": "20.07.2026",
        "granularity": "day",
        "totals": {"upload_banned": 25},
        "totalCards": [
            {
                "key": "registration",
                "label": "Регистрация",
                "items": [{"key": "ready_for_registration", "label": "Готов к реги", "value": 162, "color": "#0ea5e9"}],
            }
        ],
        "blocks": [
            {
                "key": "registration",
                "label": "Регистрация — статусы",
                "series": [
                    {
                        "key": "ready_for_registration",
                        "label": "Готов к реги",
                        "color": "#0ea5e9",
                        "values": {"2026-07-01": 22, "2026-07-02": 15},
                        "max": 22,
                    }
                ],
            }
        ],
        "buckets": [{"key": "2026-07-01", "label": "01.07"}, {"key": "2026-07-02", "label": "02.07"}],
    }
    dashboard = dashboard_from_payload(payload)
    assert dashboard.cards[0].items[0].value == 162
    assert dashboard.blocks[0].series[0].values["2026-07-01"] == 22
    assert dashboard.totals["upload_banned"] == 25
    as_dict = dashboard.to_dict()
    from services.efficiency import EfficiencyDashboard

    restored = EfficiencyDashboard.from_dict(as_dict)
    assert restored.cards[0].label == "Регистрация"


def test_parse_efficiency_html_fixture():
    if not FIXTURE.exists():
        return
    html = FIXTURE.read_text(encoding="utf-8")
    dashboard = parse_efficiency_dashboard_html(html)
    assert len(dashboard.cards) == 4
    assert {card.key for card in dashboard.cards} >= {"registration", "upload", "warehouse", "archive"}
    registration = next(card for card in dashboard.cards if card.key == "registration")
    assert registration.items[0].value == 162
    assert len(dashboard.blocks) >= 4
    assert dashboard.granularity == "day"
