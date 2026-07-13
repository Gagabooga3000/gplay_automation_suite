import html
import json
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import os
import csv
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from ui.theme import StyleManager, ToastNotification
from ui.dashboard import DashboardList, StatCardsBar
from ui.upload_statistics import UploadStatisticsWindow
from ui.automation import maximize_toplevel


CONFIG_PATH = Path("site_config.json")
LEGACY_CONFIG_PATH = Path("config.json")
STATS_CACHE_PATH = Path("data") / "statistics_cache.sqlite3"
APP_LINK_RE = re.compile(r"/store/apps/details\?id=([A-Za-z0-9._]+)")
PROFILE_RE = re.compile(r"\b[A-Z0-9][A-Z0-9_-]*_[A-Z]{2}_\d{2}\.\d{2}\.\d{4}\.\d{2}\b")
UUID_RE = re.compile(r"\b(?:[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.IGNORECASE)
_THREAD_STATE = threading.local()


@dataclass
class Config:
    login_url: str
    consoles_url: str
    email: str
    password: str
    blocked_statuses: list[str]
    octo_command_template: str
    octo_local_api: str
    octo_uuid_by_profile: dict[str, str]
    octo_api_token: str
    octo_cloud_api_base: str
    octo_cloud_api_fallbacks: list[str]


@dataclass
class AppInfo:
    package_id: str
    name: str


@dataclass
class CheckTarget:
    url: str
    profile: str
    console_id: str = ""
    upload_status: str = ""
    uuid: str = "—"
    octo_status: str = "—"
    uploaded_at: str = ""
    last_checked_at: str = ""


@dataclass
class CheckResult:
    target: CheckTarget
    status: str
    apps: list[AppInfo]
    details: str
    error: str = ""
    checked_at: str = ""


@dataclass
class StatisticsDataset:
    records: list[dict[str, object]]
    source: str
    synced_at: str


def now_timestamp() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def normalize_timestamp(value: str) -> str:
    text = str(value or "").strip()
    return text if text else ""


def extract_crm_upload_date(cell) -> str:
    """Extract upload date from CRM column «Даты» (Заливка: DD.MM)."""
    return extract_crm_pipeline_date(cell, "filled_at", "Заливка")


def extract_crm_pipeline_date(cell, field: str, label: str) -> str:
    """Extract a typed CRM pipeline date from its inline date component."""
    if cell is None:
        return ""
    html = str(cell)
    text = cell.get_text("\n", strip=True) if hasattr(cell, "get_text") else html

    segment = re.search(
        rf"farmInlineDateSegments\('(\d{{2}})',\s*'(\d{{2}})',\s*'(\d{{2}})'[^)]*'{re.escape(field)}'",
        html,
    )
    if segment:
        day, month, year = segment.groups()
        return f"{day}.{month}.20{year}"

    match = re.search(rf"{re.escape(label)}:\s*(\d{{2}}\.\d{{2}}(?:\.\d{{4}})?)", text, re.IGNORECASE)
    if match:
        return match.group(1)

    return ""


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
    """Map only clearly recognizable CRM statuses; leave the rest visible as 'Другое'."""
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


PLAY_CONSOLE_IDS_RE = re.compile(r"/developers/(?P<developerId>\d+)/app/(?P<appId>\d+)", re.IGNORECASE)


def parse_play_console_url(value: str) -> tuple[str, str] | None:
    match = PLAY_CONSOLE_IDS_RE.search(str(value or "").strip())
    if not match:
        return None
    return match.group("developerId"), match.group("appId")


def is_play_store_dev_url(value: str) -> bool:
    return "play.google.com/store/apps/dev" in str(value or "").lower()


def open_external_url(url: str) -> bool:
    cleaned = str(url or "").strip()
    if not cleaned:
        return False
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned.lstrip('/')}"
    try:
        webbrowser.open(cleaned)
        return True
    except OSError:
        return False


def _read_json_file(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Файл {path} содержит неверный JSON: {error}") from error


def load_config() -> Config:
    """Load CRM/site configuration.

    Important: Google Play automation config is separate from CRM config.
    - site_config.json: login_url/consoles_url/email/password for the internal site.
    - automation_config.json: generated template for Play Console automation.

    Older builds used config.json for everything, which caused raw KeyError('login_url')
    when config.json contained only automation settings.
    """
    source_path = None
    data = {}

    if CONFIG_PATH.exists():
        source_path = CONFIG_PATH
        data = _read_json_file(CONFIG_PATH)
    elif LEGACY_CONFIG_PATH.exists():
        legacy = _read_json_file(LEGACY_CONFIG_PATH)
        if "login_url" in legacy or "consoles_url" in legacy:
            source_path = LEGACY_CONFIG_PATH
            data = legacy
        else:
            raise RuntimeError(
                "Не найден site_config.json с настройками сайта. "
                "Сейчас config.json похож на шаблон Google Play automation и не содержит login_url.\n\n"
                "Что сделать:\n"
                "1) Скопируй site_config.example.json в site_config.json.\n"
                "2) Заполни login_url, consoles_url, email, password.\n"
                "3) Запусти программу снова.\n\n"
                "Старый config.json больше не используется для входа на сайт; он нужен только как шаблон автоматизации."
            )
    else:
        raise FileNotFoundError(
            "Не найден site_config.json. Скопируй site_config.example.json в site_config.json и заполни доступы к сайту."
        )

    required = ["login_url", "consoles_url", "email", "password"]
    missing = [key for key in required if not str(data.get(key, "")).strip()]
    if missing:
        raise RuntimeError(
            f"В {source_path} не заполнены обязательные поля: {', '.join(missing)}. "
            "Заполни их и нажми «Заполнить с сайта» снова."
        )

    return Config(
        login_url=str(data.get("login_url", "")).strip(),
        consoles_url=str(data.get("consoles_url", "")).strip(),
        email=str(data.get("email", "")).strip(),
        password=str(data.get("password", "")),
        blocked_statuses=data.get("blocked_statuses", []),
        octo_command_template=data.get("octo_command_template", ""),
        octo_local_api=data.get("octo_local_api", "http://127.0.0.1:58888/api/profiles/start"),
        octo_uuid_by_profile=data.get("octo_uuid_by_profile", {}),
        octo_api_token=data.get("octo_api_token", ""),
        octo_cloud_api_base=data.get("octo_cloud_api_base", "https://app.octobrowser.net/api/v2/automation"),
        octo_cloud_api_fallbacks=data.get(
            "octo_cloud_api_fallbacks",
            [
                "https://app.octobrowser-mirror1.com/api/v2/automation",
                "https://app.octobrowser-mirror1.net/api/v2/automation",
                "https://app.octobrowser-mirror1.org/api/v2/automation",
            ],
        ),
    )


def normalize_status(value: str) -> str:
    value = value.replace(".", " ")
    return re.sub(r"\s+", " ", value.strip().lower())


def is_blocked_status(status: str, blocked_statuses: list[str]) -> bool:
    normalized = normalize_status(status)
    blocked = {normalize_status(item) for item in blocked_statuses}
    return normalized in blocked


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        }
    )
    return session


def login_to_admin(session: requests.Session, config: Config) -> None:
    login_page = session.get(config.login_url, timeout=25)
    login_page.raise_for_status()

    soup = BeautifulSoup(login_page.text, "html.parser")
    csrf = soup.select_one('meta[name="csrf-token"]')
    component = soup.select_one('[wire\\:snapshot][wire\\:id][wire\\:name*="Login"]')
    script = soup.select_one("script[data-update-uri]")

    if not csrf or not component or not script:
        raise RuntimeError("Не удалось найти Livewire-форму входа")

    payload = {
        "_token": csrf["content"],
        "components": [
            {
                "snapshot": html.unescape(component["wire:snapshot"]),
                "updates": {
                    "data.email": config.email,
                    "data.password": config.password,
                    "data.remember": False,
                },
                "calls": [{"path": "", "method": "authenticate", "params": []}],
            }
        ],
    }

    response = session.post(
        script["data-update-uri"],
        json=payload,
        timeout=25,
        headers={
            "X-CSRF-TOKEN": csrf["content"],
            "X-Livewire": "true",
            "Accept": "application/json, text/plain, */*",
            "Referer": login_page.url,
        },
    )
    response.raise_for_status()


def expand_table_records(session: requests.Session, page_html: str, page_url: str, per_page: str = "500") -> str:
    soup = BeautifulSoup(page_html, "html.parser")
    csrf = soup.select_one('meta[name="csrf-token"]')
    component = (
        soup.select_one('[wire\\:snapshot][wire\\:name*="ManageAppUploadConsoles"]')
        or soup.select_one('[wire\\:snapshot][wire\\:name*="ManageWarehouseConsoles"]')
        or soup.select_one(".fi-resource-app-upload-consoles[wire\\:snapshot]")
        or soup.select_one(".fi-resource-warehouse-consoles[wire\\:snapshot]")
    )
    script = soup.select_one("script[data-update-uri]")

    if not csrf or not component or not script:
        return page_html

    payload = {
        "_token": csrf["content"],
        "components": [
            {
                "snapshot": html.unescape(component["wire:snapshot"]),
                "updates": {"tableRecordsPerPage": per_page},
                "calls": [],
            }
        ],
    }

    response = session.post(
        script["data-update-uri"],
        json=payload,
        timeout=60,
        headers={
            "X-CSRF-TOKEN": csrf["content"],
            "X-Livewire": "true",
            "Accept": "application/json, text/plain, */*",
            "Referer": page_url,
        },
    )
    response.raise_for_status()

    data = response.json()
    return data["components"][0].get("effects", {}).get("html") or page_html


def extract_uuid_from_modal(modal_html: str) -> str:
    return extract_octo_uuid_from_console_page(modal_html)


def extract_octo_uuid_from_console_page(page_html: str) -> str:
    if not page_html:
        return "—"

    patterns = [
        r"Octo UUID:\s*([0-9a-f]{32})\b",
        r"Profile UUID Octo[\s\S]{0,300}?<code[^>]*>\s*([0-9a-f]{32})\s*</code>",
        r"Octo:\s*([0-9a-f]{32})\b",
        r"copyRegistrationField\('([0-9a-f]{32})'\)",
    ]
    for pattern in patterns:
        match = re.search(pattern, page_html, re.IGNORECASE)
        if match:
            return match.group(1).lower()

    text = BeautifulSoup(page_html, "html.parser").get_text("\n", strip=True)
    for pattern in (
        r"Octo UUID:\s*([0-9a-f]{32})",
        r"Profile UUID Octo\s*([0-9a-f]{32})",
        r"Octo:\s*([0-9a-f]{32})",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).lower()

    return "—"


def enrich_targets_with_uuid(session: requests.Session, page_html: str, page_url: str, targets: list[CheckTarget]) -> None:
    soup = BeautifulSoup(page_html, "html.parser")
    csrf = soup.select_one('meta[name="csrf-token"]')
    component = (
        soup.select_one('[wire\\:snapshot][wire\\:name*="ManageAppUploadConsoles"]')
        or soup.select_one(".fi-resource-app-upload-consoles[wire\\:snapshot]")
    )
    script = soup.select_one("script[data-update-uri]")

    if not csrf or not component or not script:
        return

    snapshot = html.unescape(component["wire:snapshot"])
    update_uri = script["data-update-uri"]
    csrf_token = csrf["content"]

    for target in targets:
        payload = {
            "_token": csrf_token,
            "components": [
                {
                    "snapshot": snapshot,
                    "updates": {},
                    "calls": [
                        {
                            "path": "",
                            "method": "selectConsole",
                            "params": [target.console_id],
                        }
                    ],
                }
            ],
        }

        try:
            response = session.post(
                update_uri,
                json=payload,
                timeout=35,
                headers={
                    "X-CSRF-TOKEN": csrf_token,
                    "X-Livewire": "true",
                    "Accept": "application/json, text/plain, */*",
                    "Referer": page_url,
                },
            )
            response.raise_for_status()
            data = response.json()
            component_response = data["components"][0]
            snapshot = component_response.get("snapshot", snapshot)
            effects = component_response.get("effects", {})
            if isinstance(effects, dict):
                page_html = effects.get("html") or effects.get("partials", {}).get("action-modals", "")
            else:
                page_html = ""
            target.uuid = extract_octo_uuid_from_console_page(page_html)
        except Exception:
            target.uuid = "—"


