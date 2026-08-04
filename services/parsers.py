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
PLAY_STORE_DEV_ID_RE = re.compile(
    r"(?:play\.google\.com/store/apps/dev\?id=|developer_id\s*[=:]\s*)(?P<developerId>\d{10,})",
    re.IGNORECASE,
)
CRM_ACCOUNT_BLOCK_RE = re.compile(
    r"(?ims)Почта\s*\n(?P<email>[^\n]+)\s*\nПароль\s*\n(?P<password>[^\n]+)",
)
CRM_TWO_FA_QR_RE = re.compile(
    r"(?ims)2FA\s*QR\s*\n(?P<secret>[A-Z2-7]{16,})",
)
CRM_DEVELOPER_ID_RE = re.compile(
    r"(?ims)^developer_id\s*\n(?P<developerId>\d{10,})",
)
MASKED_SECRET_RE = re.compile(r"^[•·*]+$")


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


def parse_play_developer_id(value: str) -> str:
    """Developer id from Console URL, Store listing URL, or bare digits."""
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = parse_play_console_url(text)
    if parsed:
        return parsed[0]
    match = PLAY_STORE_DEV_ID_RE.search(text)
    if match:
        return match.group("developerId")
    if re.fullmatch(r"\d{10,}", text):
        return text
    return ""


def _crm_plain_text(html_or_text: str) -> str:
    text = str(html_or_text or "")
    if "<" in text and ">" in text:
        try:
            from bs4 import BeautifulSoup

            text = BeautifulSoup(text, "html.parser").get_text("\n", strip=True)
        except Exception:
            pass
    return text


def extract_crm_account_credentials(html_or_text: str) -> dict[str, str]:
    """Pull login password / 2FA secret / developer id from CRM console drawer HTML."""
    text = _crm_plain_text(html_or_text)
    email = ""
    password = ""
    block = CRM_ACCOUNT_BLOCK_RE.search(text)
    if block:
        email = block.group("email").strip()
        password = block.group("password").strip()
        if MASKED_SECRET_RE.fullmatch(password) or password in {"—", "-", "Проверена", "Не проверена"}:
            password = ""
        if "@" not in email:
            email = ""

    two_fa = ""
    two_fa_match = CRM_TWO_FA_QR_RE.search(text)
    if two_fa_match:
        two_fa = two_fa_match.group("secret").strip().upper()
    if not two_fa:
        otpauth = re.search(r"otpauth://[^\s\"']+", text, re.IGNORECASE)
        if otpauth:
            secret = re.search(r"[?&]secret=([A-Z2-7]+)", otpauth.group(0), re.IGNORECASE)
            if secret:
                two_fa = secret.group(1).upper()

    developer_id = ""
    dev_match = CRM_DEVELOPER_ID_RE.search(text)
    if dev_match:
        developer_id = dev_match.group("developerId")
    if not developer_id:
        developer_id = parse_play_developer_id(text)

    return {
        "login_email": email,
        "password": password,
        "two_fa": two_fa,
        "developer_id": developer_id,
    }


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
