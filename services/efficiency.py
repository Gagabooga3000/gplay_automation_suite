"""CRM efficiency dashboard: fetch + parse (Livewire snapshot / HTML)."""

from __future__ import annotations

import html as html_lib
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

from bs4 import BeautifulSoup

PRESETS = (
    ("today", "Сегодня"),
    ("week", "Неделя"),
    ("month", "Месяц"),
    ("quarter", "3 месяца"),
    ("year", "Год"),
)

GRANULARITIES = (
    ("day", "По дням"),
    ("week", "По неделям"),
    ("month", "По месяцам"),
)


@dataclass
class EfficiencyMetric:
    key: str
    label: str
    value: int
    color: str = ""


@dataclass
class EfficiencyCard:
    key: str
    label: str
    items: list[EfficiencyMetric] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(item.value for item in self.items)


@dataclass
class EfficiencySeries:
    key: str
    label: str
    color: str = ""
    values: dict[str, int] = field(default_factory=dict)
    max: int = 0


@dataclass
class EfficiencyBlock:
    key: str
    label: str
    series: list[EfficiencySeries] = field(default_factory=list)


@dataclass
class EfficiencyBucket:
    key: str
    label: str


@dataclass
class EfficiencyDashboard:
    date_from: str
    date_until: str
    granularity: str
    period_label: str = ""
    cards: list[EfficiencyCard] = field(default_factory=list)
    blocks: list[EfficiencyBlock] = field(default_factory=list)
    buckets: list[EfficiencyBucket] = field(default_factory=list)
    totals: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "from": self.date_from,
            "until": self.date_until,
            "granularity": self.granularity,
            "period_label": self.period_label,
            "cards": [
                {
                    "key": card.key,
                    "label": card.label,
                    "items": [
                        {"key": item.key, "label": item.label, "value": item.value, "color": item.color}
                        for item in card.items
                    ],
                }
                for card in self.cards
            ],
            "blocks": [
                {
                    "key": block.key,
                    "label": block.label,
                    "series": [
                        {
                            "key": series.key,
                            "label": series.label,
                            "color": series.color,
                            "values": dict(series.values),
                            "max": series.max,
                        }
                        for series in block.series
                    ],
                }
                for block in self.blocks
            ],
            "buckets": [{"key": bucket.key, "label": bucket.label} for bucket in self.buckets],
            "totals": dict(self.totals),
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> EfficiencyDashboard:
        cards = [
            EfficiencyCard(
                key=str(card.get("key") or ""),
                label=str(card.get("label") or ""),
                items=[
                    EfficiencyMetric(
                        key=str(item.get("key") or ""),
                        label=str(item.get("label") or ""),
                        value=int(item.get("value") or 0),
                        color=str(item.get("color") or ""),
                    )
                    for item in (card.get("items") or [])
                ],
            )
            for card in (data.get("cards") or [])
        ]
        blocks = [
            EfficiencyBlock(
                key=str(block.get("key") or ""),
                label=str(block.get("label") or ""),
                series=[
                    EfficiencySeries(
                        key=str(series.get("key") or ""),
                        label=str(series.get("label") or ""),
                        color=str(series.get("color") or ""),
                        values={str(k): int(v or 0) for k, v in dict(series.get("values") or {}).items()},
                        max=int(series.get("max") or 0),
                    )
                    for series in (block.get("series") or [])
                ],
            )
            for block in (data.get("blocks") or [])
        ]
        buckets = [
            EfficiencyBucket(key=str(bucket.get("key") or ""), label=str(bucket.get("label") or ""))
            for bucket in (data.get("buckets") or [])
        ]
        return cls(
            date_from=str(data.get("from") or ""),
            date_until=str(data.get("until") or ""),
            granularity=str(data.get("granularity") or "day"),
            period_label=str(data.get("period_label") or ""),
            cards=cards,
            blocks=blocks,
            buckets=buckets,
            totals={str(k): int(v or 0) for k, v in dict(data.get("totals") or {}).items()},
        )


