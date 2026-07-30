"""Pure CRM / config parsers (no network, easy to unit-test)."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta


UUID_RE = re.compile(
    r"\b(?:[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b",
    re.IGNORECASE,
)
PLAY_CONSOLE_IDS_RE = re.compile(
    r"/developers/(?P<developerId>\d+)/app/(?P<appId>\d+)",
    re.IGNORECASE,
)


def normalize_timestamp(value: str) -> str:
    text = str(value or "").strip()
    return text if text else ""


def normalize_status(value: str) -> str:
    value = str(value or "").replace(".", " ")
    return re.sub(r"\s+", " ", value.strip().lower())


def is_blocked_status(status: str, blocked_statuses: list[str]) -> bool:
    normalized = normalize_status(status)
    blocked = {normalize_status(item) for item in blocked_statuses}
    return normalized in blocked


def parse_crm_upload_date(value: str) -> date | None:
    """Parse dates emitted by the CRM table without guessing a missing year."""
    text = str(value or "").strip()
    for pattern in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def classify_upload_outcome(status: str) -> str:
    """Map clearly recognizable CRM statuses; leave the rest as 'Другое'."""
    normalized = normalize_status(status)
    if any(word in normalized for word in ("бан", "block", "blocked", "suspend", "disabled", "отлет", "отлёт")):
        return "Бан"
    if "апел" in normalized or "appeal" in normalized:
        return "Апелляция"
    if "модер" in normalized or "review" in normalized:
        return "На модерации"
    if "публикац" in normalized or "to publication" in normalized:
        return "В публикацию"
    return "Другое"


def parse_play_console_url(value: str) -> tuple[str, str] | None:
    match = PLAY_CONSOLE_IDS_RE.search(str(value or "").strip())
    if not match:
        return None
    return match.group("developerId"), match.group("appId")


def normalize_uuid(value: str) -> str:
    match = UUID_RE.search(value or "")
    if not match:
        return ""
    return match.group(0).lower().replace("-", "")


def count_uploads_in_window(records: list[dict], *, days: int, today: date | None = None) -> int:
    """Count upload/moderation records within the last N days (inclusive window)."""
    anchor = today or date.today()
    start = anchor - timedelta(days=max(0, days - 1))
    total = 0
    for record in records:
        for key in ("uploaded_on", "moderation_on"):
            value = record.get(key)
            if isinstance(value, date) and start <= value <= anchor:
                total += 1
                break
    return total