def open_console_in_octo(target: CheckTarget, command_template: str, local_api: str) -> tuple[bool, str]:
    if target.uuid == "—":
        return False, "UUID не найден"

    try:
        if command_template:
            command = command_template.format(url=target.url, uuid=target.uuid, profile=target.profile)
            subprocess.Popen(command, shell=True)
            return True, "Открыто в Octo"

        response = requests.post(
            local_api,
            json={"uuid": target.uuid, "headless": False, "debug_port": True},
            timeout=25,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("error"):
            return False, f"Octo API: {data.get('error')}"
        debug_port = data.get("debug_port")
        return True, f"Запущено в Octo (port {debug_port})"
    except requests.RequestException as error:
        return False, f"Octo API недоступен: {error}"
    except Exception as error:
        return False, f"Ошибка: {error}"


def resolve_target_uuid(target: CheckTarget, config: Config) -> str:
    if target.uuid != "—":
        return target.uuid

    by_profile = config.octo_uuid_by_profile.get(target.profile, "")
    if by_profile:
        return by_profile.strip()

    return "—"


def fetch_octo_uuid_by_profile(profile: str, config: Config, cache: dict[str, str]) -> str:
    if profile in cache:
        return cache[profile]

    if not config.octo_api_token:
        return "—"

    payload = None
    endpoints = [config.octo_cloud_api_base, *config.octo_cloud_api_fallbacks]
    for base in endpoints:
        endpoint = f"{base.rstrip('/')}/profiles"
        try:
            response = requests.get(
                endpoint,
                params={"search": profile, "page_len": 100, "page": 0},
                headers={"X-Octo-Api-Token": config.octo_api_token},
                timeout=25,
            )
            response.raise_for_status()
            payload = response.json()
            break
        except requests.exceptions.SSLError:
            continue
        except Exception:
            continue

    if payload is None:
        return "—"

    candidates = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(candidates, list):
        return "—"

    profile_lower = profile.lower()

    def pick_uuid(item: dict) -> str:
        raw = str(item.get("uuid", "")).strip()
        return raw if UUID_RE.fullmatch(raw) else ""

    exact_uuid = ""
    fuzzy_uuid = ""
    for item in candidates:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        uuid = pick_uuid(item)
        if not uuid:
            continue
        if title.lower() == profile_lower:
            exact_uuid = uuid
            break
        if profile_lower in title.lower() and not fuzzy_uuid:
            fuzzy_uuid = uuid

    found = exact_uuid or fuzzy_uuid or "—"
    if found != "—":
        cache[profile] = found
    return found


def check_octo_api_health(config: Config) -> tuple[bool, str]:
    local_endpoint = re.sub(
        r"/api/profiles/start/?$",
        "/api/profiles/active",
        config.octo_local_api.rstrip("/"),
        flags=re.IGNORECASE,
    )
    local_message = ""
    try:
        local_response = requests.get(local_endpoint, timeout=8)
        local_response.raise_for_status()
        local_payload = local_response.json()
        active_count = len(local_payload) if isinstance(local_payload, list) else len(local_payload.get("data", []))
        local_message = f"Octo Local API OK. Активных профилей: {active_count}."
    except Exception as error:
        local_message = f"Octo Local API недоступен: {error}"

    if not config.octo_api_token:
        if local_message.startswith("Octo Local API OK"):
            return True, local_message + " Cloud API token не задан — поиск UUID через облако отключён."
        return False, local_message

    endpoints = [config.octo_cloud_api_base, *config.octo_cloud_api_fallbacks]
    payload = None
    used_endpoint = ""
    last_error = ""
    for base in endpoints:
        endpoint = f"{base.rstrip('/')}/profiles"
        try:
            response = requests.get(
                endpoint,
                params={"page_len": 10, "page": 0},
                headers={"X-Octo-Api-Token": config.octo_api_token},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            used_endpoint = base
            break
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else "?"
            return False, f"Octo API вернул HTTP {status}"
        except Exception as error:
            last_error = str(error)
            continue

    if payload is None:
        return False, f"Ошибка подключения к Octo API: {last_error}"

    total = payload.get("total")
    if total is not None:
        return True, f"{local_message} Cloud API OK ({used_endpoint}). Профилей в аккаунте: {total}"
    return True, f"{local_message} Cloud API OK ({used_endpoint}). Ключ валиден."


def extract_profile(console_text: str, console_id: str) -> str:
    profile_match = PROFILE_RE.search(console_text)
    if profile_match:
        return profile_match.group(0)

    pattern = rf"Консоль\s*#?{re.escape(console_id)}\s+(.+?)\s+play\.google\.com"
    match = re.search(pattern, console_text, flags=re.IGNORECASE)
    if match:
        value = match.group(1).strip()
        profile_match = PROFILE_RE.search(value)
        return profile_match.group(0) if profile_match else value

    cleaned = re.sub(r"Консоль\s*#?\d+", "", console_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{12,}\b", "", cleaned)
    cleaned = re.sub(r"play\.google\.com.*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("Открыть", "").replace("Копировать", "")
    profile_match = PROFILE_RE.search(cleaned)
    return profile_match.group(0) if profile_match else cleaned.strip() or f"Консоль #{console_id}"


def get_crm_table_cell(row, data_column: str, fallback_index: int | None = None):
    """Prefer stable Filament column IDs; table positions change when CRM adds columns."""
    cell = row.select_one(f'td[data-column="{data_column}"]')
    if cell is not None:
        return cell
    cells = row.select("td")
    if fallback_index is not None and len(cells) > fallback_index:
        return cells[fallback_index]
    return None


def parse_consoles(html_text: str, blocked_statuses: list[str]) -> list[CheckTarget]:
    soup = BeautifulSoup(html_text, "html.parser")
    targets: list[CheckTarget] = []

    for row in soup.select("table tbody tr"):
        cells = row.select("td")
        if len(cells) < 3:
            continue

        id_cell = get_crm_table_cell(row, "id", 1)
        console_cell = get_crm_table_cell(row, "app_upload_console_link", 2)
        status_cell = get_crm_table_cell(row, "app_upload_status", 4)
        dates_cell = get_crm_table_cell(row, "app_upload_dates", 7)
        if id_cell is None or console_cell is None:
            continue
        console_id = id_cell.get_text(" ", strip=True)
        console_text = console_cell.get_text(" ", strip=True)
        upload_status = status_cell.get_text(" ", strip=True) if status_cell else ""
        uploaded_at = extract_crm_upload_date(dates_cell)

        if is_blocked_status(upload_status, blocked_statuses):
            continue

        link = next(
            (
                anchor.get("href", "")
                for anchor in console_cell.select("a[href]")
                if "play.google.com/store/apps/dev" in anchor.get("href", "")
            ),
            "",
        )
        if not link:
            continue

        targets.append(
            CheckTarget(
                url=link,
                profile=extract_profile(console_text, console_id),
                console_id=console_id,
                upload_status=upload_status,
                uploaded_at=uploaded_at,
            )
        )

    return targets


def parse_upload_statistics_records(html_text: str) -> list[dict[str, object]]:
    """Extract every dated CRM record, including blocked ones, for local aggregation."""
    soup = BeautifulSoup(html_text, "html.parser")
    records: list[dict[str, object]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in soup.select("table tbody tr"):
        cells = row.select("td")
        if len(cells) < 3:
            continue
        id_cell = get_crm_table_cell(row, "id", 1)
        console_cell = get_crm_table_cell(row, "app_upload_console_link", 2)
        status_cell = get_crm_table_cell(row, "app_upload_status", 4)
        dates_cell = get_crm_table_cell(row, "app_upload_dates", 7)
        geo_cell = get_crm_table_cell(row, "geo", 3)
        responsible_cell = get_crm_table_cell(row, "app_upload_responsible", 8)
        if id_cell is None:
            continue
        console_id = id_cell.get_text(" ", strip=True)
        status = status_cell.get_text(" ", strip=True) if status_cell else ""
        uploaded_at = extract_crm_upload_date(dates_cell)
        uploaded_on = parse_crm_upload_date(uploaded_at)
        moderation_on = parse_crm_upload_date(
            extract_crm_pipeline_date(dates_cell, "app_moderation_sent_at", "В модерку")
        )
        if not uploaded_on:
            continue
        key = (console_id, uploaded_at, status)
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "console_id": console_id,
                "profile": extract_profile(console_cell.get_text(" ", strip=True), console_id) if console_cell else console_id,
                "source": "upload",
                "uploaded_at": uploaded_at,
                "uploaded_on": uploaded_on,
                "status": status or "Без статуса",
                "outcome": classify_upload_outcome(status),
                "geo": geo_cell.get_text(" ", strip=True) if geo_cell else "—",
                "responsible": responsible_cell.get_text(" ", strip=True) if responsible_cell else "Не назначен",
                "moderation_on": moderation_on,
                "url": next((a.get("href", "") for a in (console_cell.select("a[href]") if console_cell else []) if "play.google.com" in a.get("href", "")), ""),
            }
        )
    return records


def parse_warehouse_publications(html_text: str) -> list[dict[str, object]]:
    """Find consoles with an application in the warehouse, the only publication signal."""
    soup = BeautifulSoup(html_text, "html.parser")
    published: list[dict[str, object]] = []
    for row in soup.select("table tbody tr"):
        id_cell = get_crm_table_cell(row, "id", 1)
        console_cell = get_crm_table_cell(row, "warehouse_console_link", 2)
        status_cell = get_crm_table_cell(row, "warehouse_status", 4)
        dates_cell = get_crm_table_cell(row, "warehouse_dates", 8)
        if not id_cell or not console_cell or not status_cell:
            continue
        warehouse_status = normalize_status(status_cell.get_text(" ", strip=True))
        if "с прилой" not in warehouse_status and "с прилой" not in warehouse_status.replace("·", " "):
            continue
        console_id = id_cell.get_text(" ", strip=True)
        profile = extract_profile(console_cell.get_text(" ", strip=True), console_id).casefold()
        uploaded_at = extract_crm_pipeline_date(dates_cell, "app_published_at", "Залита")
        uploaded_on = parse_crm_upload_date(uploaded_at)
        geo_cell = get_crm_table_cell(row, "geo", 3)
        responsible_cell = get_crm_table_cell(row, "warehouse_responsible", 10)
        published.append(
            {
                "console_id": console_id,
                "profile": profile,
                "uploaded_at": uploaded_at,
                "uploaded_on": uploaded_on,
                "status": status_cell.get_text(" ", strip=True),
                "outcome": "Опубликовано",
                "source": "warehouse",
                "geo": geo_cell.get_text(" ", strip=True) if geo_cell else "—",
                "responsible": responsible_cell.get_text(" ", strip=True) if responsible_cell else "Не назначен",
                "moderation_on": None,
                "url": next((a.get("href", "") for a in console_cell.select("a[href]") if "play.google.com" in a.get("href", "")), ""),
            }
        )
    return published


def load_consoles_from_site() -> list[CheckTarget]:
    config = load_config()
    session = make_session()
    login_to_admin(session, config)

    response = session.get(config.consoles_url, timeout=25)
    response.raise_for_status()

    if "/login" in response.url:
        raise RuntimeError("Вход не выполнен: сайт снова открыл страницу логина")

    full_table_html = expand_table_records(session, response.text, response.url)
    targets = parse_consoles(full_table_html, config.blocked_statuses)
    enrich_targets_with_uuid(session, response.text, response.url, targets)
    return targets


def _save_statistics_cache(records: list[dict[str, object]]) -> str:
    """Atomically replace the local statistics snapshot after a successful CRM sync."""
    if not records:
        raise RuntimeError("CRM вернула пустой набор статистики — кэш не перезаписан")
    STATS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    synced_at = now_timestamp()

    def serialize(value):
        return value.isoformat() if isinstance(value, date) else value

    with sqlite3.connect(STATS_CACHE_PATH) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS statistics_snapshot (payload TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS statistics_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("DELETE FROM statistics_snapshot")
        connection.executemany(
            "INSERT INTO statistics_snapshot(payload) VALUES (?)",
            [(json.dumps(record, ensure_ascii=False, default=serialize),) for record in records],
        )
        connection.execute(
            "INSERT OR REPLACE INTO statistics_meta(key, value) VALUES ('synced_at', ?)",
            (synced_at,),
        )
    return synced_at


def _load_statistics_cache() -> StatisticsDataset | None:
    if not STATS_CACHE_PATH.exists():
        return None
    try:
        with sqlite3.connect(STATS_CACHE_PATH) as connection:
            rows = connection.execute("SELECT payload FROM statistics_snapshot").fetchall()
            synced = connection.execute(
                "SELECT value FROM statistics_meta WHERE key = 'synced_at'"
            ).fetchone()
    except sqlite3.Error:
        return None
    records: list[dict[str, object]] = []
    for (payload,) in rows:
        record = json.loads(payload)
        for key in ("uploaded_on", "moderation_on", "published_on"):
            if record.get(key):
                try:
                    record[key] = date.fromisoformat(record[key])
                except ValueError:
                    record[key] = None
        records.append(record)
    return StatisticsDataset(records, "cache", synced[0] if synced else "неизвестно")


def _fetch_upload_statistics_from_site() -> list[dict[str, object]]:
    """Load current CRM and warehouse records in one authenticated session."""
    config = load_config()
    session = make_session()
    login_to_admin(session, config)
    response = session.get(config.consoles_url, timeout=25)
    response.raise_for_status()
    if "/login" in response.url:
        raise RuntimeError("Вход не выполнен: сайт снова открыл страницу логина")
    full_table_html = expand_table_records(session, response.text, response.url, per_page="500")
    records = parse_upload_statistics_records(full_table_html)
    warehouse_url = f"{urlparse(config.consoles_url).scheme}://{urlparse(config.consoles_url).netloc}/admin/warehouse-consoles"
    warehouse_response = session.get(warehouse_url, timeout=25)
    warehouse_response.raise_for_status()
    warehouse_html = expand_table_records(session, warehouse_response.text, warehouse_response.url, per_page="500")
    return [*records, *parse_warehouse_publications(warehouse_html)]


def load_upload_statistics_from_site() -> StatisticsDataset:
    """Use a fresh CRM snapshot, falling back to the last successful local snapshot."""
    try:
        records = _fetch_upload_statistics_from_site()
        return StatisticsDataset(records, "live", _save_statistics_cache(records))
    except Exception as live_error:
        cached = _load_statistics_cache()
        if cached is not None and cached.records:
            return cached
        raise RuntimeError(
            f"Не удалось загрузить статистику из CRM и локальный кэш ещё не создан: {live_error}"
        ) from live_error


def normalize_uuid(value: str) -> str:
    match = UUID_RE.search(value or "")
    if not match:
        return ""
    return match.group(0).lower().replace("-", "")


GAME_STORE_CATEGORIES = {
    "action", "adventure", "arcade", "board", "card", "casino", "casual",
    "educational", "music", "puzzle", "racing", "role playing",
    "simulation", "sports", "strategy", "trivia", "word",
}


def infer_store_application_type(category: str) -> str:
    normalized = (category or "").strip().lower()
    return "Game" if normalized in GAME_STORE_CATEGORIES else "App"


def parse_manual_targets(raw_text: str) -> list[CheckTarget]:
    targets: list[CheckTarget] = []

    for line_number, raw_line in enumerate(raw_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        parts = [part.strip() for part in re.split(r"\t+|\s{2,}", line) if part.strip()]
        if len(parts) == 1:
            parts = raw_line.strip().split()
        if not parts:
            continue

        url = ""
        profile = ""
        uuid = ""

        for part in parts:
            normalized = normalize_uuid(part)
            if normalized:
                uuid = normalized
                continue
            if part.startswith(("http://", "https://")):
                url = part
                continue
            if not profile:
                profile = part

        if not url and not uuid and len(parts) == 1:
            raise ValueError(
                f"Строка {line_number}: укажите Octo UUID, ссылку Play Console или оба значения"
            )

        if url:
            host = urlparse(url).netloc.lower()
            if "play.google.com" not in host:
                raise ValueError(f"Строка {line_number}: это не ссылка Google Play")

        if not profile:
            if uuid:
                profile = f"Octo {uuid[:8]}"
            elif url:
                profile = f"Консоль {line_number}"
            else:
                profile = f"Строка {line_number}"

        console_id = uuid[:8] if uuid else f"manual-{line_number}"
        targets.append(
            CheckTarget(
                url=url,
                profile=profile,
                console_id=console_id,
                upload_status="Ручной ввод",
                uuid=uuid or "—",
                uploaded_at=now_timestamp(),
            )
        )

    if not targets:
        raise ValueError("Добавьте хотя бы одну строку: UUID, ссылку Play Console или UUID + ссылку")

    return targets


def load_manual_targets(raw_text: str, config: Config | None = None) -> list[CheckTarget]:
    targets = parse_manual_targets(raw_text)
    if not config:
        return targets

    uuid_cache: dict[str, str] = {}
    for target in targets:
        target.uuid = resolve_target_uuid(target, config)
        if target.uuid == "—":
            target.uuid = fetch_octo_uuid_by_profile(target.profile, config, uuid_cache)
    return targets


def fetch_page(url: str) -> str:
    session = getattr(_THREAD_STATE, "http_session", None)
    if session is None:
        session = make_session()
        _THREAD_STATE.http_session = session
    response = session.get(url, timeout=25)
    response.raise_for_status()
    return response.text


def looks_like_google_play_error(page: str) -> str:
    soup = BeautifulSoup(page, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = soup.get_text(" ", strip=True).lower()

    if "we're sorry, the requested url was not found" in text:
        return "Страница не найдена"
    if "requested url was not found" in text:
        return "Страница не найдена"
    if "item not found" in text or "not found" in title.lower():
        return "Страница не найдена"
    if "не найден" in text and "google play" in text:
        return "Страница не найдена"

    return ""


def clean_app_name(value: str, package_id: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = value.replace(package_id, "").strip(" -|")
    if not value or value.lower() in {"play.google.com", "google play"}:
        return "Название не найдено"
    return value[:120]


def extract_apps(page: str) -> list[AppInfo]:
    soup = BeautifulSoup(html.unescape(page), "html.parser")
    found: dict[str, AppInfo] = {}

    for anchor in soup.select('a[href*="/store/apps/details?id="]'):
        href = anchor.get("href", "")
        match = APP_LINK_RE.search(href)
        if not match:
            continue

        package_id = match.group(1)
        raw_name = anchor.get("aria-label") or anchor.get_text(" ", strip=True)
        if not raw_name:
            parent = anchor.find_parent(["div", "section"])
            raw_name = parent.get_text(" ", strip=True) if parent else ""

        found.setdefault(package_id, AppInfo(package_id=package_id, name=clean_app_name(raw_name, package_id)))

    return sorted(found.values(), key=lambda item: item.package_id)


def check_target(target: CheckTarget) -> CheckResult:
    checked_at = now_timestamp()
    target.last_checked_at = checked_at

    def make_result(status: str, apps: list[AppInfo], details: str, error: str = "") -> CheckResult:
        return CheckResult(target, status, apps, details, error, checked_at=checked_at)

    try:
        page = fetch_page(target.url)
    except requests.HTTPError as error:
        code = error.response.status_code if error.response is not None else "?"
        return make_result("Ошибка", [], "Ссылка не открылась", f"HTTP {code}")
    except requests.RequestException as error:
        return make_result("Ошибка", [], "Ссылка не открылась", str(error))
    except Exception as error:
        return make_result("Ошибка", [], "Ссылка не открылась", str(error))

    page_error = looks_like_google_play_error(page)
    if page_error:
        return make_result("Ошибка", [], "Google Play вернул страницу ошибки", page_error)

    apps = extract_apps(page)
    if apps:
        return make_result("Есть", apps, f"Найдено приложений: {len(apps)}", "")

    return make_result("Нет", [], "На странице не найдено приложений", "")


class ScrollableFrame(ttk.Frame):
    """Legacy scroll frame — avoid bind_all (hurts performance)."""

    def __init__(self, container, *args, **kwargs):
        super().__init__(container, *args, **kwargs)
        canvas = tk.Canvas(self, bg=StyleManager.BG_ROOT, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        self.scrollable_frame = ttk.Frame(canvas, style="Root.TFrame")

        self.scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )

        canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<MouseWheel>", _on_mousewheel)
        self.scrollable_frame.bind("<MouseWheel>", _on_mousewheel)

class AppChecker(tk.Tk):
    def __init__(self) -> None:
        super().__init__()

        self.title("Google Play Console Checker")
        self.geometry("1360x860")
        self.minsize(1120, 720)

        self._targets: list[CheckTarget] = []
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._is_busy = False
        self._automation_running = False
        self._automation_stop_requested = False
        self._automation_process: subprocess.Popen | None = None
        self._automation_start_button: ttk.Button | None = None
        self._automation_stop_buttons: list[ttk.Button] = []
        self._summary_total = 0
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._console_item_by_id: dict[str, str] = {}
        self._automation_window = None
        self._automation_tabs = None
        self._automation_vars: dict[str, object] = {}
        self._automation_full_description = None
        self._automation_release_notes = None
        self._automation_login_instructions = None
        self._automation_log_text = None
        self._automation_log_console = None
        self._stat_cards_job: str | None = None
        self._poll_job: str | None = None

        self._configure_style()
        self._build_ui()

    def _configure_style(self) -> None:
        StyleManager.apply(self)

    def _dialog_parent(self) -> tk.Misc:
        if self._automation_window is not None and self._automation_window.winfo_exists():
            self._automation_window.lift()
            self._automation_window.focus_force()
            return self._automation_window
        return self

    def _automation_show_message(self, title: str, message: str, *, kind: str = "error") -> None:
        self._append_automation_log(f"\n[{title}] {message}\n")
        if self._automation_tabs is not None and self._automation_tabs.notebook.winfo_exists():
            self._automation_tabs.select_by_index(4)
        parent = self._dialog_parent()
        if kind == "info":
            messagebox.showinfo(title, message, parent=parent)
        elif kind == "warning":
            messagebox.showwarning(title, message, parent=parent)
        else:
            messagebox.showerror(title, message, parent=parent)

    def export_to_csv(self) -> None:
        if not getattr(self, "_last_results", None):
            messagebox.showinfo("Пусто", "Нет результатов для экспорта.")
            return

        filepath = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not filepath:
            return

        try:
            with open(filepath, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file, delimiter=";")
                writer.writerow([
                    "Профиль", "UUID", "Итог", "Приложение (Package)", "Детали", "Ошибка",
                    "uploaded_at", "last_checked_at", "checked_at",
                ])
                for res in self._last_results:
                    apps_str = " | ".join(f"{a.name} ({a.package_id})" for a in res.apps) if res.apps else ""
                    writer.writerow([
                        res.target.profile,
                        res.target.uuid,
                        res.status,
                        apps_str,
                        res.details,
                        res.error,
                        res.target.uploaded_at or "—",
                        res.target.last_checked_at or "—",
                        res.checked_at or "—",
                    ])
            ToastNotification.show(self, f"Сохранено: {os.path.basename(filepath)}", kind="success")
        except Exception as error:
            messagebox.showerror("Ошибка экспорта", str(error))

    def import_from_csv(self) -> None:
        filepath = filedialog.askopenfilename(filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not filepath:
            return
        try:
            with open(filepath, "r", encoding="utf-8-sig", newline="") as file:
                sample = file.read(4096)
                file.seek(0)
                delimiter = ";" if sample.count(";") >= sample.count(",") else ","
                reader = csv.DictReader(file, delimiter=delimiter)
                imported: list[CheckTarget] = []
                for row in reader:
                    profile = (row.get("Профиль") or row.get("profile") or "").strip()
                    if not profile:
                        continue
                    imported.append(
                        CheckTarget(
                            url=(row.get("url") or row.get("URL") or row.get("Ссылка") or "").strip(),
                            profile=profile,
                            console_id=(row.get("ID") or row.get("id") or row.get("console_id") or profile).strip(),
                            upload_status=(row.get("Статус") or row.get("upload_status") or "Импорт CSV").strip(),
                            uuid=(row.get("UUID") or row.get("uuid") or "—").strip() or "—",
                            uploaded_at=normalize_timestamp(row.get("uploaded_at") or row.get("Залито") or row.get("upload_date") or row.get("date") or row.get("даты") or ""),
                            last_checked_at=normalize_timestamp(row.get("last_checked_at") or row.get("Последняя проверка") or ""),
                        )
                    )
            if not imported:
                messagebox.showwarning("Импорт CSV", "В файле не найдено строк с профилем.")
                return
            self._targets = imported
            self._fill_consoles(imported)
            self.result_panel.set_data([])
            self._last_results = []
            ToastNotification.show(self, f"Импортировано консолей: {len(imported)}", kind="success")
        except Exception as error:
            messagebox.showerror("Импорт CSV", str(error))

    def _build_ui(self) -> None:
        root = ttk.Frame(self, style="Root.TFrame", padding=18)
        root.pack(fill=tk.BOTH, expand=True)
        root.rowconfigure(3, weight=1)
        root.columnconfigure(0, weight=1)

        topbar = ttk.Frame(root, style="Root.TFrame")
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        topbar.columnconfigure(0, weight=1)

        title_block = ttk.Frame(topbar, style="Root.TFrame")
        title_block.grid(row=0, column=0, sticky="w")
        ttk.Label(title_block, text="Google Play Console Checker", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            title_block,
            text="Dashboard для мониторинга консолей, проверки публикаций и автоматизации Play Console.",
            style="Muted.TLabel",
        ).pack(anchor=tk.W, pady=(4, 0))

        toolbar = ttk.Frame(topbar, style="Root.TFrame")
        toolbar.grid(row=0, column=1, sticky="e")

        button_defs = [
            ("load_button", "Загрузить с сайта", "Primary.TButton", self.start_load),
            ("statistics_button", "Статистика", "Secondary.TButton", self.start_load_statistics),
            ("manual_load_button", "Загрузить вручную", "Secondary.TButton", self.open_manual_load_dialog),
            ("import_button", "Импорт CSV", "Secondary.TButton", self.import_from_csv),
            ("check_button", "Проверить", "Primary.TButton", self.start_check),
            ("open_octo_button", "Открыть в Octo", "Secondary.TButton", self.start_open_octo),
            ("automation_button", "Автоматизация", "Secondary.TButton", self.open_automation_window),
            ("export_button", "Экспорт CSV", "Secondary.TButton", self.export_to_csv),
            ("clear_button", "Очистить", "Danger.TButton", self.clear_all),
        ]
        for idx, (attr, text, style, command) in enumerate(button_defs):
            btn = ttk.Button(toolbar, text=text, style=style, command=command)
            btn.grid(row=idx // 4, column=idx % 4, padx=(8 if idx % 4 else 0, 0), pady=(0 if idx < 4 else 6, 0))
            setattr(self, attr, btn)

        self.stat_cards = StatCardsBar(
            root,
            [
                ("total", "Всего консолей"),
                ("moderation", "На модерации"),
                ("published", "Опубликовано"),
                ("errors", "Ошибки / проблемы"),
                ("unchecked", "Не проверено"),
            ],
        )
        self.stat_cards.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        panes = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        panes.grid(row=3, column=0, sticky="nsew", pady=(0, 12))

        left_card = ttk.Frame(panes, style="Card.TFrame", padding=16)
        right_card = ttk.Frame(panes, style="Card.TFrame", padding=16)
        panes.add(left_card, weight=5)
        panes.add(right_card, weight=6)

        ttk.Label(left_card, text="Консоли", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.console_count_label = ttk.Label(left_card, text="Пока нет данных", style="CardMuted.TLabel")
        self.console_count_label.pack(anchor=tk.W, pady=(4, 10))

        self.console_panel = DashboardList(
            left_card,
            mode="console",
            show_checkboxes=True,
            empty_text="Консоли не загружены. Загрузите с сайта, вручную или импортируйте CSV.",
            on_double_click=lambda row: open_external_url(row.get("url", "")) if row.get("url") else None,
        )
        self.console_panel.pack(fill=tk.BOTH, expand=True)

        ttk.Label(right_card, text="Результаты проверки", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.result_count_label = ttk.Label(right_card, text="Здесь появятся итоги проверки приложений", style="CardMuted.TLabel")
        self.result_count_label.pack(anchor=tk.W, pady=(4, 10))

        self.result_panel = DashboardList(
            right_card,
            mode="result",
            empty_text="Пока нет результатов проверки",
            on_double_click=self.show_details_modal,
        )
        self.result_panel.pack(fill=tk.BOTH, expand=True)

        bottom_bar = ttk.Frame(root, style="Card.TFrame", padding=(16, 12))
        bottom_bar.grid(row=4, column=0, sticky="ew")
        bottom_bar.columnconfigure(1, weight=1)

        self.status_label = ttk.Label(bottom_bar, text="Готово", style="StatValue.TLabel")
        self.status_label.grid(row=0, column=0, sticky="w")

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(bottom_bar, variable=self.progress_var, maximum=100, mode="determinate", style="Horizontal.TProgressbar")
        self.progress_bar.grid(row=0, column=1, sticky="ew", padx=18)

        self.quick_stat_label = ttk.Label(bottom_bar, text="Загрузите консоли для начала работы", style="CardMuted.TLabel")
        self.quick_stat_label.grid(row=0, column=2, sticky="e")

        self.input_text = tk.Text(self)
        self._update_stat_cards()

    def _update_stat_cards(self) -> None:
        total = len(self._targets)
        moderation = 0
        published = 0
        errors = self._summary_errors
        unchecked = 0
        for target in self._targets:
            status = (target.upload_status or "").lower()
            if any(x in status for x in ("модер", "review", "draft", "чернов")):
                moderation += 1
            if any(x in status for x in ("publish", "live", "опублик", "active")):
                published += 1
            if not target.last_checked_at:
                unchecked += 1
        self.stat_cards.set_values({
            "total": total,
            "moderation": moderation,
            "published": published,
            "errors": errors,
            "unchecked": unchecked,
        })

    def _schedule_stat_cards_update(self) -> None:
        if self._stat_cards_job is not None:
            return
        self._stat_cards_job = self.after(400, self._run_stat_cards_update)

    def _run_stat_cards_update(self) -> None:
        self._stat_cards_job = None
        self._update_stat_cards()

    def show_details_modal(self, row_data):
        win = tk.Toplevel(self)
        win.title("Детали проверки")
        win.geometry("680x460")
        win.configure(bg=StyleManager.BG_ROOT)
        win.transient(self)

        frame = ttk.Frame(win, style="Root.TFrame", padding=20)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text=f"Профиль: {row_data.get('profile', '')}", style="CardTitle.TLabel").pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(frame, text=f"Итог: {row_data.get('status', '')}", style="StatValue.TLabel").pack(anchor=tk.W)
        ttk.Label(frame, text=f"Проверено: {row_data.get('checked_at', '—')}", style="Muted.TLabel").pack(anchor=tk.W, pady=(4, 0))

        ttk.Label(frame, text="Приложения", style="SectionTitle.TLabel").pack(anchor=tk.W, pady=(14, 0))
        apps_text = StyleManager.text_widget(frame, height=4, wrap=tk.WORD)
        apps_text.insert("1.0", row_data.get("apps", ""))
        apps_text.configure(state="disabled")
        apps_text.pack(fill=tk.X, pady=(4, 10))

        ttk.Label(frame, text="Ошибка / детали", style="SectionTitle.TLabel").pack(anchor=tk.W)
        err_text = StyleManager.text_widget(frame, height=6, wrap=tk.WORD)
        err_text.insert("1.0", row_data.get("error", "") + "\n\n" + row_data.get("details", ""))
        err_text.configure(state="disabled")
        err_text.pack(fill=tk.BOTH, expand=True, pady=(4, 10))

        btn_frame = ttk.Frame(frame, style="Root.TFrame")
        btn_frame.pack(fill=tk.X)

        def copy_all():
            self.clipboard_clear()
            self.clipboard_append(
                f"Профиль: {row_data.get('profile')}\n"
                f"Статус: {row_data.get('status')}\n"
                f"Проверено: {row_data.get('checked_at')}\n"
                f"Приложения: {row_data.get('apps')}\n"
                f"Ошибка: {row_data.get('error')}\n"
                f"Детали: {row_data.get('details')}"
            )
            ToastNotification.show(win, "Скопировано", kind="success")

        ttk.Button(btn_frame, text="Копировать всё", style="Secondary.TButton", command=copy_all).pack(side=tk.LEFT)
        if row_data.get("url"):
            ttk.Button(btn_frame, text="Открыть ссылку", style="Secondary.TButton", command=lambda: open_external_url(row_data["url"])).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(btn_frame, text="Закрыть", style="Primary.TButton", command=win.destroy).pack(side=tk.RIGHT)

    def _setup_text_actions(self) -> None:
        pass

    def _read_clipboard(self, widget: tk.Misc | None = None) -> str:
        owners: list[tk.Misc] = []
        if widget is not None:
            owners.append(widget.winfo_toplevel())
        owners.append(self)
        for owner in owners:
            try:
                owner.update_idletasks()
                value = owner.clipboard_get()
            except tk.TclError:
                continue
            if value:
                return value

        if sys.platform == "win32":
            return self._read_clipboard_win32()
        return ""

    @staticmethod
    def _read_clipboard_win32() -> str:
        try:
            import ctypes

            CF_UNICODETEXT = 13
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            if not user32.OpenClipboard(None):
                return ""
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                kernel32.GlobalLock.restype = ctypes.c_void_p
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        except OSError:
            return ""

    def _bind_clipboard_entry(self, entry: tk.Entry | ttk.Entry, *, readonly: bool = False) -> None:
        def paste(_event: tk.Event | None = None) -> str:
            if readonly:
                return "break"
            text = self._read_clipboard(entry)
            if not text:
                return "break"
            try:
                if entry.selection_present():
                    entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
            except tk.TclError:
                pass
            entry.insert(tk.INSERT, text)
            return "break"

        def copy(_event: tk.Event | None = None) -> str:
            try:
                if entry.selection_present():
                    self.clipboard_clear()
                    self.clipboard_append(entry.selection_get())
            except tk.TclError:
                pass
            return "break"

        def cut(_event: tk.Event | None = None) -> str:
            if readonly:
                return "break"
            copy()
            try:
                if entry.selection_present():
                    entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
            except tk.TclError:
                pass
            return "break"

        def select_all(_event: tk.Event | None = None) -> str:
            entry.select_range(0, tk.END)
            entry.icursor(tk.END)
            return "break"

        def handle_control(event: tk.Event) -> str | None:
            keycode = event.keycode
            if keycode == 86 and not readonly:
                return paste(event)
            if keycode == 65:
                return select_all(event)
            if keycode == 67:
                return copy(event)
            if keycode == 88 and not readonly:
                return cut(event)
            keysym = event.keysym.lower()
            if keysym == "v" and not readonly:
                return paste(event)
            if keysym == "a":
                return select_all(event)
            if keysym == "c":
                return copy(event)
            if keysym == "x" and not readonly:
                return cut(event)
            return None

        entry.bind("<Control-v>", paste)
        entry.bind("<Control-V>", paste)
        entry.bind("<Control-Insert>", paste)
        entry.bind("<Shift-Insert>", paste)
        entry.bind("<Control-c>", copy)
        entry.bind("<Control-C>", copy)
        entry.bind("<Control-x>", cut)
        entry.bind("<Control-X>", cut)
        entry.bind("<Control-a>", select_all)
        entry.bind("<Control-A>", select_all)
        entry.bind("<Control-KeyPress>", handle_control)

        menu = tk.Menu(entry, tearoff=False)
        if not readonly:
            menu.add_command(label="Вырезать", command=lambda: cut())
            menu.add_command(label="Копировать", command=lambda: copy())
            menu.add_command(label="Вставить", command=lambda: paste())
            menu.add_separator()
        else:
            menu.add_command(label="Копировать", command=lambda: copy())
            menu.add_separator()
        menu.add_command(label="Выделить все", command=lambda: select_all())

        def show_menu(event: tk.Event) -> str:
            entry.focus_set()
            menu.tk_popup(event.x_root, event.y_root)
            return "break"

        entry.bind("<Button-3>", show_menu)

    def _bind_clipboard_text(self, text_widget: tk.Text, *, readonly: bool = False) -> None:
        def paste(_event: tk.Event | None = None) -> str:
            if readonly:
                return "break"
            text = self._read_clipboard(text_widget)
            if not text:
                return "break"
            try:
                text_widget.delete(tk.SEL_FIRST, tk.SEL_LAST)
            except tk.TclError:
                pass
            text_widget.insert(tk.INSERT, text)
            return "break"

        def copy(_event: tk.Event | None = None) -> str:
            try:
                text_widget.event_generate("<<Copy>>")
            except tk.TclError:
                pass
            return "break"

        def cut(_event: tk.Event | None = None) -> str:
            if readonly:
                return "break"
            try:
                text_widget.event_generate("<<Cut>>")
            except tk.TclError:
                pass
            return "break"

        def select_all(_event: tk.Event | None = None) -> str:
            text_widget.tag_add(tk.SEL, "1.0", tk.END)
            text_widget.mark_set(tk.INSERT, "1.0")
            text_widget.see(tk.INSERT)
            return "break"

        def handle_control(event: tk.Event) -> str | None:
            keycode = event.keycode
            if keycode == 86 and not readonly:
                return paste(event)
            if keycode == 65:
                return select_all(event)
            if keycode == 67:
                return copy(event)
            if keycode == 88 and not readonly:
                return cut(event)
            keysym = event.keysym.lower()
            if keysym == "v" and not readonly:
                return paste(event)
            if keysym == "a":
                return select_all(event)
            if keysym == "c":
                return copy(event)
            if keysym == "x" and not readonly:
                return cut(event)
            return None

        text_widget.bind("<Control-v>", paste)
        text_widget.bind("<Control-V>", paste)
        text_widget.bind("<Control-Insert>", paste)
        text_widget.bind("<Shift-Insert>", paste)
        text_widget.bind("<Control-c>", copy)
        text_widget.bind("<Control-C>", copy)
        text_widget.bind("<Control-x>", cut)
        text_widget.bind("<Control-X>", cut)
        text_widget.bind("<Control-a>", select_all)
        text_widget.bind("<Control-A>", select_all)
        text_widget.bind("<Control-KeyPress>", handle_control)

        menu = tk.Menu(text_widget, tearoff=False)
        if not readonly:
            menu.add_command(label="Вырезать", command=lambda: cut())
            menu.add_command(label="Копировать", command=lambda: copy())
            menu.add_command(label="Вставить", command=lambda: paste())
            menu.add_separator()
        else:
            menu.add_command(label="Копировать", command=lambda: copy())
            menu.add_separator()
        menu.add_command(label="Выделить все", command=lambda: select_all())

        def show_menu(event: tk.Event) -> str:
            text_widget.focus_set()
            menu.tk_popup(event.x_root, event.y_root)
            return "break"

        text_widget.bind("<Button-3>", show_menu)

    def set_busy(self, busy: bool, text: str) -> None:
        self._is_busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for button_name in (
            "load_button",
            "statistics_button",
            "manual_load_button",
            "import_button",
            "check_button",
            "open_octo_button",
            "automation_button",
            "export_button",
            "clear_button",
        ):
            button = getattr(self, button_name, None)
            if button is not None:
                button.configure(state=state)
        self.status_label.configure(text=text)

    def start_load(self) -> None:
        if self._is_busy:
            return

        self.set_busy(True, "Вхожу в CRM и загружаю консоли...")
        self.console_panel.set_data([])
        self.result_panel.set_data([])
        self._targets = []

        threading.Thread(target=self._load_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def start_load_statistics(self) -> None:
        if self._is_busy:
            return
        self.set_busy(True, "Загружаю статистику из CRM...")
        threading.Thread(target=self._statistics_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def _statistics_worker(self) -> None:
        try:
            dataset = load_upload_statistics_from_site()
            self._queue.put(("statistics_done", dataset))
        except Exception as error:
            self._queue.put(("error", str(error)))

    def open_manual_load_dialog(self) -> None:
        if self._is_busy:
            return

        dialog = tk.Toplevel(self)
        dialog.title("Ручная загрузка консолей")
        dialog.geometry("820x640")
        dialog.minsize(720, 560)
        dialog.resizable(True, True)
        dialog.configure(bg=StyleManager.BG_ROOT)
        dialog.transient(self)
        dialog.grab_set()

        card = tk.Frame(dialog, bg=StyleManager.BG_CARD, highlightthickness=1, highlightbackground=StyleManager.BORDER)
        card.pack(fill=tk.BOTH, expand=True, padx=16, pady=16)

        frame = ttk.Frame(card, style="Card.TFrame", padding=16)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(
            frame,
            text="Ручная загрузка консолей",
            style="CardTitle.TLabel",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Label(
            frame,
            text="Добавьте одну консоль или вставьте список строк. Форматы: UUID, профиль + UUID, ссылка + профиль + UUID.",
            style="CardMuted.TLabel",
            wraplength=700,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))

        quick_uuid = tk.StringVar()
        quick_profile = tk.StringVar()
        quick_url = tk.StringVar()

        def make_entry(row: int, label: str, variable: tk.StringVar) -> tk.Entry:
            ttk.Label(frame, text=label, style="CardStat.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            entry = StyleManager.entry_widget(frame, textvariable=variable)
            entry.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
            self._bind_clipboard_entry(entry)
            return entry

        uuid_entry = make_entry(2, "Octo UUID", quick_uuid)
        make_entry(3, "Профиль (необязательно)", quick_profile)
        make_entry(4, "Ссылка Play Console (необязательно)", quick_url)

        ttk.Label(frame, text="Список строк", style="Stat.TLabel").grid(row=5, column=0, sticky="nw", pady=(12, 4))
        text_box = StyleManager.text_widget(frame, height=14, wrap=tk.NONE, font=("Consolas", 10))
        text_box.grid(row=5, column=1, sticky="nsew", padx=(8, 0), pady=(12, 4))
        self._bind_clipboard_text(text_box)

        preview_label = tk.Label(
            frame,
            text="Разбор: 0 строк · 0 валидных · 0 ошибок",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_SMALL,
            anchor="w",
            justify=tk.LEFT,
        )
        preview_label.grid(row=6, column=1, sticky="w", padx=(8, 0))
        errors_box = StyleManager.text_widget(frame, height=4, wrap=tk.WORD, font=("Consolas", 9))
        errors_box.configure(state=tk.DISABLED, fg=StyleManager.STATUS_ERR)
        errors_box.grid(row=7, column=1, sticky="ew", padx=(8, 0), pady=(4, 0))
        preview_job: list[str | None] = [None]

        def update_manual_preview(*_args) -> None:
            if preview_job[0] is not None:
                dialog.after_cancel(preview_job[0])

            def run_preview() -> None:
                preview_job[0] = None
                raw_text = text_box.get("1.0", tk.END)
                lines = [line.strip() for line in raw_text.splitlines() if line.strip() and not line.strip().startswith("#")]
                valid = 0
                errors: list[str] = []
                for line_number, line in enumerate(lines, start=1):
                    try:
                        parse_manual_targets(line + "\n")
                        valid += 1
                    except ValueError as error:
                        errors.append(f"Строка {line_number}: {error}")
                preview_label.configure(
                    text=f"Разбор: {len(lines)} строк · {valid} валидных · {len(errors)} с ошибками",
                    fg=StyleManager.STATUS_ERR if errors else StyleManager.STATUS_OK,
                )
                errors_box.configure(state=tk.NORMAL)
                errors_box.delete("1.0", tk.END)
                if errors:
                    errors_box.insert("1.0", "\n".join(errors[:8]))
                    if len(errors) > 8:
                        errors_box.insert(tk.END, f"\n... и ещё {len(errors) - 8}")
                errors_box.configure(state=tk.DISABLED)

            preview_job[0] = dialog.after(350, run_preview)

        text_box.bind("<KeyRelease>", update_manual_preview)

        existing = self.input_text.get("1.0", tk.END).strip()
        if existing:
            text_box.insert("1.0", existing + "\n")
        else:
            text_box.insert(
                "1.0",
                "# Примеры:\n"
                "# только UUID\n"
                "7e62a7a98c154b57ae170485ef46056e\n\n"
                "# UUID + профиль\n"
                "# 7e62a7a98c154b57ae170485ef46056e UK_01.01.2026.01\n\n"
                "# ссылка + UUID\n"
                "# https://play.google.com/console/u/0/developers/123/app/456 7e62a7a98c154b57ae170485ef46056e\n",
            )

        help_text = (
            "Форматы:\n"
            "• UUID\n"
            "• UUID профиль\n"
            "• ссылка UUID\n"
            "• ссылка профиль UUID"
        )
        ttk.Label(frame, text=help_text, style="CardMuted.TLabel", justify=tk.LEFT).grid(row=8, column=1, sticky="w", padx=(8, 0))

        def append_quick_entry() -> None:
            uuid = normalize_uuid(quick_uuid.get())
            if not uuid:
                messagebox.showerror("UUID", "Введите корректный Octo UUID (32 hex-символа)", parent=dialog)
                return
            profile = quick_profile.get().strip()
            url = quick_url.get().strip()
            parts = [uuid]
            if profile:
                parts.append(profile)
            if url:
                parts.insert(0, url)
            text_box.insert(tk.END, "\t".join(parts) + "\n")
            quick_uuid.set("")
            quick_profile.set("")
            quick_url.set("")

        def apply_manual_load() -> None:
            raw_text = text_box.get("1.0", tk.END)
            try:
                targets = load_manual_targets(raw_text, load_config())
            except (ValueError, RuntimeError) as error:
                messagebox.showerror("Ручная загрузка", str(error), parent=dialog)
                return

            self._targets = targets
            self._fill_consoles(targets)
            self.result_panel.set_data([])
            self.status_label.configure(text="Готово")
            self.quick_stat_label.configure(text=f"Загружено вручную: {len(targets)}")
            dialog.destroy()

        buttons = ttk.Frame(frame, style="Card.TFrame")
        buttons.grid(row=9, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="Добавить одну консоль", style="Secondary.TButton", command=append_quick_entry).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Отмена", style="Secondary.TButton", command=dialog.destroy).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Загрузить список", style="Primary.TButton", command=apply_manual_load).pack(side=tk.LEFT, padx=(8, 0))
        uuid_entry.focus_set()
        update_manual_preview()

    def _load_worker(self) -> None:
        try:
            targets = load_consoles_from_site()
            self._queue.put(("load_done", targets))
        except Exception as error:
            self._queue.put(("error", str(error)))

    def start_check(self) -> None:
        if self._is_busy:
            return

        try:
            targets = self._selected_or_loaded_targets()
        except ValueError as error:
            messagebox.showerror("Ошибка ввода", str(error))
            return

        self.result_panel.set_data([])
        self._last_results = []
        self._summary_total = len(targets)
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._update_summary_label()
        self.progress_var.set(0)
        self.progress_bar.configure(maximum=len(targets))
        self.set_busy(True, f"Проверка: 0/{len(targets)}")
        threading.Thread(target=self._check_worker, args=(targets,), daemon=True).start()
        self.after(100, lambda: self._poll_queue(total=len(targets), done=0))

    def start_open_octo(self) -> None:
        if self._is_busy:
            return

        if not self._targets:
            text = self.input_text.get("1.0", tk.END).strip()
            if not text:
                messagebox.showerror(
                    "Ошибка",
                    "Сначала загрузите консоли кнопкой «Загрузить с сайта» или «Загрузить вручную»",
                )
                return

        selected = self._selected_or_loaded_targets()
        config = load_config()
        self.set_busy(True, f"Открываю в Octo: 0/{len(selected)}")
        threading.Thread(
            target=self._open_octo_worker,
            args=(selected, config),
            daemon=True,
        ).start()
        self.after(100, lambda: self._poll_queue(total=len(selected), done=0))

    def start_check_octo_api(self) -> None:
        if self._is_busy:
            return

        self.set_busy(True, "Проверяю Octo API...")
        threading.Thread(target=self._check_octo_api_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def _selected_or_loaded_targets(self) -> list[CheckTarget]:
        checked = self.console_panel.get_checked_items()
        if checked:
            selected_console_ids = {str(item["id"]) for item in checked}
            return [t for t in self._targets if t.console_id in selected_console_ids]

        selected = self.console_panel.get_selected_items()
        if selected:
            selected_console_ids = {str(item["id"]) for item in selected}
            return [target for target in self._targets if target.console_id in selected_console_ids]

        if self._targets:
            return self._targets

        return load_manual_targets(self.input_text.get("1.0", tk.END), load_config())

    def _check_worker(self, targets: list[CheckTarget]) -> None:
        try:
            configured_workers = int(os.getenv("GPLAY_CHECK_WORKERS", "8"))
        except ValueError:
            configured_workers = 8
        workers = min(max(1, configured_workers), max(1, len(targets)), 12)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {pool.submit(check_target, target): target for target in targets}
            for future in as_completed(future_map):
                target = future_map[future]
                try:
                    self._queue.put(("check_result", future.result()))
                except Exception as error:
                    self._queue.put((
                        "check_result",
                        CheckResult(target, "Ошибка", [], "Сбой проверки", str(error), checked_at=now_timestamp()),
                    ))
        self._queue.put(("check_done", None))

    def _open_octo_worker(self, targets: list[CheckTarget], config: Config) -> None:
        uuid_cache: dict[str, str] = {}
        for target in targets:
            self._queue.put(("octo_start", (target.console_id, "Запуск", "Отправка запроса в Octo...")))
            target.uuid = resolve_target_uuid(target, config)
            if target.uuid == "—":
                target.uuid = fetch_octo_uuid_by_profile(target.profile, config, uuid_cache)
            ok, message = open_console_in_octo(target, config.octo_command_template, config.octo_local_api)
            target.octo_status = message
            self._queue.put(("octo_result", (target.console_id, "Открыто" if ok else "Ошибка", message)))
        self._queue.put(("octo_done", None))

    def _check_octo_api_worker(self) -> None:
        config = load_config()
        ok, message = check_octo_api_health(config)
        self._queue.put(("octo_api_done", (ok, message)))

    def _poll_queue(self, total: int = 0, done: int = 0) -> None:
        pending = self._queue.qsize()
        max_events = min(12, max(2, pending // 3 + 1))
        processed = 0

        while processed < max_events:
            try:
                event, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            processed += 1

            if event == "load_done":
                targets = payload
                self._targets = targets
                self._fill_consoles(targets)
                self.set_busy(False, "Готово")
                self.quick_stat_label.configure(text=f"Загружено консолей: {len(targets)}")
                self._update_stat_cards()
                return

            if event == "statistics_done":
                dataset = payload
                self.set_busy(False, "Готово")
                source_text = (
                    f"CRM синхронизирована: {dataset.synced_at}"
                    if dataset.source == "live"
                    else f"CRM недоступна — показан локальный снимок от {dataset.synced_at}"
                )
                self.quick_stat_label.configure(text=f"Статистика: {len(dataset.records)} записей · {source_text}")
                UploadStatisticsWindow(self, dataset.records, source_text=source_text)
                return

            if event == "check_result":
                done += 1
                self._add_result(payload)
                if done == total or done % 2 == 0:
                    self.status_label.configure(text=f"Проверка: {done}/{total}")
                    self.quick_stat_label.configure(text=f"Прогресс: {done}/{total}")

            elif event == "check_done":
                self.set_busy(False, f"Готово: {done}/{total}")
                self._update_stat_cards()
                return

            elif event == "octo_result":
                done += 1
                console_id, status, details = payload
                self._update_octo_status(console_id, status, details)
                self.status_label.configure(text=f"Открываю в Octo: {done}/{total}")
                self.quick_stat_label.configure(text=f"Открыто: {done}/{total}")

            elif event == "octo_start":
                console_id, status, details = payload
                for target in self._targets:
                    if target.console_id == console_id:
                        target.octo_status = f"{status}: {details}"
                        break

            elif event == "octo_done":
                self.set_busy(False, f"Octo: готово {done}/{total}")
                return

            elif event == "octo_api_done":
                ok, message = payload
                self.set_busy(False, "Готово")
                if ok:
                    self.quick_stat_label.configure(text=message)
                    messagebox.showinfo("Octo API", message, parent=self._dialog_parent())
                else:
                    self.quick_stat_label.configure(text=message)
                    messagebox.showerror("Octo API", message, parent=self._dialog_parent())
                return

            elif event == "automation_log":
                self._append_automation_log(str(payload))

            elif event == "automation_done":
                ok, message, *rest = payload
                stopped = rest[0] == "stopped" if rest else False
                self._automation_running = False
                self._automation_stop_requested = False
                self._automation_process = None
                self._automation_update_run_buttons()
                if stopped:
                    self.set_busy(False, "Автоматизация остановлена")
                else:
                    self.set_busy(False, "Автоматизация завершена" if ok else "Автоматизация завершилась с ошибкой")
                self._append_automation_log("\n" + message + "\n")
                if stopped:
                    continue
                if ok:
                    self._automation_show_message("Автоматизация", message, kind="info")
                else:
                    self._automation_show_message("Автоматизация", message, kind="error")
                continue

            elif event == "error":
                self.set_busy(False, "Ошибка")
                messagebox.showerror("Ошибка", str(payload), parent=self._dialog_parent())
                return

        self.after(50, lambda: self._poll_queue(total=total, done=done))

    def _fill_consoles(self, targets: list[CheckTarget]) -> None:
        for target in targets:
            if not target.uploaded_at:
                if target.upload_status == "Ручной ввод" or str(target.console_id).startswith("manual-"):
                    target.uploaded_at = now_timestamp()
        self.console_panel.set_data([
            {
                "id": t.console_id,
                "profile": t.profile,
                "uuid": t.uuid,
                "upload_status": t.upload_status,
                "octo": t.octo_status,
                "uploaded_at": t.uploaded_at or "—",
                "last_checked_at": t.last_checked_at or "—",
                "url": t.url,
            }
            for t in targets
        ])
        self.input_text.delete("1.0", tk.END)
        self._console_item_by_id.clear()

        for target in targets:
            parts = [part for part in (target.url, target.profile, target.uuid if target.uuid != "—" else "") if part]
            self.input_text.insert(tk.END, "\t".join(parts) + "\n")

        self.console_count_label.configure(text=f"Консолей в списке: {len(targets)}")
        self._update_stat_cards()

    def _update_octo_status(self, console_id: str, status: str, details: str) -> None:
        if not hasattr(self.console_panel, "_all_items"):
            return

        octo_text = f"{status}: {details}"
        for target in self._targets:
            if target.console_id == console_id:
                target.octo_status = octo_text
                break

        patch: dict[str, str] = {"octo": octo_text}
        for row in self.console_panel._all_items:
            if row.get("id") == console_id:
                target = next((t for t in self._targets if t.console_id == console_id), None)
                if target:
                    row["uuid"] = target.uuid
                    patch["uuid"] = target.uuid
                break

        self.console_panel.patch_row(console_id, **patch)

    def _add_result(self, result: CheckResult) -> None:
        if not hasattr(self, "_last_results"):
            self._last_results = []
        self._last_results.append(result)

        tag = "ok" if result.status == "Есть" else "missing" if result.status == "Нет" else "error"
        if tag == "ok":
            self._summary_with_apps += 1
        elif tag == "missing":
            self._summary_without_apps += 1
        else:
            self._summary_errors += 1
        self._update_summary_label()
        
        total = self._summary_total
        done = self._summary_errors + self._summary_with_apps + self._summary_without_apps
        if total > 0:
            self.progress_var.set(done)

        app_text = "; ".join(f"{app.name} ({app.package_id})" for app in result.apps) or "—"

        self.result_panel.append_item({
            "profile": result.target.profile,
            "status": result.status,
            "apps": app_text,
            "error": result.error or "—",
            "details": result.details,
            "checked_at": result.checked_at or result.target.last_checked_at or "—",
            "url": result.target.url,
        })
        self.result_count_label.configure(text=f"Проверено: {len(self._last_results)} из {self._summary_total}")
        self._schedule_stat_cards_update()
        self.console_panel.patch_row(
            result.target.console_id,
            last_checked_at=result.target.last_checked_at or result.checked_at or "—",
        )

    def _update_summary_label(self) -> None:
        if self._summary_total == 0:
            self.status_label.configure(text="Итоги: еще нет проверок")
            return

        self.status_label.configure(
            text=(
                f"Итоги: всего {self._summary_total} | "
                f"с приложением {self._summary_with_apps} | "
                f"без приложений {self._summary_without_apps} | "
                f"ошибки {self._summary_errors}"
            )
        )


    def open_automation_window(self) -> None:
        if self._automation_window is not None and self._automation_window.winfo_exists():
            self._automation_window.lift()
            self._automation_window.focus_force()
            return

        from ui.automation_builder import build_automation_ui

        selected = self._selected_target_for_automation()
        win = tk.Toplevel(self)
        win.title("Google Play — Автоматизация")
        win.configure(bg=StyleManager.BG_ROOT)
        win.minsize(1200, 800)
        win.resizable(True, True)
        self._automation_window = win
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_automation_window())

        maximize_toplevel(win)

        console_url_value = selected.url if selected and selected.url else ""
        parsed_ids = parse_play_console_url(console_url_value)

        build_automation_ui(self, win, selected, parsed_ids)

        default_template = Path("automation_config.json")
        if default_template.exists():
            try:
                self._automation_apply_config(json.loads(default_template.read_text(encoding="utf-8")), preserve_console=True)
                self._automation_set_bool("dryRun", True)
            except Exception:
                pass

    def _close_automation_window(self) -> None:
        if self._automation_window is not None and self._automation_window.winfo_exists():
            self._automation_window.destroy()
        self._automation_window = None
        self._automation_tabs = None
        self._automation_log_console = None
        self._automation_log_text = None
        self._automation_login_instructions = None
        self._automation_vars = {}
        self._automation_full_description = None
        self._automation_release_notes = None
        self._automation_start_button = None
        self._automation_stop_buttons = []

    def _automation_update_run_buttons(self) -> None:
        running = self._automation_running
        if self._automation_start_button is not None and self._automation_start_button.winfo_exists():
            self._automation_start_button.configure(state="disabled" if running else "normal")
        for button in self._automation_stop_buttons:
            if button.winfo_exists():
                button.configure(state="normal" if running else "disabled")

    def _automation_stop_from_ui(self) -> None:
        if not self._automation_running:
            return
        self._automation_stop_requested = True
        self._append_automation_log("\n=== STOP ===\nОстановка автоматизации...\n")
        process = self._automation_process
        if process is not None and process.poll() is None:
            self._automation_terminate_process(process)

    @staticmethod
    def _automation_terminate_process(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    capture_output=True,
                    check=False,
                )
            else:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
        except Exception:
            pass

    def _selected_target_for_automation(self) -> CheckTarget | None:
        checked = self.console_panel.get_checked_items()
        if checked:
            console_id = str(checked[0]["id"])
            return next((target for target in self._targets if target.console_id == console_id), None)

        selected = self.console_panel.get_selected_items()
        if len(selected) == 1:
            console_id = str(selected[0]["id"])
            return next((target for target in self._targets if target.console_id == console_id), None)
        return None

    def _automation_open_console_url(self) -> None:
        value = self._automation_vars.get("consoleUrl").get().strip()
        if not value:
            messagebox.showwarning("URL", "Сначала вставь или выбери ссылку.", parent=self._dialog_parent())
            return
        if not open_external_url(value):
            messagebox.showerror("URL", "Не удалось открыть ссылку в браузере.", parent=self._dialog_parent())

    def _automation_parse_console_url(self) -> None:
        value = self._automation_vars.get("consoleUrl").get().strip()
        if not value:
            messagebox.showwarning("URL", "Сначала вставь ссылку Play Console.", parent=self._dialog_parent())
            return

        parsed = parse_play_console_url(value)
        if parsed:
            self._automation_vars["developerId"].set(parsed[0])
            self._automation_vars["appId"].set(parsed[1])
            ToastNotification.show(self._automation_window or self, "ID извлечены из ссылки Play Console", kind="success")
            return

        if is_play_store_dev_url(value):
            open_external_url(value)
            messagebox.showinfo(
                "URL",
                "Это ссылка на Play Store (страница разработчика), а не Play Console.\n\n"
                "Ссылка открыта в браузере. Для автоматизации нужен URL из Play Console вида:\n"
                "https://play.google.com/console/.../developers/<developerId>/app/<appId>/...",
                parent=self._dialog_parent(),
            )
            return

        messagebox.showerror(
            "URL",
            "Не удалось извлечь developerId/appId.\n\n"
            "Нужна ссылка Play Console вида:\n"
            "https://play.google.com/console/.../developers/<developerId>/app/<appId>/...\n\n"
            "Чтобы просто открыть ссылку, нажми «Открыть».",
            parent=self._dialog_parent(),
        )

    def _split_paths(self, value: str) -> list[str]:
        return [part.strip() for part in re.split(r"[;\n]+", value or "") if part.strip()]

    def _automation_config_from_ui(self, dry_run: bool | None = None) -> dict:
        v = self._automation_vars
        if dry_run is None:
            dry_run = bool(v["dryRun"].get())
        full_description = self._automation_full_description.get("1.0", tk.END).strip() if self._automation_full_description else ""
        release_notes = self._automation_release_notes.get("1.0", tk.END).strip() if self._automation_release_notes else ""
        login_instructions = (
            self._automation_login_instructions.get("1.0", tk.END).strip()
            if self._automation_login_instructions
            else ""
        )

        age_groups = []
        if v["age_13_15"].get():
            age_groups.append("13-15")
        if v["age_16_17"].get():
            age_groups.append("16-17")
        if v["age_18"].get():
            age_groups.append("18 and over")
        if not age_groups:
            age_groups = ["18 and over"]
        phone_screenshots = self._split_paths(v["phoneScreenshots"].get())
        seven_inch_screenshots = self._split_paths(v["sevenInchScreenshots"].get())
        ten_inch_screenshots = self._split_paths(v["tenInchScreenshots"].get())

        return {
            "uuid": v["uuid"].get().strip(),
            "profile": v["profile"].get().strip(),
            "developerId": v["developerId"].get().strip(),
            "appId": v["appId"].get().strip(),
            "dryRun": dry_run,
            "screenshots": bool(v["screenshots"].get()),
            "stopOnError": True,
            "sectionRetries": 3,
            "sectionRetryDelayMs": 5000,
            "confirmBeforeLegalSubmit": True,
            "sections": {
                "privacyPolicy": bool(v["sectionPrivacy"].get()),
                "appAccess": bool(v["sectionAppAccess"].get()),
                "ads": bool(v["sectionAds"].get()),
                "contentRating": bool(v["sectionContentRating"].get()),
                "targetAudience": bool(v["sectionTargetAudience"].get()),
                "dataSafety": bool(v["sectionDataSafety"].get()),
                "governmentApps": bool(v["sectionGovernment"].get()),
                "financialFeatures": bool(v["sectionFinance"].get()),
                "advertisingId": bool(v["sectionAdId"].get()),
                "health": bool(v["sectionHealth"].get()),
                "storeSettings": bool(v["sectionStoreSettings"].get()),
                "storeListing": bool(v["sectionStoreListing"].get()),
                "releaseUpload": bool(v["sectionReleaseUpload"].get()),
                "submitForReview": False,
            },
            "privacyPolicy": {
                "url": v["privacyPolicyUrl"].get().strip(),
            },
            "ads": {"containsAds": bool(v["containsAds"].get())},
            "appAccess": {
                "requiresLogin": bool(v["requiresLogin"].get()),
                "username": v["loginUsername"].get().strip(),
                "password": v["loginPassword"].get().strip(),
                "instructions": login_instructions,
            },
            "contentRating": {
                "category": v["contentRatingCategory"].get().strip() or "All Other App Types",
                "email": v["contentRatingEmail"].get().strip() or v["contactEmail"].get().strip(),
                "allAnswersNo": bool(v["contentRatingAllNo"].get()),
                "answers": {},
            },
            "targetAudience": {
                "ageGroups": age_groups,
                "appealsToChildren": bool(v["appealsToChildren"].get()),
                "restrictMinors": bool(v["restrictMinors"].get()),
            },
            "dataSafety": {
                "skip": bool(v["dataSafetySkip"].get()),
                "collectsOrSharesData": bool(v["collectsData"].get()),
            },
            "governmentApps": {"isGovernmentApp": bool(v["governmentApp"].get())},
            "financialFeatures": {
                "hasFinancialFeatures": bool(v["financialFeatures"].get()),
                "selectedFeatures": self._split_paths(v["financialSelectedFeatures"].get()),
            },
            "advertisingId": {"usesAdvertisingId": bool(v["usesAdId"].get())},
            "health": {
                "hasHealthFeatures": bool(v["healthFeatures"].get()),
                "selectedFeatures": self._split_paths(v["healthSelectedFeatures"].get()),
            },
            "storeSettings": {
                "category": v["storeCategory"].get().strip() or "Tools",
                "contactEmail": v["contactEmail"].get().strip(),
                "website": v["storeWebsite"].get().strip(),
                "phone": v["storePhone"].get().strip(),
            },
            "storeListing": {
                "appName": v["appName"].get().strip(),
                "shortDescription": v["shortDescription"].get().strip(),
                "fullDescription": full_description,
                "iconPath": v["iconPath"].get().strip(),
                "featureGraphicPath": v["featureGraphicPath"].get().strip(),
                "screenshots": phone_screenshots,
                "phoneScreenshots": phone_screenshots,
                "sevenInchScreenshots": seven_inch_screenshots,
                "tenInchScreenshots": ten_inch_screenshots,
            },
            "release": {
                "track": v["track"].get().strip() or "internal-testing",
                "aabPath": v["aabPath"].get().strip(),
                "releaseName": v["releaseName"].get().strip(),
                "releaseNotes": release_notes,
                "submit": bool(v["releaseSubmit"].get()),
                "saveRelease": bool(v["saveRelease"].get()),
            },
        }

    def _automation_write_config(self) -> Path:
        config = self._automation_config_from_ui()
        path = Path("automation_config.json")
        path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _automation_save_template(self) -> None:
        Path("templates").mkdir(exist_ok=True)
        file = filedialog.asksaveasfilename(
            title="Сохранить шаблон",
            initialdir="templates",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            parent=self._dialog_parent(),
        )
        if not file:
            return
        Path(file).write_text(json.dumps(self._automation_config_from_ui(), ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("Шаблон", "Шаблон сохранён", parent=self._dialog_parent())

    def _automation_set_str(self, name: str, value: object) -> None:
        var = self._automation_vars.get(name)
        if isinstance(var, tk.StringVar):
            var.set(str(value or ""))

    def _automation_set_bool(self, name: str, value: object) -> None:
        var = self._automation_vars.get(name)
        if isinstance(var, tk.BooleanVar):
            var.set(bool(value))

    def _automation_set_text(self, widget: tk.Text | None, value: object) -> None:
        if widget is not None and widget.winfo_exists():
            widget.delete("1.0", tk.END)
            widget.insert("1.0", str(value or ""))

    def _automation_apply_config(self, data: dict, *, preserve_console: bool = True) -> None:
        v = self._automation_vars

        for key in ["developerId", "appId"]:
            if key in data:
                self._automation_set_str(key, data.get(key))
        self._automation_set_str("privacyPolicyUrl", data.get("privacyPolicy", {}).get("url", data.get("privacyPolicyUrl", "")))
        store_settings = data.get("storeSettings", {})
        self._automation_set_str("contactEmail", store_settings.get("contactEmail", data.get("contactEmail", "")))
        self._automation_set_str("storeCategory", store_settings.get("category", data.get("storeCategory", "Tools")))
        self._automation_set_str("storeWebsite", store_settings.get("website", ""))
        self._automation_set_str("storePhone", store_settings.get("phone", ""))

        if not preserve_console:
            for key in ["uuid", "profile"]:
                if key in data:
                    self._automation_set_str(key, data.get(key))

        if "dryRun" in data:
            self._automation_set_bool("dryRun", data.get("dryRun"))
        if "screenshots" in data:
            self._automation_set_bool("screenshots", data.get("screenshots"))

        sections = data.get("sections", {})
        section_map = {
            "sectionPrivacy": "privacyPolicy",
            "sectionAppAccess": "appAccess",
            "sectionAds": "ads",
            "sectionContentRating": "contentRating",
            "sectionTargetAudience": "targetAudience",
            "sectionDataSafety": "dataSafety",
            "sectionGovernment": "governmentApps",
            "sectionFinance": "financialFeatures",
            "sectionAdId": "advertisingId",
            "sectionHealth": "health",
            "sectionStoreSettings": "storeSettings",
            "sectionStoreListing": "storeListing",
            "sectionReleaseUpload": "releaseUpload",
        }
        for ui_key, config_key in section_map.items():
            if config_key in sections:
                self._automation_set_bool(ui_key, sections.get(config_key))

        self._automation_set_bool("containsAds", data.get("ads", {}).get("containsAds", False))
        self._automation_set_bool("requiresLogin", data.get("appAccess", {}).get("requiresLogin", False))

        app_access = data.get("appAccess", {})
        login = app_access.get("login", {})
        self._automation_set_str("loginUsername", app_access.get("username", login.get("username", "")))
        self._automation_set_str("loginPassword", app_access.get("password", login.get("password", "")))
        self._automation_set_text(self._automation_login_instructions, app_access.get("instructions", login.get("instructions", "")))

        content_rating = data.get("contentRating", {})
        self._automation_set_str("contentRatingEmail", content_rating.get("email", ""))
        self._automation_set_str("contentRatingCategory", content_rating.get("category", ""))
        self._automation_set_bool("contentRatingAllNo", content_rating.get("allAnswersNo", content_rating.get("genericAllNo", True)))

        age_groups = data.get("targetAudience", {}).get("ageGroups", [])
        if age_groups:
            self._automation_set_bool("age_13_15", "13-15" in age_groups)
            self._automation_set_bool("age_16_17", "16-17" in age_groups)
            self._automation_set_bool("age_18", "18 and over" in age_groups)

        self._automation_set_bool("appealsToChildren", data.get("targetAudience", {}).get("appealsToChildren", False))
        self._automation_set_bool("restrictMinors", data.get("targetAudience", {}).get("restrictMinors", False))
        self._automation_set_bool("dataSafetySkip", data.get("dataSafety", {}).get("skip", False))
        self._automation_set_bool("collectsData", data.get("dataSafety", {}).get("collectsOrSharesData", False))
        self._automation_set_bool("governmentApp", data.get("governmentApps", {}).get("isGovernmentApp", False))
        self._automation_set_bool("financialFeatures", data.get("financialFeatures", {}).get("hasFinancialFeatures", False))
        self._automation_set_str("financialSelectedFeatures", ";".join(data.get("financialFeatures", {}).get("selectedFeatures", []) or []))
        self._automation_set_bool("usesAdId", data.get("advertisingId", {}).get("usesAdvertisingId", False))
        self._automation_set_bool("healthFeatures", data.get("health", {}).get("hasHealthFeatures", False))
        self._automation_set_str("healthSelectedFeatures", ";".join(data.get("health", {}).get("selectedFeatures", []) or []))

        listing = data.get("storeListing", {})
        for key in ["appName", "shortDescription", "iconPath", "featureGraphicPath"]:
            self._automation_set_str(key, listing.get(key, ""))
        self._automation_set_str("phoneScreenshots", ";".join(listing.get("screenshots", listing.get("phoneScreenshots", [])) or []))
        self._automation_set_str("sevenInchScreenshots", ";".join(listing.get("sevenInchScreenshots", []) or []))
        self._automation_set_str("tenInchScreenshots", ";".join(listing.get("tenInchScreenshots", []) or []))
        self._automation_set_text(self._automation_full_description, listing.get("fullDescription", ""))

        release = data.get("release", {})
        for key in ["track", "aabPath", "releaseName"]:
            self._automation_set_str(key, release.get(key, ""))
        self._automation_set_bool("saveRelease", release.get("saveRelease", False))
        self._automation_set_bool("releaseSubmit", release.get("submit", False))
        self._automation_set_text(self._automation_release_notes, release.get("releaseNotes", ""))

    def _automation_load_template(self) -> None:
        Path("templates").mkdir(exist_ok=True)
        file = filedialog.askopenfilename(
            title="Загрузить шаблон",
            initialdir="templates",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            parent=self._dialog_parent(),
        )
        if not file:
            return
        try:
            data = json.loads(Path(file).read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            messagebox.showerror("Шаблон", f"Неверный JSON: {error}", parent=self._dialog_parent())
            return
        if not isinstance(data, dict):
            messagebox.showerror("Шаблон", "Файл шаблона должен содержать JSON-объект", parent=self._dialog_parent())
            return
        self._automation_apply_config(data, preserve_console=True)
        self._automation_set_bool("dryRun", True)
        messagebox.showinfo("Шаблон", f"Шаблон загружен:\n{Path(file).name}", parent=self._dialog_parent())

    def _automation_start_from_ui(self) -> None:
        try:
            if self._automation_running:
                self._automation_show_message(
                    "Автоматизация",
                    "Запуск уже выполняется. Дождитесь окончания или посмотрите вкладку «Логи».",
                    kind="warning",
                )
                return
            if not self._automation_vars:
                self._automation_show_message(
                    "Автоматизация",
                    "Окно автоматизации не готово. Закройте и откройте его заново из главного окна.",
                )
                return

            v = self._automation_vars
            developer_id = v["developerId"].get().strip()
            app_id = v["appId"].get().strip()
            if not developer_id or not app_id:
                self._automation_show_message(
                    "Автоматизация",
                    "Заполни developerId и appId.\n\n"
                    "Вставь ссылку Play Console на вкладке «Подключение» и нажми «Извлечь ID».",
                )
                return

            npm_executable = shutil.which("npm.cmd") or shutil.which("npm")
            if not npm_executable:
                candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "npm.cmd"
                if candidate.exists():
                    npm_executable = str(candidate)
            if not npm_executable:
                self._automation_show_message(
                    "Автоматизация",
                    "Node.js/npm не найден. Установите Node.js LTS и перезапустите программу.",
                )
                return

            missing_files: list[str] = []
            if bool(v["sectionStoreListing"].get()):
                for key in ("iconPath", "featureGraphicPath"):
                    value = v[key].get().strip()
                    if value and not Path(value).is_file():
                        missing_files.append(value)
                for key in ("phoneScreenshots", "sevenInchScreenshots", "tenInchScreenshots"):
                    missing_files.extend(path for path in self._split_paths(v[key].get()) if not Path(path).is_file())
            if bool(v["sectionReleaseUpload"].get()):
                aab_path = v["aabPath"].get().strip()
                if not aab_path or not Path(aab_path).is_file():
                    missing_files.append(aab_path or "AAB-файл не выбран")
            if missing_files:
                self._automation_show_message(
                    "Файлы не найдены",
                    "Исправьте пути перед запуском:\n\n" + "\n".join(missing_files[:12]),
                )
                return
            if bool(v["sectionDataSafety"].get()) and bool(v["collectsData"].get()) and not bool(v["dataSafetySkip"].get()):
                self._automation_show_message(
                    "Data Safety",
                    "Для приложения, которое собирает или передаёт данные, нужен точный список типов данных и целей. "
                    "Автоматическое угадывание отключено. Заполните этот раздел вручную или включите «Пропустить Data Safety».",
                )
                return

            config_path = self._automation_write_config()
            uuid = v["uuid"].get().strip()
            commands = []
            npm_command = f'"{npm_executable}"'
            if bool(v["startOcto"].get()):
                if not uuid:
                    self._automation_show_message("Автоматизация", "Нет Octo UUID для запуска профиля")
                    return
                commands.append(f'{npm_command} run octo-start -- --uuid={uuid}')
            if bool(v["dryRun"].get()):
                commands.append(f'{npm_command} run dry-run -- --config={config_path.name}')
            else:
                if not messagebox.askyesno(
                    "Реальный запуск",
                    "Dry-run выключен. Бот будет сохранять изменения в Google Play Console. Запустить?",
                    parent=self._dialog_parent(),
                ):
                    return
                confirm_submit = ""
                if bool(v["releaseSubmit"].get()):
                    if not messagebox.askyesno(
                        "Отправка на проверку",
                        "После заполнения бот попытается отправить изменения на проверку Google. Подтвердить этот отдельный шаг?",
                        parent=self._dialog_parent(),
                    ):
                        return
                    confirm_submit = " --confirm-submit=true"
                commands.append(f'{npm_command} run run -- --config={config_path.name}{confirm_submit}')
            if not commands:
                self._automation_show_message("Автоматизация", "Не удалось собрать команды запуска.")
                return

            if self._automation_tabs is not None and self._automation_tabs.notebook.winfo_exists():
                self._automation_tabs.select_by_index(4)
            self._append_automation_log("\n=== START ===\n")
            self._automation_running = True
            self._automation_stop_requested = False
            self._automation_update_run_buttons()
            self.set_busy(True, "Автоматизация выполняется...")
            threading.Thread(target=self._automation_worker, args=(commands,), daemon=True).start()
            self.after(100, self._poll_queue)
        except Exception as error:
            self._automation_running = False
            self._automation_stop_requested = False
            self._automation_update_run_buttons()
            self.set_busy(False, "Ошибка запуска автоматизации")
            self._automation_show_message("Автоматизация", f"Не удалось запустить:\n\n{error}")

    def _automation_worker(self, commands: list[str]) -> None:
        try:
            for command in commands:
                if self._automation_stop_requested:
                    break
                self._queue.put(("automation_log", f"\n> {command}\n"))
                process = subprocess.Popen(
                    command,
                    cwd=Path.cwd(),
                    shell=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                self._automation_process = process
                assert process.stdout is not None
                for line in process.stdout:
                    if self._automation_stop_requested:
                        self._automation_terminate_process(process)
                        break
                    self._queue.put(("automation_log", line))
                if self._automation_stop_requested:
                    self._automation_terminate_process(process)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                    break
                code = process.wait()
                self._automation_process = None
                if code != 0:
                    self._queue.put(("automation_done", (False, f"Команда завершилась с кодом {code}: {command}")))
                    return
            if self._automation_stop_requested:
                self._queue.put(("automation_done", (False, "Автоматизация остановлена пользователем.", "stopped")))
            else:
                self._queue.put(("automation_done", (True, "Готово. Проверь логи и скриншоты в папке logs.")))
        except Exception as error:
            if self._automation_stop_requested:
                self._queue.put(("automation_done", (False, "Автоматизация остановлена пользователем.", "stopped")))
            else:
                self._queue.put(("automation_done", (False, str(error))))
        finally:
            self._automation_process = None

    def _append_automation_log(self, text: str) -> None:
        if self._automation_log_console is not None and self._automation_log_console.winfo_exists():
            self._automation_log_console.append(text)
        elif self._automation_log_text is not None and self._automation_log_text.winfo_exists():
            self._automation_log_text.insert(tk.END, text)
            self._automation_log_text.see(tk.END)
        else:
            print(text, end="")

    def clear_all(self) -> None:
        if self._is_busy:
            return

        self._targets = []
        self._last_results = []
        self._console_item_by_id.clear()
        self.console_panel.set_data([])
        self.result_panel.set_data([])
        self.input_text.delete("1.0", tk.END)
        self._summary_total = 0
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._update_summary_label()
        self.progress_var.set(0)
        self.console_count_label.configure(text="Пока нет данных")
        self.result_count_label.configure(text="Здесь появятся итоги проверки приложений")
        self.status_label.configure(text="Готово")
        self.quick_stat_label.configure(text="Выберите консоли или проверьте все")
        self._update_stat_cards()


if __name__ == "__main__":
    AppChecker().mainloop()