def efficiency_dashboard_url(consoles_url: str) -> str:
    parsed = urlparse(consoles_url)
    return f"{parsed.scheme}://{parsed.netloc}/admin/efficiency-dashboard"


def period_for_preset(preset: str, today: date | None = None) -> tuple[date, date]:
    """Match CRM EfficiencyDashboardPage::setPreset date windows."""
    today = today or date.today()
    key = (preset or "month").strip().lower()
    if key == "today":
        return today, today
    if key == "week":
        start = today - timedelta(days=today.weekday())
        return start, today
    if key == "quarter":
        month_index = today.month - 1
        start_month = month_index - 2
        year = today.year
        while start_month < 0:
            start_month += 12
            year -= 1
        return date(year, start_month + 1, 1), today
    if key == "year":
        return date(today.year, 1, 1), today
    # month (default)
    return date(today.year, today.month, 1), today


def format_period_label(date_from: date | str, date_until: date | str) -> str:
    def fmt(value: date | str) -> str:
        if isinstance(value, date):
            return value.strftime("%d.%m.%Y")
        text = str(value or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            year, month, day = text.split("-")
            return f"{day}.{month}.{year}"
        return text

    return f"{fmt(date_from)} — {fmt(date_until)}"


def unwrap_livewire(value: Any) -> Any:
    """Decode Livewire synthetic types (arr / map / json)."""
    if isinstance(value, list) and value and isinstance(value[-1], dict) and "s" in value[-1]:
        kind = value[-1].get("s")
        payload = value[0]
        if kind == "arr":
            if isinstance(payload, dict):
                return {key: unwrap_livewire(item) for key, item in payload.items()}
            return [unwrap_livewire(item) for item in payload]
        if kind == "map":
            if isinstance(payload, dict):
                return {key: unwrap_livewire(item) for key, item in payload.items()}
            if isinstance(payload, list) and len(value) >= 3 and isinstance(value[1], list):
                return {str(key): unwrap_livewire(item) for key, item in zip(payload, value[1])}
        if kind == "json":
            if isinstance(payload, str):
                try:
                    return unwrap_livewire(json.loads(payload))
                except json.JSONDecodeError:
                    return payload
            return unwrap_livewire(payload)
        return unwrap_livewire(payload)
    if isinstance(value, list):
        return [unwrap_livewire(item) for item in value]
    if isinstance(value, dict):
        return {key: unwrap_livewire(item) for key, item in value.items()}
    return value


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def dashboard_from_payload(payload: dict[str, Any], *, period_label: str = "") -> EfficiencyDashboard:
    cards: list[EfficiencyCard] = []
    for card in payload.get("totalCards") or []:
        if not isinstance(card, dict):
            continue
        items = [
            EfficiencyMetric(
                key=str(item.get("key") or ""),
                label=str(item.get("label") or ""),
                value=_as_int(item.get("value")),
                color=str(item.get("color") or ""),
            )
            for item in (card.get("items") or [])
            if isinstance(item, dict)
        ]
        cards.append(
            EfficiencyCard(
                key=str(card.get("key") or ""),
                label=str(card.get("label") or ""),
                items=items,
            )
        )

    blocks: list[EfficiencyBlock] = []
    for block in payload.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        series_list: list[EfficiencySeries] = []
        for series in block.get("series") or []:
            if not isinstance(series, dict):
                continue
            values_raw = series.get("values") or {}
            values = {str(key): _as_int(val) for key, val in dict(values_raw).items()}
            series_list.append(
                EfficiencySeries(
                    key=str(series.get("key") or ""),
                    label=str(series.get("label") or ""),
                    color=str(series.get("color") or ""),
                    values=values,
                    max=_as_int(series.get("max")) or (max(values.values()) if values else 0),
                )
            )
        blocks.append(
            EfficiencyBlock(
                key=str(block.get("key") or ""),
                label=str(block.get("label") or ""),
                series=series_list,
            )
        )

    buckets = [
        EfficiencyBucket(key=str(bucket.get("key") or ""), label=str(bucket.get("label") or ""))
        for bucket in (payload.get("buckets") or [])
        if isinstance(bucket, dict)
    ]

    date_from = str(payload.get("from") or "")
    date_until = str(payload.get("until") or "")
    return EfficiencyDashboard(
        date_from=date_from,
        date_until=date_until,
        granularity=str(payload.get("granularity") or "day"),
        period_label=period_label or format_period_label(date_from, date_until),
        cards=cards,
        blocks=blocks,
        buckets=buckets,
        totals={str(key): _as_int(val) for key, val in dict(payload.get("totals") or {}).items()},
    )


def _extract_snapshot_dashboard(html_text: str) -> dict[str, Any] | None:
    soup = BeautifulSoup(html_text, "html.parser")
    component = None
    for element in soup.select("[wire\\:snapshot]"):
        name = element.get("wire:name") or ""
        if "EfficiencyDashboard" in name:
            component = element
            break
    if component is None:
        return None
    try:
        snapshot = json.loads(html_lib.unescape(component.get("wire:snapshot") or ""))
    except json.JSONDecodeError:
        return None
    payload = unwrap_livewire((snapshot.get("data") or {}).get("dashboard"))
    return payload if isinstance(payload, dict) else None


def _parse_title_metric(title: str) -> tuple[str, int] | None:
    text = " ".join(str(title or "").split())
    match = re.match(r"^(.*?):\s*(-?\d+)\s*$", text)
    if not match:
        return None
    return match.group(1).strip(), int(match.group(2))


def parse_efficiency_dashboard_html(html_text: str) -> EfficiencyDashboard:
    """Parse efficiency dashboard from Livewire snapshot (preferred) or DOM fallback."""
    soup = BeautifulSoup(html_text, "html.parser")
    period_el = soup.select_one(".farm-efficiency__period")
    period_label = " ".join(period_el.get_text(" ", strip=True).split()) if period_el else ""

    snapshot_payload = _extract_snapshot_dashboard(html_text)
    if snapshot_payload:
        return dashboard_from_payload(snapshot_payload, period_label=period_label)

    # DOM fallback
    cards: list[EfficiencyCard] = []
    for card_el in soup.select(".farm-efficiency__total-card"):
        title_el = card_el.select_one("h3")
        wire_key = str(card_el.get("wire:key") or "")
        key = wire_key.replace("total-", "") if wire_key.startswith("total-") else wire_key
        items: list[EfficiencyMetric] = []
        for cell in card_el.select(".farm-efficiency__total-grid > div"):
            label = str(cell.get("title") or "").strip() or " ".join(
                (cell.select_one("small").get_text(" ", strip=True) if cell.select_one("small") else "").split()
            )
            span = cell.select_one("span")
            value = _as_int(span.get_text(strip=True) if span else 0)
            color = ""
            if span and span.get("style"):
                color_match = re.search(r"color:\s*([^;]+)", span["style"])
                if color_match:
                    color = color_match.group(1).strip()
            items.append(EfficiencyMetric(key=label, label=label, value=value, color=color))
        cards.append(
            EfficiencyCard(
                key=key or (title_el.get_text(strip=True) if title_el else ""),
                label=title_el.get_text(strip=True) if title_el else key,
                items=items,
            )
        )

    blocks: list[EfficiencyBlock] = []
    buckets_map: dict[str, str] = {}
    for section in soup.select(".farm-efficiency__section"):
        title_el = section.select_one(".farm-efficiency__section-title")
        label = title_el.get_text(" ", strip=True) if title_el else ""
        legend = [
            " ".join(item.get_text(" ", strip=True).split())
            for item in section.select(".farm-efficiency__legend-item")
            if " ".join(item.get_text(" ", strip=True).split())
        ]
        series_values: dict[str, dict[str, int]] = {name: {} for name in legend}
        series_colors: dict[str, str] = {}
        for bucket_el in section.select(".farm-efficiency__bucket"):
            wire_key = str(bucket_el.get("wire:key") or "")
            # bucket-<block>-YYYY-MM-DD
            parts = wire_key.split("-")
            date_key = "-".join(parts[-3:]) if len(parts) >= 4 else wire_key
            bucket_label_el = bucket_el.select_one(".farm-efficiency__bucket-label")
            bucket_label = bucket_label_el.get_text(strip=True) if bucket_label_el else date_key
            if date_key:
                buckets_map[date_key] = bucket_label
            for bar in bucket_el.select(".farm-efficiency__bar"):
                parsed = _parse_title_metric(str(bar.get("title") or ""))
                if not parsed:
                    continue
                metric_label, value = parsed
                series_values.setdefault(metric_label, {})[date_key] = value
                style = str(bar.get("style") or "")
                color_match = re.search(r"background:\s*([^;]+)", style)
                if color_match and metric_label not in series_colors:
                    series_colors[metric_label] = color_match.group(1).strip()
        series = [
            EfficiencySeries(
                key=name,
                label=name,
                color=series_colors.get(name, ""),
                values=series_values.get(name, {}),
                max=max(series_values.get(name, {}).values()) if series_values.get(name) else 0,
            )
            for name in legend
        ]
        blocks.append(EfficiencyBlock(key=label, label=label, series=series))

    date_inputs = soup.select("input.farm-efficiency__date")
    date_from = date_inputs[0].get("value") if len(date_inputs) > 0 else ""
    date_until = date_inputs[1].get("value") if len(date_inputs) > 1 else ""
    granularity_el = soup.select_one("select.farm-efficiency__select")
    granularity = "day"
    if granularity_el is not None:
        selected = granularity_el.select_one("option[selected]")
        granularity = (selected.get("value") if selected else None) or granularity_el.get("value") or "day"

    return EfficiencyDashboard(
        date_from=str(date_from or ""),
        date_until=str(date_until or ""),
        granularity=str(granularity or "day"),
        period_label=period_label or format_period_label(str(date_from or ""), str(date_until or "")),
        cards=cards,
        blocks=blocks,
        buckets=[EfficiencyBucket(key=key, label=label) for key, label in sorted(buckets_map.items())],
    )


def fetch_efficiency_dashboard(
    session,
    *,
    consoles_url: str,
    date_from: date | str,
    date_until: date | str,
    granularity: str = "day",
) -> EfficiencyDashboard:
    """GET /admin/efficiency-dashboard?from=&until=&granularity= and parse."""

    def to_iso(value: date | str) -> str:
        if isinstance(value, date):
            return value.isoformat()
        text = str(value or "").strip()
        if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", text):
            day, month, year = text.split(".")
            return f"{year}-{month}-{day}"
        return text

    base = efficiency_dashboard_url(consoles_url)
    params = {
        "from": to_iso(date_from),
        "until": to_iso(date_until),
        "granularity": (granularity or "day").strip().lower(),
    }
    url = f"{base}?{urlencode(params)}"
    response = session.get(url, timeout=40)
    response.raise_for_status()
    if "/login" in response.url:
        raise RuntimeError("Вход не выполнен: сайт снова открыл страницу логина")
    dashboard = parse_efficiency_dashboard_html(response.text)
    if not dashboard.cards and not dashboard.blocks:
        raise RuntimeError("Дашборд эффективности пуст или разметка изменилась")
    if not dashboard.period_label:
        dashboard.period_label = format_period_label(params["from"], params["until"])
    if not dashboard.date_from:
        dashboard.date_from = params["from"]
    if not dashboard.date_until:
        dashboard.date_until = params["until"]
    if not dashboard.granularity:
        dashboard.granularity = params["granularity"]
    return dashboard
