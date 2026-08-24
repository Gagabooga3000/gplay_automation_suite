import html
import json
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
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

from services.antidetect import (
    BROWSER_DOLPHIN,
    BROWSER_OCTO,
    APP_PASSWORDS_URL,
    QUICK_SITE_URLS,
    browser_label,
    check_dolphin_can_launch,
    check_octo_can_launch,
    clear_dolphin_cdp_env,
    detect_browser_type,
    dolphin_cdp_alive,
    ensure_dolphin_attach_ready,
    extract_browser_from_row,
    extract_dolphin_id_from_page,
    fetch_dolphin_id_by_profile,
    is_valid_profile_id,
    normalize_browser_type,
    normalize_profile_id,
    open_console_in_dolphin,
    open_quick_sites_in_running_profile,
    read_dolphin_cdp_env,
)
from services.console_list import sync_console_panels, targets_to_rows
from services.import_history import append_import_event, format_history_text
from services.parsers import (
    UUID_RE,
    classify_upload_outcome,
    count_uploads_in_window,
    extract_crm_account_credentials,
    is_blocked_status,
    normalize_status,
    normalize_timestamp,
    normalize_uuid,
    parse_crm_upload_date,
    parse_play_console_url,
    parse_play_developer_id,
)
from ui.theme import SoftButton, StyleManager, ToastNotification
from ui.dashboard import DashboardAnalytics, DashboardList, StatCardsBar
from ui.upload_statistics import UploadStatisticsPanel
from ui.icons import IconStore


CONFIG_PATH = Path("site_config.json")
LEGACY_CONFIG_PATH = Path("config.json")
STATS_CACHE_PATH = Path("data") / "statistics_cache.sqlite3"
APP_LINK_RE = re.compile(r"/store/apps/details\?id=([A-Za-z0-9._]+)")
PROFILE_RE = re.compile(r"\b[A-Z0-9][A-Z0-9_-]*_[A-Z]{2}_\d{2}\.\d{2}\.\d{4}\.\d{2}\b")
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
    dolphin_command_template: str = ""
    dolphin_local_api: str = "http://127.0.0.1:3001/v1.0"
    dolphin_id_by_profile: dict[str, str] | None = None
    dolphin_api_token: str = ""
    dolphin_cloud_api_base: str = "https://dolphin-anty-api.com"
    registration_consoles_url: str = "https://farm.farmchel.org/admin/registration-consoles"
    crm_api_base: str = "https://farm.farmchel.org"
    crm_integration_token: str = ""
    onboarding_extension_path: str = ""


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
    moderation_sent_at: str = ""
    last_checked_at: str = ""
    check_status: str = ""
    check_error: str = ""
    browser_type: str = BROWSER_OCTO
    password: str = ""
    two_fa: str = ""
    developer_id: str = ""
    login_email: str = ""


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
    dashboard: dict[str, object]
    source: str
    synced_at: str

    @property
    def records(self) -> list[dict[str, object]]:
        """Legacy alias — efficiency dashboard does not use per-console rows."""
        return []


def now_timestamp() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M")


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
        octo_uuid_by_profile=data.get("octo_uuid_by_profile", {}) or {},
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
        dolphin_command_template=data.get("dolphin_command_template", ""),
        dolphin_local_api=data.get("dolphin_local_api", "http://127.0.0.1:3001/v1.0"),
        dolphin_id_by_profile=data.get("dolphin_id_by_profile", {}) or {},
        dolphin_api_token=data.get("dolphin_api_token", ""),
        dolphin_cloud_api_base=data.get("dolphin_cloud_api_base", "https://dolphin-anty-api.com"),
        registration_consoles_url=str(
            data.get("registration_consoles_url")
            or "https://farm.farmchel.org/admin/registration-consoles"
        ).strip(),
        crm_api_base=str(data.get("crm_api_base") or "https://farm.farmchel.org").strip(),
        crm_integration_token=str(data.get("crm_integration_token") or "").strip(),
        onboarding_extension_path=str(data.get("onboarding_extension_path") or "").strip(),
    )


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


def _crm_table_island_name(page_html: str) -> str | None:
    """Livewire 4 wraps the Filament table in a named island (mode=skip on parent updates)."""
    preferred = ("pipeline-table", "warehouse-table", "table")
    names = re.findall(
        r"FRAGMENT:type=island\|name=([^|]+)\|token=[^|]+\|mode=",
        page_html or "",
    )
    for name in preferred:
        if name in names:
            return name
    for name in names:
        if "table" in name.lower():
            return name
    return names[0] if names else None


def _crm_max_records_per_page(soup: BeautifulSoup, requested: str) -> str:
    """Clamp to the largest option offered by Filament's per-page select."""
    values: list[int] = []
    for select in soup.select('select[wire\\:model\\.live="tableRecordsPerPage"], select[wire\\:model="tableRecordsPerPage"]'):
        for option in select.select("option[value]"):
            raw = str(option.get("value") or "").strip()
            if raw.isdigit():
                values.append(int(raw))
    if not values:
        return requested
    try:
        want = int(str(requested).strip())
    except ValueError:
        want = max(values)
    return str(min(max(values), max(want, min(values))))


def _html_has_crm_table_rows(html_text: str) -> bool:
    if not html_text:
        return False
    return bool(BeautifulSoup(html_text, "html.parser").select("table tbody tr"))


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

    per_page = _crm_max_records_per_page(soup, per_page)
    island_name = _crm_table_island_name(page_html)
    calls: list[dict[str, object]] = []
    if island_name:
        # Parent re-renders skip the table island; scope $set like the browser wire:model.live.
        calls = [
            {
                "method": "$set",
                "params": [],
                "metadata": {"island": {"name": island_name, "mode": "morph"}},
            }
        ]

    payload = {
        "_token": csrf["content"],
        "components": [
            {
                "snapshot": html.unescape(component["wire:snapshot"]),
                "updates": {"tableRecordsPerPage": per_page},
                "calls": calls,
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
    effects = (data.get("components") or [{}])[0].get("effects") or {}
    fragments = effects.get("islandFragments") or []
    if isinstance(fragments, list) and fragments:
        expanded = "\n".join(fragment for fragment in fragments if isinstance(fragment, str))
        if _html_has_crm_table_rows(expanded):
            return expanded

    expanded = effects.get("html") or ""
    if _html_has_crm_table_rows(expanded):
        return expanded

    # CRM may return an empty shell (island mode=skip) — keep the original page table.
    return page_html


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


def extract_profile_id_from_console_page(page_html: str, browser_type: str) -> str:
    provider = normalize_browser_type(browser_type)
    if provider == BROWSER_DOLPHIN:
        return extract_dolphin_id_from_page(page_html)
    return extract_octo_uuid_from_console_page(page_html)


def _livewire_effects_html(effects: object) -> str:
    """Join html / island fragments / partials from a Livewire effects payload."""
    if not isinstance(effects, dict):
        return ""
    parts: list[str] = []
    html_part = effects.get("html")
    if isinstance(html_part, str) and html_part.strip():
        parts.append(html_part)
    for fragment in effects.get("islandFragments") or []:
        if isinstance(fragment, str) and fragment.strip():
            parts.append(fragment)
    partials = effects.get("partials")
    if isinstance(partials, dict):
        for value in partials.values():
            if isinstance(value, str) and value.strip():
                parts.append(value)
    elif isinstance(partials, list):
        for value in partials:
            if isinstance(value, str) and value.strip():
                parts.append(value)
    return "\n".join(parts)


def _livewire_console_id_param(console_id: str):
    text = str(console_id or "").strip()
    match = re.match(r"^(\d+)", text)
    if match:
        return int(match.group(1))
    return text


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
        console_id_param = _livewire_console_id_param(target.console_id)
        if str(target.console_id).strip() != str(console_id_param):
            target.console_id = str(console_id_param)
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
                            "params": [console_id_param],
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
            detail_html = _livewire_effects_html(effects)
            extracted_octo = extract_octo_uuid_from_console_page(detail_html)
            extracted_dolphin = extract_dolphin_id_from_page(detail_html)
            if detail_html and ("dolphin" in detail_html.lower() or "octo uuid" in detail_html.lower() or "profile uuid octo" in detail_html.lower()):
                target.browser_type = detect_browser_type(
                    profile=target.profile,
                    profile_id=extracted_dolphin if extracted_dolphin != "—" else extracted_octo,
                    page_html=detail_html,
                    explicit=target.browser_type,
                )
            else:
                target.browser_type = detect_browser_type(
                    profile=target.profile,
                    profile_id=target.uuid if target.uuid != "—" else "",
                    explicit=target.browser_type,
                )
            preferred_id = extracted_dolphin if target.browser_type == BROWSER_DOLPHIN else extracted_octo
            if preferred_id and preferred_id != "—":
                target.uuid = preferred_id
            else:
                target.uuid = extract_profile_id_from_console_page(detail_html, target.browser_type)

            creds = extract_crm_account_credentials(detail_html)
            if creds.get("password"):
                target.password = creds["password"]
            if creds.get("two_fa"):
                target.two_fa = creds["two_fa"]
            if creds.get("login_email"):
                target.login_email = creds["login_email"]
            developer_id = creds.get("developer_id") or parse_play_developer_id(target.url)
            if developer_id:
                target.developer_id = developer_id
        except Exception:
            if not target.uuid or target.uuid == "—":
                target.uuid = "—"
        if not target.developer_id:
            target.developer_id = parse_play_developer_id(target.url)


def _octo_local_base(local_api: str) -> str:
    base = str(local_api or "http://127.0.0.1:58888").rstrip("/")
    return re.sub(r"/api/profiles(?:/start)?/?$", "", base, flags=re.IGNORECASE) or "http://127.0.0.1:58888"


def _octo_active_profile(local_api: str, uuid: str) -> dict | None:
    try:
        response = requests.get(f"{_octo_local_base(local_api)}/api/profiles/active", timeout=8)
        response.raise_for_status()
        payload = response.json()
        profiles = payload if isinstance(payload, list) else payload.get("data", [])
        wanted = str(uuid or "").replace("-", "").lower()
        for item in profiles or []:
            if str(item.get("uuid") or "").replace("-", "").lower() == wanted:
                return item if isinstance(item, dict) else None
    except Exception:
        return None
    return None


def _octo_stop_profile(local_api: str, uuid: str) -> None:
    try:
        requests.post(
            f"{_octo_local_base(local_api)}/api/profiles/stop",
            json={"uuid": uuid},
            timeout=30,
        )
    except requests.RequestException:
        pass


def open_console_in_octo(
    target: CheckTarget,
    command_template: str,
    local_api: str,
    *,
    flags: list[str] | None = None,
    force_restart: bool = False,
) -> tuple[bool, str]:
    if target.uuid == "—":
        return False, "UUID не найден"

    start_flags = [str(flag) for flag in (flags or []) if str(flag).strip()]

    try:
        if command_template:
            command = command_template.format(url=target.url, uuid=target.uuid, profile=target.profile)
            subprocess.Popen(command, shell=True)
            return True, "Открыто в Octo"

        active = _octo_active_profile(local_api, target.uuid)
        if active and force_restart:
            _octo_stop_profile(local_api, target.uuid)
            time.sleep(1.5)
            active = None
        if active:
            port = active.get("debug_port")
            note = " (без перезапуска — флаги расширения не применены)" if start_flags else ""
            if port:
                return True, f"Уже запущено в Octo (port {port}){note}"
            return True, f"Уже запущено в Octo{note}"

        response = requests.post(
            local_api,
            json={
                "uuid": target.uuid,
                "headless": False,
                "debug_port": True,
                "only_local": True,
                "flags": start_flags,
                "timeout": 120,
            },
            timeout=125,
        )
        data = {}
        try:
            data = response.json() if response.content else {}
        except Exception:
            data = {}

        if response.status_code >= 400:
            code = str(data.get("code") or "")
            error_text = str(data.get("error") or data.get("message") or response.text or response.reason)
            if "already_started" in code or "already started" in error_text.lower():
                if force_restart:
                    _octo_stop_profile(local_api, target.uuid)
                    time.sleep(1.5)
                    return open_console_in_octo(
                        target,
                        command_template,
                        local_api,
                        flags=start_flags,
                        force_restart=False,
                    )
                return True, "Уже запущено в Octo"
            return False, f"Octo API: {error_text}"

        if data.get("error"):
            error_text = str(data.get("error"))
            if "already started" in error_text.lower():
                return True, "Уже запущено в Octo"
            return False, f"Octo API: {error_text}"
        debug_port = data.get("debug_port")
        ext_note = " + расширение" if start_flags else ""
        return True, (
            f"Запущено в Octo (port {debug_port}){ext_note}" if debug_port else f"Запущено в Octo{ext_note}"
        )
    except requests.RequestException as error:
        return False, f"Octo API недоступен: {error}"
    except Exception as error:
        return False, f"Ошибка: {error}"


def open_console_in_browser(
    target: CheckTarget,
    config: Config,
    *,
    force_start: bool = True,
    extension_path: str = "",
) -> tuple[bool, str]:
    from services.antidetect import chromium_load_extension_flags, resolve_onboarding_extension_path

    provider = normalize_browser_type(getattr(target, "browser_type", BROWSER_OCTO))
    target.browser_type = provider
    resolved_ext = resolve_onboarding_extension_path(
        extension_path or getattr(config, "onboarding_extension_path", "") or ""
    )
    start_flags = chromium_load_extension_flags(resolved_ext) if resolved_ext else []

    if provider == BROWSER_DOLPHIN:
        # force_start: always hit Dolphin Local API — never trust a zombie CDP in .env.
        # Dolphin Local API has no reliable --load-extension; extension must be on the profile.
        return open_console_in_dolphin(
            target.uuid,
            local_api=config.dolphin_local_api,
            token=config.dolphin_api_token,
            command_template=config.dolphin_command_template,
            url=target.url,
            profile=target.profile,
            automation=True,
            force_start=force_start,
        )
    return open_console_in_octo(
        target,
        config.octo_command_template,
        config.octo_local_api,
        flags=start_flags,
        force_restart=bool(force_start and start_flags),
    )


def check_console_can_launch(
    target: CheckTarget,
    config: Config,
    cache: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Resolve profile id and probe Local API — does not start the browser."""
    resolve_target_profile_id(target, config, cache if cache is not None else {})
    provider = normalize_browser_type(getattr(target, "browser_type", BROWSER_OCTO))
    if provider == BROWSER_DOLPHIN:
        return check_dolphin_can_launch(
            target.uuid,
            local_api=config.dolphin_local_api,
            token=config.dolphin_api_token,
            command_template=config.dolphin_command_template,
        )
    return check_octo_can_launch(
        target.uuid,
        config.octo_local_api,
        command_template=config.octo_command_template,
    )


def resolve_target_uuid(target: CheckTarget, config: Config) -> str:
    provider = normalize_browser_type(getattr(target, "browser_type", BROWSER_OCTO))
    if target.uuid and target.uuid != "—":
        normalized = normalize_profile_id(target.uuid, provider)
        if normalized != "—":
            return normalized

    if provider == BROWSER_DOLPHIN:
        mapping = config.dolphin_id_by_profile or {}
        by_profile = mapping.get(target.profile, "")
        return normalize_profile_id(by_profile, BROWSER_DOLPHIN)

    by_profile = (config.octo_uuid_by_profile or {}).get(target.profile, "")
    if by_profile:
        return normalize_profile_id(by_profile.strip(), BROWSER_OCTO)
    return "—"


def resolve_target_profile_id(target: CheckTarget, config: Config, cache: dict[str, str]) -> str:
    """Resolve Octo UUID or Dolphin ID depending on CRM browser type."""
    target.browser_type = normalize_browser_type(getattr(target, "browser_type", "")) or detect_browser_type(profile=target.profile)
    target.uuid = resolve_target_uuid(target, config)
    if target.uuid != "—":
        return target.uuid
    if target.browser_type == BROWSER_DOLPHIN:
        target.uuid = fetch_dolphin_id_by_profile(
            target.profile,
            config.dolphin_api_token,
            config.dolphin_cloud_api_base,
            cache,
        )
    else:
        target.uuid = fetch_octo_uuid_by_profile(target.profile, config, cache)
    return target.uuid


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
    css_name = str(data_column).replace("_", "-")
    cell = row.select_one(f"td.fi-ta-cell-{css_name}")
    if cell is not None:
        return cell
    cell = row.select_one(f'td[wire\\:key$=".column.{data_column}"], td[wire\\:key*=".column.{data_column}"]')
    if cell is not None:
        return cell
    cells = row.select("td")
    if fallback_index is not None and len(cells) > fallback_index:
        return cells[fallback_index]
    return None


def extract_crm_console_id(id_cell) -> str:
    """CRM ID column now includes GEO badges (`1506 CZ`); Livewire needs the numeric record id."""
    if id_cell is None:
        return ""
    key = str(id_cell.get("wire:key") or "")
    match = re.search(r"\.record\.(\d+)\.column\.", key)
    if match:
        return match.group(1)
    text = id_cell.get_text(" ", strip=True)
    match = re.match(r"^(\d+)", text)
    return match.group(1) if match else text


def _crm_upload_status_cell(row):
    return (
        get_crm_table_cell(row, "app_upload_status")
        or get_crm_table_cell(row, "operational_status", 3)
    )


def parse_consoles(html_text: str, blocked_statuses: list[str]) -> list[CheckTarget]:
    soup = BeautifulSoup(html_text, "html.parser")
    targets: list[CheckTarget] = []

    for row in soup.select("table tbody tr"):
        cells = row.select("td")
        if len(cells) < 3:
            continue

        id_cell = get_crm_table_cell(row, "id", 1)
        console_cell = get_crm_table_cell(row, "app_upload_console_link", 2)
        status_cell = _crm_upload_status_cell(row)
        dates_cell = get_crm_table_cell(row, "app_upload_dates", 9)
        if id_cell is None or console_cell is None:
            continue
        console_id = extract_crm_console_id(id_cell)
        if not console_id:
            continue
        console_text = console_cell.get_text(" ", strip=True)
        upload_status = status_cell.get_text(" ", strip=True) if status_cell else ""
        uploaded_at = extract_crm_upload_date(dates_cell)
        moderation_sent_at = extract_crm_pipeline_date(
            dates_cell, "app_moderation_sent_at", "В модерку"
        )
        profile = extract_profile(console_text, console_id)
        browser_type = detect_browser_type(
            profile=profile,
            browser_cell_text=extract_browser_from_row(row),
        )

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
                profile=profile,
                console_id=console_id,
                upload_status=upload_status,
                uploaded_at=uploaded_at,
                moderation_sent_at=moderation_sent_at,
                browser_type=browser_type,
                developer_id=parse_play_developer_id(link),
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
        status_cell = _crm_upload_status_cell(row)
        dates_cell = get_crm_table_cell(row, "app_upload_dates", 9)
        geo_cell = get_crm_table_cell(row, "geo")
        responsible_cell = get_crm_table_cell(row, "app_upload_responsible")
        if id_cell is None:
            continue
        console_id = extract_crm_console_id(id_cell)
        if not console_id:
            continue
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
        geo_text = geo_cell.get_text(" ", strip=True) if geo_cell else ""
        if not geo_text:
            # GEO badge is rendered inside the ID column on newer CRM layouts.
            geo_text = re.sub(r"^\d+\s*", "", id_cell.get_text(" ", strip=True)).strip()
        records.append(
            {
                "console_id": console_id,
                "profile": extract_profile(console_cell.get_text(" ", strip=True), console_id) if console_cell else console_id,
                "source": "upload",
                "uploaded_at": uploaded_at,
                "uploaded_on": uploaded_on,
                "status": status or "Без статуса",
                "outcome": classify_upload_outcome(status),
                "geo": geo_text or "—",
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
        console_id = extract_crm_console_id(id_cell) or id_cell.get_text(" ", strip=True)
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


def _save_statistics_cache(dashboard: dict[str, object]) -> str:
    """Atomically replace the local efficiency-dashboard snapshot."""
    if not dashboard or not (dashboard.get("cards") or dashboard.get("blocks")):
        raise RuntimeError("CRM вернула пустой дашборд эффективности — кэш не перезаписан")
    STATS_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    synced_at = now_timestamp()

    with sqlite3.connect(STATS_CACHE_PATH) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS statistics_snapshot (payload TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS statistics_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("DELETE FROM statistics_snapshot")
        connection.execute(
            "INSERT INTO statistics_snapshot(payload) VALUES (?)",
            (json.dumps({"kind": "efficiency_dashboard", "dashboard": dashboard}, ensure_ascii=False),),
        )
        connection.execute(
            "INSERT OR REPLACE INTO statistics_meta(key, value) VALUES ('synced_at', ?)",
            (synced_at,),
        )
        connection.execute(
            "INSERT OR REPLACE INTO statistics_meta(key, value) VALUES ('kind', ?)",
            ("efficiency_dashboard",),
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
    if not rows:
        return None
    try:
        payload = json.loads(rows[0][0])
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict) and payload.get("kind") == "efficiency_dashboard":
        dashboard = payload.get("dashboard") or {}
        if isinstance(dashboard, dict) and (dashboard.get("cards") or dashboard.get("blocks")):
            return StatisticsDataset(dashboard, "cache", synced[0] if synced else "неизвестно")
    return None


def _fetch_efficiency_statistics_from_site(
    *,
    date_from: date | str | None = None,
    date_until: date | str | None = None,
    granularity: str = "day",
) -> dict[str, object]:
    """Load CRM efficiency dashboard only (no upload/warehouse tables)."""
    from services.efficiency import fetch_efficiency_dashboard, period_for_preset

    config = load_config()
    session = make_session()
    login_to_admin(session, config)
    if date_from is None or date_until is None:
        start, end = period_for_preset("month")
        date_from = date_from or start
        date_until = date_until or end
    dashboard = fetch_efficiency_dashboard(
        session,
        consoles_url=config.consoles_url,
        date_from=date_from,
        date_until=date_until,
        granularity=granularity or "day",
    )
    return dashboard.to_dict()


def load_upload_statistics_from_site(
    *,
    date_from: date | str | None = None,
    date_until: date | str | None = None,
    granularity: str = "day",
) -> StatisticsDataset:
    """Fetch efficiency dashboard from CRM, falling back to last local snapshot."""
    try:
        dashboard = _fetch_efficiency_statistics_from_site(
            date_from=date_from,
            date_until=date_until,
            granularity=granularity,
        )
        return StatisticsDataset(dashboard, "live", _save_statistics_cache(dashboard))
    except Exception as live_error:
        cached = _load_statistics_cache()
        if cached is not None and cached.dashboard:
            return cached
        raise RuntimeError(
            f"Не удалось загрузить дашборд эффективности из CRM и локальный кэш ещё не создан: {live_error}"
        ) from live_error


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
        browser_type = detect_browser_type(profile=profile)
        if browser_type == BROWSER_DOLPHIN and uuid and not is_valid_profile_id(uuid, BROWSER_OCTO):
            uuid = normalize_profile_id(uuid, BROWSER_DOLPHIN)
        targets.append(
            CheckTarget(
                url=url,
                profile=profile,
                console_id=console_id,
                upload_status="Ручной ввод",
                uuid=uuid or "—",
                uploaded_at=now_timestamp(),
                browser_type=browser_type,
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
        resolve_target_profile_id(target, config, uuid_cache)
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
        target.check_status = status
        target.check_error = error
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
        self.geometry("1536x960")
        self.minsize(1280, 800)

        self._targets: list[CheckTarget] = []
        self._farm_targets: list = []
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._is_busy = False
        self._automation_running = False
        self._automation_stop_requested = False
        self._automation_process: subprocess.Popen | None = None
        self._automation_force_stop_after: str | None = None
        self._automation_start_button: ttk.Button | None = None
        self._automation_stop_buttons: list[ttk.Button] = []
        self._automation_queue: list[dict[str, str]] = []
        self._automation_queue_label: tk.Label | None = None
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
        self._sync_job: str | None = None
        self._sync_in_flight = False
        self._sync_generation = 0
        self._last_crm_sync_at = ""
        self._current_nav = ""
        self._statistics_panel = None
        self._statistics_empty = None
        self._statistics_dataset = None
        self._automation_page_host = None
        self._automation_initialized = False
        self._logs_tree = None
        self._log_viewer_text = None
        self._settings_cards = []
        self._settings_rendered = False
        self._settings_controller = None
        self._logs_loaded_at = 0.0
        self._last_import_summary = {"rows": 0, "new": 0, "updates": 0, "duplicates": 0, "errors": 0}

        self._configure_style()
        self._build_ui()
        self._wire_crm_sync_controls()
        self._schedule_crm_sync(initial=True)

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
                errors = 0
                for row in reader:
                    profile = (row.get("Профиль") or row.get("profile") or "").strip()
                    if not profile:
                        errors += 1
                        if getattr(self, "_import_skip_var", None) and self._import_skip_var.get():
                            continue
                        continue
                    browser_raw = (
                        row.get("Браузер")
                        or row.get("browser")
                        or row.get("browser_type")
                        or row.get("Открыть в")
                        or ""
                    ).strip()
                    browser_type = detect_browser_type(profile=profile, explicit=browser_raw)
                    imported.append(
                        CheckTarget(
                            url=(row.get("url") or row.get("URL") or row.get("Ссылка") or "").strip(),
                            profile=profile,
                            console_id=(row.get("ID") or row.get("id") or row.get("console_id") or profile).strip(),
                            upload_status=(row.get("Статус") or row.get("upload_status") or "Импорт CSV").strip(),
                            uuid=(row.get("UUID") or row.get("uuid") or row.get("Dolphin ID") or row.get("dolphin_id") or "—").strip() or "—",
                            uploaded_at=normalize_timestamp(row.get("uploaded_at") or row.get("Залито") or row.get("upload_date") or row.get("date") or row.get("даты") or ""),
                            moderation_sent_at=normalize_timestamp(row.get("В модерку") or row.get("moderation_sent_at") or ""),
                            last_checked_at=normalize_timestamp(row.get("last_checked_at") or row.get("Последняя проверка") or ""),
                            browser_type=browser_type,
                        )
                    )
            if not imported:
                messagebox.showwarning("Импорт CSV", "В файле не найдено строк с профилем.")
                return
            existing_uuids = {normalize_uuid(t.uuid) for t in self._targets if normalize_uuid(t.uuid)}
            duplicates = sum(1 for item in imported if normalize_uuid(item.uuid) and normalize_uuid(item.uuid) in existing_uuids)
            new_count = len(imported) - duplicates
            self._targets = imported
            self._last_import_summary = {
                "rows": len(imported),
                "new": new_count,
                "updates": duplicates,
                "duplicates": duplicates,
                "errors": errors,
            }
            self._fill_consoles(imported)
            self.result_panel.set_data([])
            self._last_results = []
            append_import_event(
                source=os.path.basename(filepath),
                rows=len(imported),
                new=new_count,
                updates=duplicates,
                duplicates=duplicates,
                errors=errors,
                note="Полная замена списка консолей",
            )
            ToastNotification.show(self, f"Импортировано консолей: {len(imported)}", kind="success")
        except Exception as error:
            messagebox.showerror("Импорт CSV", str(error))

    def _show_import_history(self) -> None:
        text = format_history_text()
        dialog = tk.Toplevel(self)
        dialog.title("История импорта")
        dialog.geometry("720x420")
        dialog.transient(self)
        body = StyleManager.text_widget(dialog, wrap=tk.WORD, font=StyleManager.FONT_MONO)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        body.insert("1.0", text)
        body.configure(state="disabled")
        SoftButton(dialog, text="Закрыть", style="Secondary.TButton", command=dialog.destroy).pack(pady=(0, 12))


    def _build_ui(self) -> None:
        from ui.dashboard import DashboardAnalytics
        from ui.icons import IconStore
        from ui.shell import Sidebar, StatusBar, TopBar
        from ui.theme import SoftButton, StyleManager

        self._icons = IconStore()
        self.geometry("1536x960")
        self.minsize(1200, 720)
        self.title("Google Play Automation Suite")

        shell = ttk.Frame(self, style="Root.TFrame")
        shell.pack(fill=tk.BOTH, expand=True)
        shell.rowconfigure(0, weight=1)
        shell.columnconfigure(1, weight=1)

        self._sidebar = Sidebar(shell, self._icons, self._handle_nav)
        self._sidebar.grid(row=0, column=0, sticky="nsw")

        content = ttk.Frame(shell, style="Root.TFrame", padding=(StyleManager.PAGE_MARGIN, 8, StyleManager.PAGE_MARGIN, 0))
        content.grid(row=0, column=1, sticky="nsew")
        content.rowconfigure(1, weight=1)
        content.columnconfigure(0, weight=1)

        self._topbar = TopBar(content, self._icons, self)
        self._topbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self._pages = {}
        self.page_host = ttk.Frame(content, style="Root.TFrame")
        self.page_host.grid(row=1, column=0, sticky="nsew")
        self.page_host.rowconfigure(0, weight=1)
        self.page_host.columnconfigure(0, weight=1)

        # ── Dashboard ───────────────────────────────────────────────
        dashboard = ttk.Frame(self.page_host, style="Root.TFrame")
        dashboard.grid(row=0, column=0, sticky="nsew")
        dashboard.rowconfigure(1, weight=2)
        dashboard.rowconfigure(2, weight=2)
        dashboard.columnconfigure(0, weight=1)
        self._pages["dashboard"] = dashboard

        self.stat_cards = StatCardsBar(
            dashboard,
            [
                ("total", "Всего консолей"),
                ("moderation", "В модерации"),
                ("published", "Опубликовано"),
                ("errors", "Ошибки / проблемы"),
                ("unchecked", "Не проверено"),
            ],
            icons=self._icons,
        )
        self.stat_cards.grid(row=0, column=0, sticky="ew", pady=(0, 12))

        self.dashboard_analytics = DashboardAnalytics(dashboard)
        self.dashboard_analytics.grid(row=1, column=0, sticky="nsew")

        dash_bottom = ttk.Frame(dashboard, style="Root.TFrame")
        dash_bottom.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        dash_bottom.columnconfigure(0, weight=2)
        dash_bottom.columnconfigure(1, weight=2)
        dash_bottom.columnconfigure(2, weight=1)
        dash_bottom.rowconfigure(0, weight=1)

        attn = StyleManager.card_frame(dash_bottom, padx=12, pady=12)
        attn.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(attn, text="Требуют внимания", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self._dash_attention = tk.Frame(attn, bg=StyleManager.BG_CARD)
        self._dash_attention.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        recent = StyleManager.card_frame(dash_bottom, padx=12, pady=12)
        recent.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        tk.Label(recent, text="Последние проверки", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self._dash_recent = tk.Frame(recent, bg=StyleManager.BG_CARD)
        self._dash_recent.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        quick = StyleManager.card_frame(dash_bottom, padx=12, pady=12)
        quick.grid(row=0, column=2, sticky="nsew")
        tk.Label(quick, text="Быстрые действия", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        for title, cmd, style in (
            ("Загрузить с сайта", self.start_load, "Primary.TButton"),
            ("Проверить все", self.start_check, "Secondary.TButton"),
            ("Импорт CSV", self.import_from_csv, "Secondary.TButton"),
            ("Автоматизация", self.open_automation_window, "Ghost.TButton"),
            ("Открыть статистику", self.start_load_statistics, "Ghost.TButton"),
        ):
            SoftButton(quick, text=title, style=style, command=cmd).pack(fill=tk.X, pady=3)

        # ── Consoles page (dense desktop layout) ─────────────────────
        consoles = ttk.Frame(self.page_host, style="Root.TFrame")
        consoles.grid(row=0, column=0, sticky="nsew")
        consoles.rowconfigure(1, weight=1)
        consoles.columnconfigure(0, weight=1)
        self._pages["consoles"] = consoles

        gap = StyleManager.CONTROL_SPACING
        section = StyleManager.SECTION_SPACING

        # Shrink-wrap toolbar — must NOT stretch into a tall empty card
        bulk = StyleManager.card_frame(
            consoles, padx=10, pady=6, radius=StyleManager.RADIUS_MEDIUM, shrink=True
        )
        bulk.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._consoles_selected_label = tk.Label(
            bulk,
            text="Выбрано: 0 · Консолей: 0",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_SMALL,
        )
        self._consoles_selected_label.pack(side=tk.LEFT)
        self.console_count_label = self._consoles_selected_label
        SoftButton(bulk, text="Проверить", style="Secondary.TButton", command=self.start_check).pack(
            side=tk.LEFT, padx=(10, 0)
        )
        SoftButton(bulk, text="Автоматизировать", style="Secondary.TButton", command=self.open_automation_window).pack(
            side=tk.LEFT, padx=(gap, 0)
        )
        SoftButton(bulk, text="Открыть профиль", style="Ghost.TButton", command=self.start_open_octo).pack(
            side=tk.LEFT, padx=(gap, 0)
        )
        SoftButton(bulk, text="Проверить запуск", style="Ghost.TButton", command=self.start_check_launch).pack(
            side=tk.LEFT, padx=(gap, 0)
        )
        SoftButton(bulk, text="В тестовый", style="Accent.TButton", command=self.mark_selected_sent_to_test).pack(
            side=tk.LEFT, padx=(gap, 0)
        )
        SoftButton(bulk, text="Удалить", style="Danger.TButton", command=self.clear_all).pack(side=tk.LEFT, padx=(gap, 0))

        self._consoles_split = ttk.Panedwindow(consoles, orient=tk.VERTICAL)
        self._consoles_split.grid(row=1, column=0, sticky="nsew")

        top_pane = ttk.Frame(self._consoles_split, style="Root.TFrame")
        top_pane.columnconfigure(0, weight=1)
        top_pane.columnconfigure(1, weight=0, minsize=250)
        top_pane.rowconfigure(0, weight=1)
        self._consoles_split.add(top_pane, weight=65)

        table_card = StyleManager.card_frame(top_pane, padx=10, pady=8, radius=StyleManager.RADIUS_MEDIUM)
        table_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        table_card.rowconfigure(0, weight=1)
        table_card.columnconfigure(0, weight=1)
        self.consoles_page_panel = DashboardList(
            table_card,
            mode="console",
            show_checkboxes=True,
            empty_title="Список пуст",
            empty_description="Загрузите CRM или CSV — список появится здесь.",
            empty_icon="consoles",
            empty_primary_text="Загрузить с сайта",
            empty_primary_command=self.start_load,
            empty_secondary_text="Вручную",
            empty_secondary_command=self.open_manual_load_dialog,
            on_double_click=lambda row: open_external_url(row.get("url", "")) if row.get("url") else None,
            on_select=self._on_console_row_selected,
            on_check_change=self._refresh_consoles_bulk_label,
            show_status_filters=True,
            icons=self._icons,
        )
        self.consoles_page_panel.grid(row=0, column=0, sticky="nsew")
        self.console_panel = self.consoles_page_panel

        self._console_detail = StyleManager.card_frame(
            top_pane, padx=10, pady=10, elevated=True, radius=StyleManager.RADIUS_MEDIUM
        )
        self._console_detail.grid(row=0, column=1, sticky="nsew")
        self._console_detail.configure(width=300)
        self._console_detail.grid_propagate(False)

        from ui.components import StatusBadge

        self._detail_empty = tk.Frame(self._console_detail, bg=StyleManager.BG_CARD)
        self._detail_empty.pack(fill=tk.BOTH, expand=True)
        empty_inner = tk.Frame(self._detail_empty, bg=StyleManager.BG_CARD)
        empty_inner.place(relx=0.5, rely=0.35, anchor=tk.CENTER)
        tk.Label(
            empty_inner,
            text="Выберите консоль",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT,
            font=StyleManager.FONT_CARD_TITLE,
        ).pack()
        tk.Label(
            empty_inner,
            text="Клик по строке слева —\nпрофиль, GEO и действия.",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            justify=tk.CENTER,
        ).pack(pady=(6, 0))

        self._detail_content = tk.Frame(self._console_detail, bg=StyleManager.BG_CARD)
        title_row = tk.Frame(self._detail_content, bg=StyleManager.BG_CARD)
        title_row.pack(fill=tk.X)
        self._detail_title = tk.Label(
            title_row,
            text="",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT,
            font=(StyleManager.FONT_FAMILY, 12, "bold"),
            anchor="w",
            wraplength=220,
        )
        self._detail_title.pack(side=tk.LEFT, fill=tk.X, expand=True)
        SoftButton(
            title_row,
            text="⧉",
            style="Ghost.TButton",
            command=lambda: self._copy_detail_field("profile"),
            width=3,
        ).pack(side=tk.RIGHT, padx=(4, 0))
        self._detail_badge = StatusBadge(self._detail_content, text="", kind="muted", bg=StyleManager.BG_CARD)
        self._detail_badge.pack(anchor="w", pady=(4, 6))
        self._detail_status = tk.Label(
            self._detail_content, text="", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY
        )
        # Status is shown in the badge — keep label for compatibility, do not pack.
        self._detail_fields = tk.Frame(self._detail_content, bg=StyleManager.BG_CARD)
        self._detail_fields.pack(fill=tk.X)
        self._detail_field_vars: dict[str, tk.Label] = {}
        self._detail_secrets: dict[str, str] = {
            "profile": "",
            "uuid": "",
            "password": "",
            "two_fa": "",
            "two_fa_secret": "",
            "developer_id": "",
        }
        self._detail_totp_job: str | None = None
        copyable_fields = {"uuid", "password", "two_fa", "developer_id"}
        for key, label in (
            ("browser", "Браузер"),
            ("uuid", "Profile ID"),
            ("password", "Пароль"),
            ("two_fa", "2FA код"),
            ("developer_id", "Dev ID"),
            ("octo", "Запуск"),
        ):
            row = tk.Frame(self._detail_fields, bg=StyleManager.BG_CARD)
            row.pack(fill=tk.X, pady=1)
            tk.Label(
                row,
                text=label,
                bg=StyleManager.BG_CARD,
                fg=StyleManager.TEXT_MUTED,
                font=StyleManager.FONT_TINY,
                width=10,
                anchor="w",
            ).pack(side=tk.LEFT)
            value = tk.Label(
                row,
                text="—",
                bg=StyleManager.BG_CARD,
                fg=StyleManager.TEXT_SECONDARY,
                font=StyleManager.FONT_SMALL,
                anchor="w",
                wraplength=150,
                justify=tk.LEFT,
            )
            value.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self._detail_field_vars[key] = value
            if key in copyable_fields:
                SoftButton(
                    row,
                    text="⧉",
                    style="Ghost.TButton",
                    command=lambda field=key: self._copy_detail_field(field),
                    width=3,
                ).pack(side=tk.RIGHT)

        SoftButton(
            self._detail_content,
            text="Скопировать UUID · 2FA · пароль",
            style="Secondary.TButton",
            command=self._copy_detail_secrets_bundle,
        ).pack(fill=tk.X, pady=(6, 0))

        self._detail_tags = tk.Frame(self._detail_content, bg=StyleManager.BG_CARD)
        self._detail_tags.pack(fill=tk.X, pady=(4, 0))
        self._detail_activity = tk.Label(
            self._detail_content,
            text="",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
            justify=tk.LEFT,
            anchor="nw",
            wraplength=260,
        )
        self._detail_activity.pack(fill=tk.X, pady=(2, 0))
        self._detail_body = tk.Label(self._detail_content, text="", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED)

        actions = tk.Frame(self._detail_content, bg=StyleManager.BG_CARD)
        actions.pack(fill=tk.X, pady=(8, 0), side=tk.BOTTOM)
        SoftButton(actions, text="Открыть профиль", style="Accent.TButton", command=self.start_open_octo).pack(
            fill=tk.X, pady=(0, 4)
        )
        SoftButton(actions, text="Проверить запуск", style="Ghost.TButton", command=self.start_check_launch).pack(
            fill=tk.X, pady=(0, 4)
        )
        SoftButton(actions, text="Открыть сайты", style="Secondary.TButton", command=self.start_open_quick_sites).pack(
            fill=tk.X, pady=(0, 4)
        )
        SoftButton(
            actions,
            text="Пароли приложений",
            style="Secondary.TButton",
            command=self.start_open_app_passwords,
        ).pack(fill=tk.X, pady=(0, 4))
        SoftButton(actions, text="В тестовый", style="Accent.TButton", command=self.mark_selected_sent_to_test).pack(
            fill=tk.X, pady=(0, 4)
        )
        SoftButton(actions, text="Вернуть из тестового", style="Ghost.TButton", command=self.clear_selected_test_status).pack(
            fill=tk.X, pady=(0, 4)
        )
        SoftButton(actions, text="Проверить", style="Secondary.TButton", command=self.start_check).pack(fill=tk.X)

        bottom_pane = ttk.Frame(self._consoles_split, style="Root.TFrame")
        bottom_pane.rowconfigure(0, weight=1)
        bottom_pane.columnconfigure(0, weight=1)
        self._consoles_split.add(bottom_pane, weight=35)

        results_card = StyleManager.card_frame(bottom_pane, padx=10, pady=8, radius=StyleManager.RADIUS_MEDIUM)
        results_card.grid(row=0, column=0, sticky="nsew")
        results_card.rowconfigure(1, weight=1)
        results_card.columnconfigure(0, weight=1)

        results_header = tk.Frame(results_card, bg=StyleManager.BG_CARD)
        results_header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(
            results_header,
            text="Результаты проверки",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT,
            font=StyleManager.FONT_CARD_TITLE,
        ).pack(side=tk.LEFT)
        self.result_count_label = tk.Label(
            results_header,
            text="· нет данных",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_MUTED,
            font=StyleManager.FONT_TINY,
        )
        self.result_count_label.pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(
            results_header, text="Открыть профиль", style="Secondary.TButton", command=self.start_open_from_results
        ).pack(side=tk.RIGHT)

        self.result_panel = DashboardList(
            results_card,
            mode="result",
            show_checkboxes=True,
            empty_title="Нет результатов",
            empty_description="Запустите проверку — итоги появятся здесь.",
            empty_icon="check",
            empty_primary_text="",
            empty_primary_command=None,
            on_double_click=self._copy_result_profile,
            icons=self._icons,
        )
        self.result_panel.grid(row=1, column=0, sticky="nsew")

        def _init_consoles_sash() -> None:
            try:
                self._consoles_split.paneconfigure(top_pane, minsize=200)
                self._consoles_split.paneconfigure(bottom_pane, minsize=120)
                total = max(self._consoles_split.winfo_height(), 360)
                self._consoles_split.sashpos(0, int(total * 0.66))
            except Exception:
                pass

        self.after(80, _init_consoles_sash)

        # ── Farm (registration-consoles) ─────────────────────────────
        from ui.pages.farm_page import FarmList

        farm_page = ttk.Frame(self.page_host, style="Root.TFrame")
        farm_page.grid(row=0, column=0, sticky="nsew")
        farm_page.rowconfigure(1, weight=1)
        farm_page.columnconfigure(0, weight=1)
        self._pages["farm"] = farm_page

        farm_bulk = StyleManager.card_frame(
            farm_page, padx=10, pady=6, radius=StyleManager.RADIUS_MEDIUM, shrink=True
        )
        farm_bulk.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._farm_selected_label = tk.Label(
            farm_bulk,
            text="Выбрано: 0 · Фарм: 0",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_SMALL,
        )
        self._farm_selected_label.pack(side=tk.LEFT)
        SoftButton(farm_bulk, text="Загрузить фарм", style="Primary.TButton", command=self.start_load_farm).pack(
            side=tk.LEFT, padx=(10, 0)
        )
        SoftButton(
            farm_bulk,
            text="Открыть с расширением",
            style="Accent.TButton",
            command=self.start_open_farm,
        ).pack(side=tk.LEFT, padx=(gap, 0))
        SoftButton(
            farm_bulk,
            text="Проверить запуск",
            style="Ghost.TButton",
            command=self.start_check_farm_launch,
        ).pack(side=tk.LEFT, padx=(gap, 0))

        farm_card = StyleManager.card_frame(farm_page, padx=10, pady=8, radius=StyleManager.RADIUS_MEDIUM)
        farm_card.grid(row=1, column=0, sticky="nsew")
        farm_card.rowconfigure(0, weight=1)
        farm_card.columnconfigure(0, weight=1)
        self.farm_panel = FarmList(
            farm_card,
            on_check_change=self._refresh_farm_bulk_label,
            on_load=self.start_load_farm,
            icons=self._icons,
        )
        self.farm_panel.grid(row=0, column=0, sticky="nsew")

        # ── Statistics ──────────────────────────────────────────────
        statistics_page = ttk.Frame(self.page_host, style="Root.TFrame")
        statistics_page.grid(row=0, column=0, sticky="nsew")
        statistics_page.rowconfigure(0, weight=1)
        statistics_page.columnconfigure(0, weight=1)
        self._pages["statistics"] = statistics_page
        self._statistics_empty = StyleManager.card_frame(statistics_page, padx=28, pady=28)
        self._statistics_empty.grid(row=0, column=0, sticky="new")
        tk.Label(self._statistics_empty, text="Статистика ещё не загружена", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(
            self._statistics_empty,
            text="Данные берутся только с CRM «Дашборд эффективности» (Сегодня / Неделя / Месяц / 3 месяца / Год и свой период).",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            wraplength=680,
            justify=tk.LEFT,
        ).pack(anchor="w", pady=(6, 14))
        SoftButton(self._statistics_empty, text="Загрузить статистику", style="Primary.TButton", command=self.start_load_statistics).pack(anchor="w")
        SoftButton(
            self._statistics_empty,
            text="Сформировать отчёт",
            style="Accent.TButton",
            command=self.open_stats_report_dialog,
        ).pack(anchor="w", pady=(8, 0))

        # ── Automation ──────────────────────────────────────────────
        automation_page = ttk.Frame(self.page_host, style="Root.TFrame")
        automation_page.grid(row=0, column=0, sticky="nsew")
        automation_page.rowconfigure(0, weight=1)
        automation_page.columnconfigure(0, weight=1)
        self._pages["automation"] = automation_page
        self._automation_page_host = automation_page
        automation_placeholder = StyleManager.card_frame(automation_page, padx=28, pady=28)
        automation_placeholder.grid(row=0, column=0, sticky="new")
        tk.Label(automation_placeholder, text="Автоматизация Google Play", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        tk.Label(automation_placeholder, text="Откройте автоматизацию — здесь будет редактор шаблона, выбор профиля и журнал запуска.", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_SECONDARY, wraplength=760, justify=tk.LEFT).pack(anchor="w", pady=(6, 14))
        SoftButton(automation_placeholder, text="Открыть автоматизацию", style="Accent.TButton", command=self.open_automation_window).pack(anchor="w")

        # ── Report ──────────────────────────────────────────────────
        report_page = ttk.Frame(self.page_host, style="Root.TFrame")
        report_page.grid(row=0, column=0, sticky="nsew")
        report_page.rowconfigure(0, weight=1)
        report_page.columnconfigure(0, weight=1)
        self._pages["report"] = report_page
        from ui.pages.report_page import ReportPage

        self._report_page = ReportPage(report_page, self)
        self._report_page.grid(row=0, column=0, sticky="nsew")

        # ── Import / Export ─────────────────────────────────────────
        import_page = ttk.Frame(self.page_host, style="Root.TFrame")
        import_page.grid(row=0, column=0, sticky="nsew")
        import_page.columnconfigure(0, weight=1)
        import_page.rowconfigure(2, weight=1)
        self._pages["import"] = import_page

        actions_row = ttk.Frame(import_page, style="Root.TFrame")
        actions_row.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        for col in range(5):
            actions_row.columnconfigure(col, weight=1)
        for index, (title, subtitle, icon, cmd) in enumerate(
            [
                ("Импорт CSV", "Загрузить список консолей из файла", "upload", self.import_from_csv),
                ("Экспорт CSV", "Сохранить текущие данные", "download", self.export_to_csv),
                ("Ручная загрузка", "Вставить UUID и профили", "edit", self.open_manual_load_dialog),
                ("Скачать шаблон", "CSV-шаблон для импорта", "file", lambda: self._download_csv_template()),
                ("История импорта", "Последние операции импорта", "clock", self._show_import_history),
            ]
        ):
            card = StyleManager.card_frame(actions_row, padx=14, pady=16)
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            photo = self._icons.get(icon, size=22, color=StyleManager.ACCENT_TEAL)
            lbl = tk.Label(card, image=photo, bg=StyleManager.BG_CARD, cursor="hand2")
            lbl.image = photo
            lbl.pack()
            tk.Label(card, text=title, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(pady=(8, 0))
            tk.Label(card, text=subtitle, bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, wraplength=140, justify=tk.CENTER).pack(pady=(4, 0))
            for w in (card, lbl):
                w.bind("<Button-1>", lambda _e, c=cmd: c())
                w.bind("<Enter>", lambda _e, fr=card: fr.configure(highlightbackground=StyleManager.BORDER_ACTIVE))
                w.bind("<Leave>", lambda _e, fr=card: fr.configure(highlightbackground=StyleManager.BORDER))

        mid_import = ttk.Frame(import_page, style="Root.TFrame")
        mid_import.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        mid_import.columnconfigure(0, weight=1)
        mid_import.columnconfigure(1, weight=1)
        mid_import.columnconfigure(2, weight=0)

        drop = StyleManager.card_frame(mid_import, padx=18, pady=18)
        drop.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(drop, text="Импорт из CSV", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        zone = tk.Frame(drop, bg=StyleManager.BG_INPUT, highlightthickness=1, highlightbackground=StyleManager.BORDER, highlightcolor=StyleManager.ACCENT_TEAL, padx=20, pady=28)
        zone.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        cloud = self._icons.get("cloud", size=28, color=StyleManager.ACCENT_TEAL)
        cloud_lbl = tk.Label(zone, image=cloud, bg=StyleManager.BG_INPUT, cursor="hand2")
        cloud_lbl.image = cloud
        cloud_lbl.pack()
        tk.Label(zone, text="Нажмите, чтобы выбрать CSV-файл", bg=StyleManager.BG_INPUT, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL).pack(pady=(8, 12))
        SoftButton(zone, text="Выбрать файл", style="Primary.TButton", command=self.import_from_csv).pack()
        for w in (zone, cloud_lbl):
            w.bind("<Button-1>", lambda _e: self.import_from_csv())

        manual_card = StyleManager.card_frame(mid_import, padx=14, pady=14)
        manual_card.grid(row=0, column=1, sticky="nsew", padx=(0, 8))
        manual_card.rowconfigure(2, weight=1)
        manual_card.columnconfigure(0, weight=1)
        tk.Label(manual_card, text="Ручная загрузка", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, sticky="w")
        tabs = tk.Frame(manual_card, bg=StyleManager.BG_CARD)
        tabs.grid(row=1, column=0, sticky="w", pady=(8, 8))
        tk.Label(tabs, text="Консоли", bg=StyleManager.BG_CARD, fg=StyleManager.ACCENT_TEAL, font=("Segoe UI Semibold", 10)).pack(side=tk.LEFT, padx=(0, 12))
        tk.Label(tabs, text="Профили", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=("Segoe UI Semibold", 10)).pack(side=tk.LEFT)
        self.manual_inline_text = StyleManager.text_widget(manual_card, height=10, wrap=tk.NONE, font=("Consolas", 10))
        self.manual_inline_text.grid(row=2, column=0, sticky="nsew")
        self._bind_clipboard_text(self.manual_inline_text)
        inline_buttons = tk.Frame(manual_card, bg=StyleManager.BG_CARD)
        inline_buttons.grid(row=3, column=0, sticky="e", pady=(10, 0))
        SoftButton(inline_buttons, text="Очистить", style="Ghost.TButton", command=lambda: self.manual_inline_text.delete("1.0", tk.END)).pack(side=tk.LEFT)
        SoftButton(inline_buttons, text="Загрузить из буфера", style="Secondary.TButton", command=self._paste_manual_clipboard).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(inline_buttons, text="Загрузить список", style="Primary.TButton", command=self._apply_manual_inline_targets).pack(side=tk.LEFT, padx=(8, 0))

        summary = StyleManager.card_frame(mid_import, padx=14, pady=14)
        summary.grid(row=0, column=2, sticky="nsew")
        summary.configure(width=260)
        summary.grid_propagate(False)
        tk.Label(summary, text="Итоги импорта", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).pack(anchor="w")
        self._import_summary_label = tk.Label(
            summary,
            text="Строк: —\nНовых: —\nОбновлений: —\nДубликатов: —\nОшибок: —",
            bg=StyleManager.BG_CARD,
            fg=StyleManager.TEXT_SECONDARY,
            font=StyleManager.FONT_SMALL,
            justify=tk.LEFT,
            anchor="w",
        )
        self._import_summary_label.pack(anchor="w", pady=(12, 12))
        SoftButton(summary, text="Импортировать данные", style="Primary.TButton", command=self.import_from_csv).pack(fill=tk.X)
        self._import_skip_var = tk.BooleanVar(value=True)
        from ui.components import ToggleCheckbox

        ToggleCheckbox(summary, "Пропустить строки с ошибками", self._import_skip_var, bg=StyleManager.BG_CARD).pack(anchor="w", pady=(10, 0))

        preview = StyleManager.card_frame(import_page, padx=12, pady=12)
        preview.grid(row=2, column=0, sticky="nsew")
        preview.rowconfigure(1, weight=1)
        preview.columnconfigure(0, weight=1)
        tk.Label(preview, text="Предпросмотр данных", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, sticky="w", pady=(0, 8))
        self._import_preview = ttk.Treeview(preview, columns=("browser", "uuid", "status", "action", "details"), show="headings", height=8)
        for key, title, width in (("browser", "Браузер", 90), ("uuid", "Profile ID", 200), ("status", "Статус", 140), ("action", "Действие", 120), ("details", "Причина / Детали", 240)):
            self._import_preview.heading(key, text=title)
            self._import_preview.column(key, width=width, anchor="w")
        self._import_preview.grid(row=1, column=0, sticky="nsew")

        # ── Logs ────────────────────────────────────────────────────
        logs_page = ttk.Frame(self.page_host, style="Root.TFrame")
        logs_page.grid(row=0, column=0, sticky="nsew")
        logs_page.rowconfigure(1, weight=1)
        logs_page.columnconfigure(0, weight=1)
        self._pages["logs"] = logs_page

        log_filters = StyleManager.card_frame(logs_page, padx=12, pady=8)
        log_filters.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._log_level_var = tk.StringVar(value="Все уровни")
        ttk.Combobox(log_filters, textvariable=self._log_level_var, values=["Все уровни", "INFO", "SUCCESS", "WARN", "ERROR"], state="readonly", width=14).pack(side=tk.LEFT)
        self._log_search_var = tk.StringVar()
        search_entry = StyleManager.entry_widget(log_filters, textvariable=self._log_search_var, width=40)
        search_entry.pack(side=tk.LEFT, padx=(10, 0), ipady=4)
        self._log_level_var.trace_add("write", lambda *_: self._apply_log_filters())
        self._log_search_var.trace_add("write", lambda *_: self._apply_log_filters())
        search_entry.bind("<Return>", lambda _e: self._apply_log_filters())
        SoftButton(log_filters, text="Обновить", style="Secondary.TButton", command=self._refresh_logs_page).pack(side=tk.RIGHT)
        SoftButton(log_filters, text="Копировать", style="Ghost.TButton", command=self._copy_log_viewer).pack(side=tk.RIGHT, padx=(0, 8))
        SoftButton(log_filters, text="Очистить", style="Danger.TButton", command=lambda: self._clear_log_viewer()).pack(side=tk.RIGHT, padx=(0, 8))

        logs_split = ttk.PanedWindow(logs_page, orient=tk.HORIZONTAL)
        logs_split.grid(row=1, column=0, sticky="nsew")
        logs_left = StyleManager.card_frame(logs_split, padx=12, pady=12)
        logs_right = StyleManager.card_frame(logs_split, padx=12, pady=12)
        logs_split.add(StyleManager.card_shell(logs_left), weight=2)
        logs_split.add(StyleManager.card_shell(logs_right), weight=5)
        logs_left.rowconfigure(1, weight=1)
        logs_left.columnconfigure(0, weight=1)
        tk.Label(logs_left, text="Сессии логов", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE).grid(row=0, column=0, sticky="w", pady=(0, 8))
        self._logs_tree = ttk.Treeview(logs_left, columns=("modified", "size"), show="tree headings")
        self._logs_tree.heading("#0", text="Запуск")
        self._logs_tree.heading("modified", text="Время")
        self._logs_tree.heading("size", text="Строк / размер")
        self._logs_tree.column("#0", width=200, anchor="w")
        self._logs_tree.column("modified", width=130, anchor="w")
        self._logs_tree.column("size", width=100, anchor="e")
        ybar = ttk.Scrollbar(logs_left, orient=tk.VERTICAL, style="Dark.Vertical.TScrollbar", command=self._logs_tree.yview)
        self._logs_tree.configure(yscrollcommand=ybar.set)
        self._logs_tree.grid(row=1, column=0, sticky="nsew")
        ybar.grid(row=1, column=1, sticky="ns")
        self._logs_tree.bind("<<TreeviewSelect>>", lambda _e: self._show_selected_log_file())
        logs_right.rowconfigure(3, weight=1)
        logs_right.columnconfigure(0, weight=1)

        self._log_summary = StyleManager.card_frame(logs_right, padx=12, pady=12, elevated=True)
        self._log_summary.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._log_run_title = tk.Label(self._log_summary, text="Выберите сессию", bg=StyleManager.BG_CARD_ELEVATED, fg=StyleManager.TEXT, font=StyleManager.FONT_CARD_TITLE, anchor="w")
        self._log_run_title.pack(fill=tk.X)
        self._log_run_meta = tk.Label(self._log_summary, text="Журналы запусков появятся после автоматизации или проверки.", bg=StyleManager.BG_CARD_ELEVATED, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_SMALL, anchor="w", justify=tk.LEFT, wraplength=520)
        self._log_run_meta.pack(fill=tk.X, pady=(6, 0))
        self._log_summary_stats = tk.Frame(self._log_summary, bg=StyleManager.BG_CARD_ELEVATED)
        self._log_summary_stats.pack(fill=tk.X, pady=(10, 0))
        self._log_stat_labels: dict[str, tk.Label] = {}
        for key, title in (("lines", "Строк"), ("errors", "Errors"), ("warnings", "Warnings"), ("size", "Размер")):
            cell = tk.Frame(self._log_summary_stats, bg=StyleManager.BG_SURFACE, padx=10, pady=8)
            cell.pack(side=tk.LEFT, padx=(0, 8))
            tk.Label(cell, text=title, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY).pack(anchor="w")
            value = tk.Label(cell, text="—", bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT, font=("Segoe UI", 12, "bold"))
            value.pack(anchor="w")
            self._log_stat_labels[key] = value

        tk.Label(logs_right, text="Просмотр журнала", bg=StyleManager.BG_CARD, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY, anchor="w").grid(row=1, column=0, sticky="w")
        self._log_viewer_text = StyleManager.text_widget(logs_right, wrap=tk.NONE, font=StyleManager.FONT_MONO)
        self._log_viewer_text.grid(row=3, column=0, sticky="nsew", pady=(6, 0))
        self._log_viewer_text.configure(state="disabled")
        for tag, color in (("INFO", "#6B8FA3"), ("SUCCESS", StyleManager.ACCENT_EMERALD), ("WARN", StyleManager.ACCENT_AMBER), ("ERROR", StyleManager.ACCENT_RED)):
            self._log_viewer_text.tag_configure(tag, foreground=color)

        # ── Settings ────────────────────────────────────────────────
        settings_page = ttk.Frame(self.page_host, style="Root.TFrame")
        settings_page.grid(row=0, column=0, sticky="nsew")
        settings_page.rowconfigure(1, weight=1)
        settings_page.columnconfigure(0, weight=1)
        self._pages["settings"] = settings_page
        from ui.components import SegmentedTabBar

        self._settings_tab_var = tk.StringVar(value="CRM")
        settings_tabs = SegmentedTabBar(settings_page, on_change=self._switch_settings_tab, bg=StyleManager.BG_ROOT)
        settings_tabs.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        for name in ("CRM", "Octo Browser", "Dolphin Anty", "Google Play automation", "Telegram", "Интерфейс", "Файлы и папки", "Уведомления", "Дополнительно"):
            settings_tabs.add(name, name)
        self._settings_tab_bar = settings_tabs
        settings_body = ttk.Frame(settings_page, style="Root.TFrame")
        settings_body.grid(row=1, column=0, sticky="nsew")
        settings_body.columnconfigure(0, weight=1)
        self._settings_body = settings_body

        self._statusbar = StatusBar(content, self._icons, self)
        self._statusbar.grid(row=2, column=0, sticky="ew", pady=(6, 6))
        content.rowconfigure(2, weight=0)

        # legacy alias buttons used by set_busy
        self.statistics_button = SoftButton(self)
        self.open_octo_button = SoftButton(self)
        self.automation_button = SoftButton(self)
        self.import_button = self._topbar.load_button
        self.export_button = SoftButton(self)
        self.clear_button = SoftButton(self)

        self.input_text = tk.Text(self)
        self._fill_manual_inline_example()
        # Defer heavy logs/settings scan until the tab is opened the first time.
        try:
            from services.ui_prefs import load_ui_prefs

            start_page = str(load_ui_prefs().get("default_page") or "dashboard")
        except Exception:
            start_page = "dashboard"
        if start_page not in self._pages:
            start_page = "dashboard"
        self._activate_nav(start_page)
        self._update_stat_cards()
        self._update_status_bar_metrics()
        try:
            from ui.clipboard import bind_widget_tree

            bind_widget_tree(self)
        except Exception:
            pass

    def _wire_crm_sync_controls(self) -> None:
        sidebar = getattr(self, "_sidebar", None)
        if sidebar is None:
            return
        refresh = getattr(sidebar, "_crm_refresh", None)
        if refresh is None:
            return

        def on_refresh(_event=None) -> None:
            self.start_background_crm_sync(force=True, reason="sidebar")

        refresh.bind("<Button-1>", on_refresh)
        refresh.configure(cursor="hand2")

    def _schedule_crm_sync(self, *, initial: bool = False) -> None:
        if self._sync_job is not None:
            try:
                self.after_cancel(self._sync_job)
            except Exception:
                pass
            self._sync_job = None
        try:
            from services.ui_prefs import load_ui_prefs

            prefs = load_ui_prefs()
        except Exception:
            return
        if not bool(prefs.get("sync_auto")):
            self._update_crm_sidebar_status(idle=True)
            return
        try:
            interval_min = max(5, int(prefs.get("sync_interval_min") or 30))
        except (TypeError, ValueError):
            interval_min = 30
        delay_ms = 5_000 if initial else interval_min * 60_000
        self._sync_job = self.after(delay_ms, self._crm_sync_tick)

    def _crm_sync_tick(self) -> None:
        self._sync_job = None
        self.start_background_crm_sync(reason="timer")
        self._schedule_crm_sync(initial=False)

    def start_background_crm_sync(self, *, force: bool = False, reason: str = "manual") -> None:
        """Quiet CRM refresh: does not clear the list or take the busy lock."""
        if self._sync_in_flight:
            if force:
                ToastNotification.show(self, "Синхронизация CRM уже выполняется", kind="info")
            return
        if self._is_busy:
            if force:
                ToastNotification.show(self, "Дождитесь окончания текущей операции", kind="warning")
            return
        self._sync_in_flight = True
        self._sync_generation += 1
        generation = self._sync_generation
        self._update_crm_sidebar_status(syncing=True)
        if reason in {"manual", "settings", "sidebar"}:
            self.status_label.configure(text="Фоновая синхронизация CRM...")
        threading.Thread(target=self._background_sync_worker, args=(generation,), daemon=True).start()
        self.after(100, self._poll_queue)

    def _background_sync_worker(self, generation: int) -> None:
        try:
            targets = load_consoles_from_site()
            self._queue.put(("sync_done", (generation, targets)))
        except Exception as error:
            self._queue.put(("sync_error", (generation, str(error))))

    def _merge_crm_targets(self, remote: list[CheckTarget]) -> tuple[list[CheckTarget], dict[str, int]]:
        from services.ui_prefs import load_ui_prefs

        prefs = load_ui_prefs()
        sync_statuses = bool(prefs.get("sync_statuses", True))
        cleanup = bool(prefs.get("sync_cleanup_stale"))
        policy = str(prefs.get("sync_conflict_policy") or "crm_wins")

        local_by_id = {t.console_id: t for t in self._targets if t.console_id}
        remote_ids = {t.console_id for t in remote if t.console_id}
        merged: list[CheckTarget] = []
        stats = {"added": 0, "updated": 0, "kept": 0, "removed": 0}

        for remote_target in remote:
            local = local_by_id.get(remote_target.console_id)
            if local is None:
                merged.append(remote_target)
                stats["added"] += 1
                continue

            updated = CheckTarget(
                url=local.url,
                profile=local.profile,
                console_id=local.console_id,
                upload_status=local.upload_status,
                uuid=local.uuid,
                octo_status=local.octo_status,
                uploaded_at=local.uploaded_at,
                moderation_sent_at=local.moderation_sent_at,
                last_checked_at=local.last_checked_at,
                check_status=getattr(local, "check_status", "") or "",
                check_error=getattr(local, "check_error", "") or "",
                browser_type=getattr(local, "browser_type", BROWSER_OCTO) or BROWSER_OCTO,
                password=getattr(local, "password", "") or "",
                two_fa=getattr(local, "two_fa", "") or "",
                developer_id=getattr(local, "developer_id", "") or "",
                login_email=getattr(local, "login_email", "") or "",
            )
            if sync_statuses:
                if policy == "local_wins":
                    if not updated.upload_status:
                        updated.upload_status = remote_target.upload_status
                    if not updated.uploaded_at:
                        updated.uploaded_at = remote_target.uploaded_at
                    if not updated.moderation_sent_at:
                        updated.moderation_sent_at = remote_target.moderation_sent_at
                    if (not updated.url) and remote_target.url:
                        updated.url = remote_target.url
                    if (not updated.profile) and remote_target.profile:
                        updated.profile = remote_target.profile
                else:
                    updated.url = remote_target.url or updated.url
                    updated.profile = remote_target.profile or updated.profile
                    updated.upload_status = remote_target.upload_status or updated.upload_status
                    updated.uploaded_at = remote_target.uploaded_at or updated.uploaded_at
                    updated.moderation_sent_at = remote_target.moderation_sent_at or updated.moderation_sent_at
            if remote_target.uuid and remote_target.uuid != "—":
                if policy != "local_wins" or not updated.uuid or updated.uuid == "—":
                    updated.uuid = remote_target.uuid
            remote_browser = normalize_browser_type(getattr(remote_target, "browser_type", ""))
            if remote_browser:
                if policy != "local_wins" or not getattr(updated, "browser_type", ""):
                    updated.browser_type = remote_browser
            if policy != "local_wins":
                if getattr(remote_target, "password", ""):
                    updated.password = remote_target.password
                if getattr(remote_target, "two_fa", ""):
                    updated.two_fa = remote_target.two_fa
                if getattr(remote_target, "developer_id", ""):
                    updated.developer_id = remote_target.developer_id
                if getattr(remote_target, "login_email", ""):
                    updated.login_email = remote_target.login_email
            else:
                if not updated.password and getattr(remote_target, "password", ""):
                    updated.password = remote_target.password
                if not updated.two_fa and getattr(remote_target, "two_fa", ""):
                    updated.two_fa = remote_target.two_fa
                if not updated.developer_id and getattr(remote_target, "developer_id", ""):
                    updated.developer_id = remote_target.developer_id
                if not updated.login_email and getattr(remote_target, "login_email", ""):
                    updated.login_email = remote_target.login_email
            if not updated.developer_id:
                updated.developer_id = parse_play_developer_id(updated.url)
            merged.append(updated)
            stats["updated"] += 1

        if cleanup:
            for local in self._targets:
                if not local.console_id or local.console_id in remote_ids:
                    continue
                if str(local.console_id).startswith("manual-") or local.upload_status == "Ручной ввод":
                    merged.append(local)
                    stats["kept"] += 1
                else:
                    stats["removed"] += 1
        else:
            for local in self._targets:
                if local.console_id and local.console_id not in remote_ids:
                    merged.append(local)
                    stats["kept"] += 1

        return merged, stats

    def _update_crm_sidebar_status(self, *, syncing: bool = False, idle: bool = False, error: str = "") -> None:
        sidebar = getattr(self, "_sidebar", None)
        if sidebar is None:
            return
        if syncing:
            sidebar.crm_label.configure(text="CRM синхронизация…", fg=StyleManager.ACCENT_AMBER)
            return
        if error:
            sidebar.crm_label.configure(text="CRM ошибка синхронизации", fg=StyleManager.ACCENT_RED)
            sidebar.crm_time.configure(text=error[:48])
            return
        if idle and not self._last_crm_sync_at:
            sidebar.crm_label.configure(text="CRM ожидает синхронизации", fg=StyleManager.TEXT)
            return
        sidebar.crm_label.configure(text="CRM синхронизирован", fg=StyleManager.TEXT)
        if self._last_crm_sync_at:
            sidebar.crm_time.configure(text=self._last_crm_sync_at)

    def _fill_manual_inline_example(self) -> None:
        if self.manual_inline_text.get("1.0", tk.END).strip():
            return
        self.manual_inline_text.insert(
            "1.0",
            "# Форматы:\n"
            "# UUID\n"
            "7e62a7a98c154b57ae170485ef46056e\n\n"
            "# ссылка профиль UUID\n"
            "# https://play.google.com/console/u/0/developers/123/app/456  UK_01.01.2026.01  7e62a7a98c154b57ae170485ef46056e\n",
        )

    def _apply_manual_inline_targets(self) -> None:
        raw_text = self.manual_inline_text.get("1.0", tk.END)
        try:
            targets = load_manual_targets(raw_text, load_config())
        except (ValueError, RuntimeError) as error:
            messagebox.showerror("Ручная загрузка", str(error), parent=self)
            return
        self._targets = targets
        self._last_import_summary = {
            "rows": len(targets),
            "new": len(targets),
            "updates": 0,
            "duplicates": 0,
            "errors": 0,
        }
        self._fill_consoles(targets)
        self.result_panel.set_data([])
        self.status_label.configure(text="Готово")
        self.quick_stat_label.configure(text=f"Загружено вручную: {len(targets)}")
        append_import_event(source="ручная загрузка", rows=len(targets), new=len(targets), note="Ручной ввод")
        ToastNotification.show(self, f"Загружено вручную: {len(targets)}", kind="success")
        self._activate_nav("dashboard")

    def _show_statistics_dataset(self, dataset, source_text: str) -> None:
        self._statistics_dataset = dataset
        if self._statistics_panel is None:
            self._statistics_panel = UploadStatisticsPanel(
                self._pages["statistics"],
                dataset.dashboard,
                source_text=source_text,
                on_reload=self._reload_efficiency_statistics,
                on_open_report=self.open_stats_report_dialog,
            )
            self._statistics_panel.grid(row=0, column=0, sticky="nsew")
        else:
            self._statistics_panel.set_dashboard(dataset.dashboard, source_text=source_text)
        if self._statistics_empty is not None and self._statistics_empty.winfo_exists():
            self._statistics_empty.grid_remove()
        self._update_status_bar_metrics()
        self._activate_nav("statistics")

    def _reload_efficiency_statistics(self, date_from: str, date_until: str, granularity: str) -> None:
        self.start_load_statistics(
            activate=True,
            date_from=date_from,
            date_until=date_until,
            granularity=granularity,
        )

    def open_stats_report_dialog(self) -> None:
        from services.efficiency import EfficiencyDashboard
        from services.stats_report import geo_from_profile_name
        from ui.pages.stats_report_dialog import StatsReportDialog

        def fetch_dashboard(start, end):
            dataset = load_upload_statistics_from_site(
                date_from=start,
                date_until=end,
                granularity="day",
            )
            raw = dataset.dashboard
            dashboard = EfficiencyDashboard.from_dict(raw) if isinstance(raw, dict) else raw
            # Keep main statistics panel in sync when report loads a period.
            try:
                self.after(
                    0,
                    lambda: self._show_statistics_dataset(
                        dataset,
                        f"CRM efficiency-dashboard · отчёт {start.strftime('%d.%m.%Y')}–{end.strftime('%d.%m.%Y')}",
                    ),
                )
            except Exception:
                pass
            return dashboard

        def get_geo_counts(start, end):
            # Best-effort GEO from currently loaded consoles with ban status.
            # Efficiency dashboard itself does not expose GEO.
            from collections import Counter

            counter: Counter[str] = Counter()
            for target in getattr(self, "_targets", []) or []:
                status = str(getattr(target, "upload_status", "") or "").casefold()
                if "бан" not in status and "ban" not in status:
                    continue
                geo = geo_from_profile_name(str(getattr(target, "profile", "") or ""))
                if geo:
                    counter[geo] += 1
            return dict(counter)

        initial = None
        dataset = getattr(self, "_statistics_dataset", None)
        if dataset is not None and dataset.dashboard:
            raw = dataset.dashboard
            initial = EfficiencyDashboard.from_dict(raw) if isinstance(raw, dict) else raw

        StatsReportDialog(
            self,
            fetch_dashboard=fetch_dashboard,
            get_geo_counts=get_geo_counts,
            initial_dashboard=initial,
        )

    def _refresh_logs_page(self) -> None:
        if self._logs_tree is None:
            return
        from services.logs_util import list_log_sessions

        self._logs_tree.delete(*self._logs_tree.get_children())
        for session in list_log_sessions("logs", limit=40):
            size_label = f"~{session.line_estimate} / {session.size/1024:.1f} КБ"
            self._logs_tree.insert(
                "",
                tk.END,
                text=session.rel,
                values=(session.modified.strftime("%d.%m.%Y %H:%M"), size_label),
            )
        if self._logs_tree.get_children():
            first = self._logs_tree.get_children()[0]
            self._logs_tree.selection_set(first)
            self._show_selected_log_file()

    def _show_selected_log_file(self) -> None:
        if self._logs_tree is None or self._log_viewer_text is None:
            return
        selection = self._logs_tree.selection()
        if not selection:
            return
        from services.logs_util import read_log_tail

        rel = self._logs_tree.item(selection[0], "text")
        path = Path("logs") / rel
        content = read_log_tail(path)
        self._log_raw_content = content
        lines = content.splitlines()
        errors = sum(1 for line in lines if "ERROR" in line.upper())
        warnings = sum(1 for line in lines if "WARN" in line.upper())
        if hasattr(self, "_log_run_title"):
            self._log_run_title.configure(text=f"Run · {rel}")
        if hasattr(self, "_log_run_meta"):
            if path.exists():
                stat = path.stat()
                shown = len(lines)
                self._log_run_meta.configure(
                    text=f"Начало: {datetime.fromtimestamp(stat.st_mtime).strftime('%d.%m.%Y %H:%M:%S')}  ·  файл {rel}"
                )
                if hasattr(self, "_log_stat_labels"):
                    self._log_stat_labels["lines"].configure(text=str(shown))
                    self._log_stat_labels["errors"].configure(text=str(errors), fg=StyleManager.ACCENT_RED if errors else StyleManager.TEXT)
                    self._log_stat_labels["warnings"].configure(text=str(warnings), fg=StyleManager.ACCENT_AMBER if warnings else StyleManager.TEXT)
                    self._log_stat_labels["size"].configure(text=f"{stat.st_size/1024:.1f} КБ")
            else:
                self._log_run_meta.configure(text="")
        self._apply_log_filters()

    def _apply_log_filters(self) -> None:
        if self._log_viewer_text is None:
            return
        content = getattr(self, "_log_raw_content", "") or ""
        level = getattr(self, "_log_level_var", tk.StringVar(value="Все уровни")).get()
        query = getattr(self, "_log_search_var", tk.StringVar()).get().strip().casefold()
        self._log_viewer_text.configure(state="normal")
        self._log_viewer_text.delete("1.0", tk.END)
        for line in content.splitlines(True):
            upper = line.upper()
            if level != "Все уровни" and level not in upper:
                continue
            if query and query not in line.casefold():
                continue
            tag = None
            for name in ("ERROR", "WARN", "SUCCESS", "INFO"):
                if name in upper:
                    tag = name
                    break
            if tag:
                self._log_viewer_text.insert(tk.END, line, tag)
            else:
                self._log_viewer_text.insert(tk.END, line)
        self._log_viewer_text.configure(state="disabled")

    def _render_settings_page(self) -> None:
        body = getattr(self, "_settings_body", None)
        if body is None:
            return
        from ui.pages.settings_page import SettingsController

        if self._settings_controller is None:
            self._settings_controller = SettingsController(self)
        tab = getattr(self, "_settings_tab_var", tk.StringVar(value="CRM")).get()
        self._settings_controller.render(body, tab)
        try:
            from ui.clipboard import bind_widget_tree

            bind_widget_tree(body)
        except Exception:
            pass

    def _activate_nav(self, key: str) -> None:
        page_key = key if key in self._pages else "dashboard"
        if key == self._current_nav and page_key in self._pages:
            # Already on this page — avoid expensive chrome/redraw work.
            if key == "automation" and not self._automation_initialized:
                self.open_automation_window()
            return

        page = self._pages.get(page_key)
        if page is not None:
            page.tkraise()
        titles = {
            "dashboard": ("Дашборд", "Мониторинг консолей Google Play и статусов публикаций"),
            "consoles": ("Консоли", "Управление консолями Google Play и их статусами"),
            "farm": ("Фарм", "Registration consoles — запуск профилей с онбординг-расширением"),
            "statistics": ("Статистика", "CRM-аналитика загрузок, модерации и публикаций"),
            "automation": ("Автоматизация", "Запуск и настройка Google Play automation"),
            "report": ("Отчёт", "Ежедневный отчёт и отправка в Telegram от вашего аккаунта"),
            "import": ("Импорт/экспорт", "Импортируйте или экспортируйте данные консолей и профилей"),
            "logs": ("Логи", "Просмотр и анализ журналов работы системы и задач"),
            "settings": ("Настройки", "CRM, Octo Browser, Telegram, автоматизация и интерфейс"),
        }
        title, subtitle = titles.get(key, titles.get(page_key, ("Google Play Automation Suite", "")))
        self.page_title.configure(text=title)
        self.page_subtitle.configure(text=subtitle)
        self._current_nav = key
        if hasattr(self, "_sidebar"):
            self._sidebar.set_active(key)
        if hasattr(self, "_topbar"):
            self._topbar.set_context(key)
        if key == "logs":
            # Refresh at most once every 15s unless tree is empty.
            now = datetime.now().timestamp()
            if not self._logs_tree.get_children() or now - getattr(self, "_logs_loaded_at", 0) > 15:
                self._refresh_logs_page()
                self._logs_loaded_at = now
        elif key == "report":
            page = getattr(self, "_report_page", None)
            if page is not None:
                try:
                    page.reload_from_storage()
                except Exception:
                    pass
        elif key == "settings":
            if not getattr(self, "_settings_rendered", False):
                self._render_settings_page()
                self._settings_rendered = True

    def _handle_nav(self, key: str) -> None:
        if key == "statistics":
            self._activate_nav("statistics")
            # Load CRM stats only when there is no cached dataset yet.
            if self._statistics_dataset is None and not self._is_busy:
                self.start_load_statistics(activate=False)
            return
        if key == "automation":
            self.open_automation_window()
            return
        if key == "logs":
            self._open_logs_viewer()
            return
        if key == "settings":
            self._open_settings_dialog()
            return
        self._activate_nav(key)

    def _stop_detail_totp_refresh(self) -> None:
        job = getattr(self, "_detail_totp_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._detail_totp_job = None

    def _current_totp_code(self) -> str:
        secrets = getattr(self, "_detail_secrets", {}) or {}
        secret = str(secrets.get("two_fa_secret") or "").strip()
        if not secret:
            return ""
        try:
            from services.totp import try_generate_totp

            result = try_generate_totp(secret)
        except Exception:
            return ""
        if result is None:
            return ""
        code, _valid_for = result
        secrets["two_fa"] = code
        return code

    def _refresh_detail_totp_code(self) -> None:
        """Show live Google Authenticator code (not the raw 2FA secret)."""
        secrets = getattr(self, "_detail_secrets", {}) or {}
        secret = str(secrets.get("two_fa_secret") or "").strip()
        fields = getattr(self, "_detail_field_vars", {})
        label = fields.get("two_fa")
        if not secret:
            secrets["two_fa"] = ""
            if label is not None:
                label.configure(text="—", fg=StyleManager.TEXT_SECONDARY)
            return
        try:
            from services.totp import try_generate_totp

            result = try_generate_totp(secret)
        except Exception:
            result = None
        if result is None:
            secrets["two_fa"] = ""
            if label is not None:
                label.configure(text="секрет битый", fg=StyleManager.ACCENT_RED)
            return
        code, valid_for = result
        secrets["two_fa"] = code
        if label is not None:
            label.configure(
                text=f"{code} · {valid_for}s",
                fg=StyleManager.ACCENT_EMERALD if valid_for > 5 else StyleManager.ACCENT_AMBER,
            )
        self._stop_detail_totp_refresh()
        self._detail_totp_job = self.after(1000, self._refresh_detail_totp_code)

    def _copy_detail_field(self, field: str) -> None:
        secrets = getattr(self, "_detail_secrets", {}) or {}
        if field == "two_fa":
            value = self._current_totp_code()
        else:
            value = str(secrets.get(field) or "").strip()
        if not value or value == "—":
            ToastNotification.show(self, "Нечего копировать", kind="warning")
            return
        labels = {
            "profile": "Профиль",
            "uuid": "Profile ID",
            "password": "Пароль",
            "two_fa": "2FA код",
            "developer_id": "Developer ID",
        }
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
            ToastNotification.show(self, f"{labels.get(field, field)} скопирован", kind="success")
        except Exception:
            ToastNotification.show(self, "Не удалось скопировать", kind="error")

    def _copy_detail_uuid(self) -> None:
        self._copy_detail_field("uuid")

    def _copy_detail_secrets_bundle(self) -> None:
        secrets = getattr(self, "_detail_secrets", {}) or {}
        totp_code = self._current_totp_code()
        parts = []
        uuid = str(secrets.get("uuid") or "").strip()
        password = str(secrets.get("password") or "").strip()
        if uuid and uuid != "—":
            parts.append(f"UUID: {uuid}")
        if totp_code:
            parts.append(f"2FA: {totp_code}")
        if password and password != "—":
            parts.append(f"Password: {password}")
        if not parts:
            ToastNotification.show(self, "Нет UUID / 2FA / пароля для копирования", kind="warning")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(parts))
            ToastNotification.show(self, "UUID · 2FA · пароль скопированы", kind="success")
        except Exception:
            ToastNotification.show(self, "Не удалось скопировать", kind="error")

    @staticmethod
    def _mask_secret(value: str, *, keep: int = 4) -> str:
        text = str(value or "").strip()
        if not text or text == "—":
            return "—"
        if len(text) <= keep:
            return "•" * len(text)
        return f"{'•' * max(4, len(text) - keep)}{text[-keep:]}"

    def _on_console_row_selected(self, row: dict | None) -> None:
        if not hasattr(self, "_detail_title"):
            return
        from ui.components import status_kind_from_text

        def clear_tags() -> None:
            if hasattr(self, "_detail_tags"):
                for child in self._detail_tags.winfo_children():
                    child.destroy()

        self._stop_detail_totp_refresh()

        if row is None:
            if hasattr(self, "_detail_content"):
                self._detail_content.pack_forget()
            if hasattr(self, "_detail_empty"):
                self._detail_empty.pack(fill=tk.BOTH, expand=True)
            self._detail_uuid_full = ""
            self._detail_secrets = {
                "profile": "",
                "uuid": "",
                "password": "",
                "two_fa": "",
                "two_fa_secret": "",
                "developer_id": "",
            }
            return

        if hasattr(self, "_detail_empty"):
            self._detail_empty.pack_forget()
        if hasattr(self, "_detail_content") and not self._detail_content.winfo_ismapped():
            self._detail_content.pack(fill=tk.BOTH, expand=True)

        profile = str(row.get("profile") or "—")
        status = str(row.get("upload_status") or "—")
        uuid = str(row.get("uuid") or "—")
        password = str(row.get("password") or "")
        two_fa_secret = str(row.get("two_fa") or "")
        developer_id = str(row.get("developer_id") or "") or parse_play_developer_id(str(row.get("url") or ""))
        self._detail_uuid_full = uuid
        self._detail_secrets = {
            "profile": "" if profile == "—" else profile,
            "uuid": "" if uuid == "—" else uuid,
            "password": password,
            "two_fa": "",
            "two_fa_secret": two_fa_secret,
            "developer_id": developer_id,
        }
        kind = status_kind_from_text(status)
        self._detail_title.configure(text=profile)
        if hasattr(self, "_detail_badge"):
            self._detail_badge.set_text(status, kind)
        self._detail_status.configure(text="")

        fields = getattr(self, "_detail_field_vars", {})
        if "browser" in fields:
            fields["browser"].configure(text=str(row.get("browser") or "Octo"))
        if "uuid" in fields:
            fields["uuid"].configure(text=uuid if len(uuid) <= 22 else f"{uuid[:10]}…{uuid[-8:]}", fg=StyleManager.TEXT_UUID)
        if "password" in fields:
            fields["password"].configure(
                text=self._mask_secret(password) if password else "—",
                fg=StyleManager.TEXT_SECONDARY,
            )
        if "developer_id" in fields:
            fields["developer_id"].configure(text=developer_id or "—", fg=StyleManager.TEXT_SECONDARY)
        if "octo" in fields:
            fields["octo"].configure(text=str(row.get("octo") or "—"))
        self._refresh_detail_totp_code()

        clear_tags()
        for tag_text, tag_kind in (
            (status, kind),
            (str(row.get("browser") or ""), "muted") if uuid not in {"", "—"} else ("", ""),
        ):
            if not tag_text:
                continue
            chip_bg = {
                "moderation": "#3A2E14",
                "publication": "#241A40",
                "test": "#0F2E2A",
                "ok": "#143328",
                "error": "#3A1A20",
                "ban": "#3A1A20",
                "info": "#14253A",
                "muted": StyleManager.BG_SURFACE,
            }.get(tag_kind, StyleManager.BG_SURFACE)
            chip_fg = {
                "moderation": StyleManager.ACCENT_AMBER,
                "publication": StyleManager.ACCENT_PURPLE,
                "test": StyleManager.ACCENT_TEAL,
                "ok": StyleManager.ACCENT_EMERALD,
                "error": StyleManager.ACCENT_RED,
                "ban": StyleManager.ACCENT_RED,
                "info": StyleManager.ACCENT_BLUE,
                "muted": StyleManager.TEXT_MUTED,
            }.get(tag_kind, StyleManager.TEXT_MUTED)
            tk.Label(self._detail_tags, text=tag_text, bg=chip_bg, fg=chip_fg, font=("Segoe UI", 8, "bold"), padx=8, pady=3).pack(side=tk.LEFT, padx=(0, 6), pady=2)

        activity_lines = []
        check_status = str(row.get("check_status") or "").strip()
        check_error = str(row.get("check_error") or "").strip()
        if check_status or (row.get("last_checked_at") and row.get("last_checked_at") not in {"", "—"}):
            stamp = row.get("last_checked_at") or "—"
            label = check_status or "проверена"
            activity_lines.append(f"Проверка · {label} · {stamp}")
        if check_error and check_error not in {"—"}:
            activity_lines.append(f"Ошибка · {check_error}")
        if row.get("moderation_sent_at") and row.get("moderation_sent_at") not in {"", "—"}:
            activity_lines.append(f"Модерация · {row.get('moderation_sent_at')}")
        if row.get("octo"):
            activity_lines.append(f"Octo · {row.get('octo')}")
        if hasattr(self, "_detail_activity"):
            self._detail_activity.configure(text="\n".join(activity_lines) if activity_lines else "Активность отсутствует")
        if hasattr(self, "_detail_body"):
            self._detail_body.configure(text="")
        self._refresh_consoles_bulk_label()

    def _refresh_consoles_bulk_label(self, *_args) -> None:
        if not hasattr(self, "_consoles_selected_label"):
            return
        checked = 0
        total = len(getattr(self, "_targets", []) or [])
        panel = getattr(self, "consoles_page_panel", None)
        if panel is not None:
            try:
                checked = len(panel.get_checked_items())
            except Exception:
                checked = 0
            try:
                total = len(getattr(panel, "_all_items", []) or total)
            except Exception:
                pass
        self._consoles_selected_label.configure(text=f"Выбрано: {checked} · Консолей: {total}")

    def _update_status_bar_metrics(self) -> None:
        if not hasattr(self, "_statusbar"):
            return
        moderation = 0
        for target in self._targets:
            status = (target.upload_status or "").lower()
            if any(x in status for x in ("модер", "review", "draft", "чернов")):
                moderation += 1
        last_check = "—"
        for target in self._targets:
            if target.last_checked_at:
                last_check = target.last_checked_at
                break
        dataset = getattr(self, "_statistics_dataset", None)
        banned = "—"
        stock = "—"
        days7 = "—"
        days30 = "—"
        if dataset is not None:
            try:
                dashboard = getattr(dataset, "dashboard", None) or {}
                totals = dict(dashboard.get("totals") or {})
                banned_count = int(totals.get("upload_banned") or 0)
                stock_count = int(totals.get("warehouse_clean") or 0) + int(totals.get("warehouse_with_app") or 0) + int(
                    totals.get("warehouse_sold") or 0
                )
                if not banned_count:
                    for card in dashboard.get("cards") or []:
                        if str(card.get("key") or "") == "upload":
                            for item in card.get("items") or []:
                                if str(item.get("key") or "") == "banned" or "бан" in str(item.get("label") or "").lower():
                                    banned_count = int(item.get("value") or 0)
                        if str(card.get("key") or "") == "warehouse":
                            stock_count = sum(int(item.get("value") or 0) for item in (card.get("items") or []))
                banned = banned_count
                stock = stock_count
                days7 = "—"
                days30 = "—"
            except Exception:
                pass
        self._statusbar.update_metrics(
            moderation=moderation if self._targets else "—",
            days7=days7,
            days30=days30,
            banned=banned,
            stock=stock,
            last_check=last_check,
        )
        if hasattr(self, "_sidebar") and self._targets:
            self._sidebar.crm_time.configure(text=datetime.now().strftime("%d.%m.%Y %H:%M"))

    def _download_csv_template(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], initialfile="consoles_template.csv")
        if not path:
            return
        with open(path, "w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file, delimiter=";")
            writer.writerow(["Профиль", "UUID", "Браузер", "Статус", "url", "В модерку"])
            writer.writerow(["EXAMPLE_UK_01.01.2026.01", "00000000000000000000000000000000", "octo", "В модерации", "", ""])
            writer.writerow(["DOLF_LV_01.01.2026.01", "123456789", "dolphin", "В модерации", "", ""])
        ToastNotification.show(self, f"Шаблон сохранён: {os.path.basename(path)}", kind="success")

    def _paste_manual_clipboard(self) -> None:
        try:
            value = self.clipboard_get()
        except tk.TclError:
            value = self._read_clipboard()
        if value:
            self.manual_inline_text.delete("1.0", tk.END)
            self.manual_inline_text.insert("1.0", value)

    def _copy_log_viewer(self) -> None:
        if self._log_viewer_text is None:
            return
        content = self._log_viewer_text.get("1.0", tk.END).strip()
        if content:
            self.clipboard_clear()
            self.clipboard_append(content)
            ToastNotification.show(self, "Лог скопирован", kind="success")

    def _clear_log_viewer(self) -> None:
        if self._log_viewer_text is None:
            return
        self._log_viewer_text.configure(state="normal")
        self._log_viewer_text.delete("1.0", tk.END)
        self._log_viewer_text.configure(state="disabled")

    def _switch_settings_tab(self, name: str) -> None:
        if hasattr(self, "_settings_tab_var"):
            if self._settings_tab_var.get() == name and getattr(self, "_settings_rendered", False):
                return
            self._settings_tab_var.set(name)
        if hasattr(self, "_settings_tab_bar"):
            self._settings_tab_bar.select(name, notify=False)
        self._render_settings_page()
        self._settings_rendered = True

    def _save_settings_json(self, file_name: str) -> None:
        """Deprecated: settings are saved via SettingsController form actions."""
        messagebox.showinfo("Настройки", "Используйте кнопку «Сохранить» на вкладке настроек.", parent=self)

    def _open_logs_viewer(self) -> None:
        self._activate_nav("logs")

    def _open_settings_dialog(self) -> None:
        self._activate_nav("settings")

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
        self._refresh_dashboard_panels()
        if hasattr(self, "dashboard_analytics"):
            self.dashboard_analytics.update_from_targets(self._targets, getattr(self, "_last_results", []))
        self._update_status_bar_metrics()

    def _refresh_dashboard_panels(self) -> None:
        attn = getattr(self, "_dash_attention", None)
        recent = getattr(self, "_dash_recent", None)
        if attn is None or recent is None:
            return
        for child in attn.winfo_children():
            child.destroy()
        for child in recent.winfo_children():
            child.destroy()

        from datetime import datetime, timedelta

        from ui.components import EmptyState, status_kind_from_text

        problems: list[tuple[str, str, str]] = []
        now = datetime.now()
        for target in self._targets:
            status = target.upload_status or ""
            kind = status_kind_from_text(status)
            days = "—"
            raw = target.moderation_sent_at or target.uploaded_at or ""
            sent = None
            try:
                if "." in raw[:5]:
                    sent = datetime.strptime(raw[:16], "%d.%m.%Y %H:%M")
                else:
                    sent = datetime.fromisoformat(raw.replace("Z", "")[:19])
                days = str(max(0, (now - sent).days))
            except Exception:
                pass
            if kind in {"error", "ban"}:
                problems.append((target.profile, status or "Ошибка", days))
            elif not (target.uuid and target.uuid not in {"", "—"}):
                problems.append((target.profile, "Нет UUID", days))
            elif sent is not None and (now - sent) > timedelta(days=7) and kind in {"moderation", "publication", "unchecked", "muted"}:
                problems.append((target.profile, "Без финального статуса >7 дн.", days))
            if len(problems) >= 6:
                break

        if not problems:
            EmptyState(
                attn,
                title="Проблем нет",
                description="Консоли в рабочем состоянии. Список появится при ошибках или зависших проверках.",
                icon="check",
                icons=self._icons,
                bg=StyleManager.BG_CARD,
            ).pack(fill=tk.BOTH, expand=True)
        else:
            for profile, issue, days in problems:
                row = tk.Frame(attn, bg=StyleManager.BG_SURFACE, padx=8, pady=6)
                row.pack(fill=tk.X, pady=2)
                tk.Label(row, text=profile, bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT, font=StyleManager.FONT_SMALL, anchor="w").pack(side=tk.LEFT)
                tk.Label(row, text=issue, bg=StyleManager.BG_SURFACE, fg=StyleManager.ACCENT_AMBER, font=StyleManager.FONT_TINY).pack(side=tk.LEFT, padx=(8, 0))
                tk.Label(row, text=f"{days} дн.", bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY).pack(side=tk.RIGHT)

        results = list(getattr(self, "_last_results", []) or [])[-8:]
        if not results:
            EmptyState(
                recent,
                title="Проверок пока нет",
                description="Запустите проверку консолей — последние итоги появятся здесь.",
                icon="clock",
                icons=self._icons,
                primary_text="Проверить все",
                primary_command=self.start_check,
                bg=StyleManager.BG_CARD,
            ).pack(fill=tk.BOTH, expand=True)
        else:
            for result in reversed(results):
                row = tk.Frame(recent, bg=StyleManager.BG_SURFACE, padx=8, pady=6)
                row.pack(fill=tk.X, pady=2)
                profile = getattr(result, "profile", None) or getattr(getattr(result, "target", None), "profile", "—")
                status = getattr(result, "status", "—")
                checked = getattr(result, "checked_at", "—")
                error = (getattr(result, "error", "") or "")[:40]
                tk.Label(row, text=str(profile), bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT, font=StyleManager.FONT_SMALL, anchor="w").pack(side=tk.LEFT)
                tk.Label(row, text=str(status), bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_SECONDARY, font=StyleManager.FONT_TINY).pack(side=tk.LEFT, padx=(8, 0))
                tk.Label(row, text=str(checked), bg=StyleManager.BG_SURFACE, fg=StyleManager.TEXT_MUTED, font=StyleManager.FONT_TINY).pack(side=tk.RIGHT)
                if error:
                    tk.Label(row, text=error, bg=StyleManager.BG_SURFACE, fg=StyleManager.ACCENT_RED, font=StyleManager.FONT_TINY).pack(side=tk.RIGHT, padx=(0, 8))

    def _schedule_stat_cards_update(self) -> None:
        if self._stat_cards_job is not None:
            return
        self._stat_cards_job = self.after(400, self._run_stat_cards_update)

    def _run_stat_cards_update(self) -> None:
        self._stat_cards_job = None
        self._update_stat_cards()

    def _copy_result_profile(self, row_data: dict) -> None:
        profile = str(row_data.get("profile") or "").strip()
        if not profile:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(profile)
            ToastNotification.show(self, "Профиль скопирован", kind="success")
        except Exception:
            pass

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
        self._bind_clipboard_text(apps_text, readonly=True)

        ttk.Label(frame, text="Ошибка / детали", style="SectionTitle.TLabel").pack(anchor=tk.W)
        err_text = StyleManager.text_widget(frame, height=6, wrap=tk.WORD)
        err_text.insert("1.0", row_data.get("error", "") + "\n\n" + row_data.get("details", ""))
        err_text.configure(state="disabled")
        err_text.pack(fill=tk.BOTH, expand=True, pady=(4, 10))
        self._bind_clipboard_text(err_text, readonly=True)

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

        SoftButton(btn_frame, text="Копировать всё", style="Secondary.TButton", command=copy_all).pack(side=tk.LEFT)
        if row_data.get("url"):
            SoftButton(btn_frame, text="Открыть ссылку", style="Secondary.TButton", command=lambda: open_external_url(row_data["url"])).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(btn_frame, text="Закрыть", style="Primary.TButton", command=win.destroy).pack(side=tk.RIGHT)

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

    def _write_clipboard(self, text: str, widget: tk.Misc | None = None) -> None:
        value = str(text or "")
        if not value:
            return
        owners: list[tk.Misc] = []
        if widget is not None:
            try:
                owners.append(widget.winfo_toplevel())
            except tk.TclError:
                pass
            owners.append(widget)
        owners.append(self)
        seen: set[int] = set()
        for owner in owners:
            oid = id(owner)
            if oid in seen:
                continue
            seen.add(oid)
            try:
                owner.clipboard_clear()
                owner.clipboard_append(value)
                # Without update Tk on Windows often keeps the clipboard empty for other apps.
                owner.update_idletasks()
            except tk.TclError:
                continue
        if sys.platform == "win32":
            self._write_clipboard_win32(value)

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

    @staticmethod
    def _write_clipboard_win32(text: str) -> None:
        try:
            import ctypes

            CF_UNICODETEXT = 13
            GMEM_MOVEABLE = 0x0002
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            data = (text.replace("\n", "\r\n") + "\0").encode("utf-16-le")
            if not user32.OpenClipboard(None):
                return
            try:
                user32.EmptyClipboard()
                handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not handle:
                    return
                kernel32.GlobalLock.restype = ctypes.c_void_p
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    kernel32.GlobalFree(handle)
                    return
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(handle)
                if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                    kernel32.GlobalFree(handle)
            finally:
                user32.CloseClipboard()
        except OSError:
            return

    @staticmethod
    def _clipboard_control_action(event: tk.Event) -> str | None:
        from ui.clipboard import control_action

        return control_action(event)

    def _bind_clipboard_entry(self, entry: tk.Entry | ttk.Entry, *, readonly: bool = False) -> None:
        from ui.clipboard import bind_entry

        bind_entry(entry, readonly=readonly)

    def _bind_clipboard_text(self, text_widget: tk.Text, *, readonly: bool = False) -> None:
        from ui.clipboard import bind_text

        bind_text(text_widget, readonly=readonly)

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
        # Invalidate quiet sync apply if a full reload starts
        self._sync_generation += 1
        self._sync_in_flight = False

        self.set_busy(True, "Вхожу в CRM и загружаю консоли...")
        self.console_panel.set_data([])
        self.result_panel.set_data([])
        self._targets = []

        threading.Thread(target=self._load_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def start_load_statistics(
        self,
        *,
        activate: bool = True,
        date_from: str | date | None = None,
        date_until: str | date | None = None,
        granularity: str = "day",
    ) -> None:
        if activate:
            self._activate_nav("statistics")
        if self._is_busy:
            return
        self.set_busy(True, "Загружаю дашборд эффективности из CRM...")
        threading.Thread(
            target=self._statistics_worker,
            kwargs={"date_from": date_from, "date_until": date_until, "granularity": granularity},
            daemon=True,
        ).start()
        self.after(100, self._poll_queue)

    def _statistics_worker(
        self,
        date_from: str | date | None = None,
        date_until: str | date | None = None,
        granularity: str = "day",
    ) -> None:
        try:
            dataset = load_upload_statistics_from_site(
                date_from=date_from,
                date_until=date_until,
                granularity=granularity,
            )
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
        SoftButton(buttons, text="Добавить одну консоль", style="Secondary.TButton", command=append_quick_entry).pack(side=tk.LEFT)
        SoftButton(buttons, text="Отмена", style="Secondary.TButton", command=dialog.destroy).pack(side=tk.LEFT, padx=(8, 0))
        SoftButton(buttons, text="Загрузить список", style="Primary.TButton", command=apply_manual_load).pack(side=tk.LEFT, padx=(8, 0))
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
        self.set_busy(True, f"Открываю профиль: 0/{len(selected)}")
        threading.Thread(
            target=self._open_octo_worker,
            args=(selected, config),
            daemon=True,
        ).start()
        self.after(100, lambda: self._poll_queue(total=len(selected), done=0))

    def start_check_launch(self) -> None:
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
        self.set_busy(True, f"Проверяю запуск: 0/{len(selected)}")
        threading.Thread(
            target=self._check_launch_worker,
            args=(selected, config),
            daemon=True,
        ).start()
        self.after(100, lambda: self._poll_queue(total=len(selected), done=0))

    def _selected_detail_target(self) -> CheckTarget | None:
        """Single console currently highlighted in the consoles list (detail panel)."""
        panel = getattr(self, "console_panel", None)
        if panel is None:
            return None
        selected = panel.get_selected_items()
        if not selected:
            return None
        console_id = str(selected[0].get("id") or "").strip()
        if not console_id:
            return None
        return next((t for t in self._targets if str(t.console_id) == console_id), None)

    def start_open_quick_sites(self) -> None:
        """Open privacy-policy + Google Account tabs in an already-running profile only."""
        self._start_open_profile_urls(QUICK_SITE_URLS, title="Открыть сайты")

    def start_open_app_passwords(self) -> None:
        """Open Google App Passwords in the already-running profile."""
        self._start_open_profile_urls((APP_PASSWORDS_URL,), title="Пароли приложений")

    def _start_open_profile_urls(self, urls: tuple[str, ...] | list[str], *, title: str) -> None:
        if self._is_busy:
            return
        target = self._selected_detail_target()
        if target is None:
            messagebox.showinfo(
                title,
                f"Выберите консоль слева, затем нажмите «{title}».\n"
                "Профиль должен быть уже открыт («Открыть профиль»).",
            )
            return
        if not target.uuid or target.uuid == "—":
            messagebox.showerror(title, f"У «{target.profile}» нет Profile ID.")
            return

        config = load_config()
        self.set_busy(True, f"{title} · {target.profile}")
        threading.Thread(
            target=self._open_quick_sites_worker,
            args=(target, config, tuple(urls), title),
            daemon=True,
        ).start()
        self.after(100, self._poll_queue)

    def _targets_for_workflow_action(self) -> list[CheckTarget]:
        """Checked consoles, else currently selected detail console."""
        panel = getattr(self, "console_panel", None)
        if panel is None:
            return []
        checked = panel.get_checked_items()
        if checked:
            ids = {str(item.get("id") or "") for item in checked}
            return [t for t in self._targets if str(t.console_id) in ids]
        target = self._selected_detail_target()
        return [target] if target is not None else []

    def mark_selected_sent_to_test(self) -> None:
        """Local distribution: move consoles out of «В публикацию» into test bucket."""
        from services.console_workflow import STATUS_TEST, mark_sent_to_test

        targets = self._targets_for_workflow_action()
        if not targets:
            messagebox.showinfo(
                "В тестовый",
                "Выберите или отметьте консоли со статусом «В публикацию», затем нажмите «В тестовый».",
            )
            return
        crm_statuses = {str(t.console_id): str(t.upload_status or "") for t in targets if t.console_id}
        changed = mark_sent_to_test([str(t.console_id) for t in targets], crm_statuses=crm_statuses)
        self._fill_consoles(self._targets)
        self._update_stat_cards()
        if changed:
            ToastNotification.show(
                self,
                f"В тестовый: {changed} · статус «{STATUS_TEST}» (только в программе)",
                kind="success",
            )
            # Jump to test filter so publication list stays clean.
            try:
                self.console_panel._set_status_filter("test")
            except Exception:
                pass
        else:
            ToastNotification.show(self, "Уже в статусе «Отправлен в тестовый»", kind="info")

    def clear_selected_test_status(self) -> None:
        """Remove local test override — CRM status shows again."""
        from services.console_workflow import clear_workflow_status

        targets = self._targets_for_workflow_action()
        if not targets:
            messagebox.showinfo("Вернуть из тестового", "Выберите консоли в статусе «Отправлен в тестовый».")
            return
        changed = clear_workflow_status([str(t.console_id) for t in targets])
        self._fill_consoles(self._targets)
        self._update_stat_cards()
        if changed:
            ToastNotification.show(self, f"Возвращено из тестового: {changed}", kind="success")
            try:
                self.console_panel._set_status_filter("publication")
            except Exception:
                pass
        else:
            ToastNotification.show(self, "Локальный тестовый статус не найден", kind="info")

    def _open_quick_sites_worker(
        self,
        target: CheckTarget,
        config: Config,
        urls: tuple[str, ...] | list[str] | None = None,
        title: str = "Открыть сайты",
    ) -> None:
        try:
            provider = normalize_browser_type(
                getattr(target, "browser_type", "") or detect_browser_type(profile=target.profile)
            )
            target.browser_type = provider
            ok, message = open_quick_sites_in_running_profile(
                browser_type=provider,
                profile_id=target.uuid,
                urls=urls or QUICK_SITE_URLS,
                dolphin_local_api=config.dolphin_local_api,
                dolphin_token=config.dolphin_api_token,
                octo_local_api=config.octo_local_api,
            )
            self._queue.put(("quick_sites_done", (ok, message, target.profile, title)))
        except Exception as error:
            self._queue.put(("quick_sites_done", (False, str(error), target.profile, title)))

    def start_open_from_results(self) -> None:
        """Open selected/checked verification-result consoles in Octo or Dolphin."""
        if self._is_busy:
            return

        panel = getattr(self, "result_panel", None)
        if panel is None:
            return

        checked = panel.get_checked_items()
        rows = checked or panel.get_selected_items()
        if not rows:
            messagebox.showinfo(
                "Открыть профиль",
                "Выделите или отметьте консоли в результатах проверки.",
            )
            return

        targets = self._targets_from_result_rows(rows)
        if not targets:
            messagebox.showerror(
                "Ошибка",
                "Не удалось сопоставить выбранные результаты с загруженными консолями.",
            )
            return

        config = load_config()
        self.set_busy(True, f"Открываю профиль: 0/{len(targets)}")
        threading.Thread(
            target=self._open_octo_worker,
            args=(targets, config),
            daemon=True,
        ).start()
        self.after(100, lambda: self._poll_queue(total=len(targets), done=0))

    def _targets_from_result_rows(self, rows: list[dict]) -> list[CheckTarget]:
        by_id = {str(t.console_id): t for t in self._targets if t.console_id}
        by_profile = {str(t.profile).casefold(): t for t in self._targets if t.profile}
        found: list[CheckTarget] = []
        seen: set[str] = set()
        for row in rows:
            target: CheckTarget | None = None
            console_id = str(row.get("id") or row.get("console_id") or "").strip()
            if console_id and console_id in by_id:
                target = by_id[console_id]
            else:
                profile = str(row.get("profile") or "").strip()
                if profile:
                    target = by_profile.get(profile.casefold())
            if target is None:
                continue
            key = str(target.console_id or target.profile)
            if key in seen:
                continue
            seen.add(key)
            found.append(target)
        return found

    def start_check_octo_api(self) -> None:
        if self._is_busy:
            return

        self.set_busy(True, "Проверяю Octo API...")
        threading.Thread(target=self._check_octo_api_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def _selected_or_loaded_targets(self) -> list[CheckTarget]:
        panel = self.console_panel
        checked = panel.get_checked_items()
        if checked:
            selected_console_ids = {str(item["id"]) for item in checked}
            return [t for t in self._targets if t.console_id in selected_console_ids]

        selected = panel.get_selected_items()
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
                    target.check_status = "Ошибка"
                    target.check_error = str(error)
                    self._queue.put((
                        "check_result",
                        CheckResult(target, "Ошибка", [], "Сбой проверки", str(error), checked_at=now_timestamp()),
                    ))
        self._queue.put(("check_done", None))

    def _refresh_farm_bulk_label(self) -> None:
        panel = getattr(self, "farm_panel", None)
        if panel is None or not hasattr(self, "_farm_selected_label"):
            return
        checked = len(panel.get_checked_items())
        total = len(getattr(self, "_farm_targets", []) or [])
        self._farm_selected_label.configure(text=f"Выбрано: {checked} · Фарм: {total}")

    def start_load_farm(self) -> None:
        if self._is_busy:
            return
        self.set_busy(True, "Загружаю фарм (registration-consoles)...")
        threading.Thread(target=self._load_farm_worker, daemon=True).start()
        self.after(100, self._poll_queue)

    def _load_farm_worker(self) -> None:
        try:
            from services.farm_consoles import expand_registration_table, parse_registration_consoles

            config = load_config()
            session = make_session()
            login_to_admin(session, config)
            url = config.registration_consoles_url or "https://farm.farmchel.org/admin/registration-consoles"
            response = session.get(url, timeout=40)
            response.raise_for_status()
            # Walks every Livewire page of the registration table (not only page 1).
            html = expand_registration_table(session, response.text, response.url)
            targets = parse_registration_consoles(html)
            if not targets:
                targets = parse_registration_consoles(response.text)
            self._queue.put(("farm_load_done", targets))
        except Exception as error:
            self._queue.put(("error", f"Фарм: {error}"))

    def start_open_farm(self) -> None:
        if self._is_busy:
            return
        panel = getattr(self, "farm_panel", None)
        if panel is None:
            return
        checked = panel.get_checked_items()
        if not checked:
            selected = panel.get_selected_items()
            checked = selected
        if not checked:
            messagebox.showinfo(
                "Фарм",
                "Отметьте или выберите консоли, затем нажмите «Открыть с расширением».",
                parent=self._dialog_parent(),
            )
            return
        ids = {str(item.get("id") or "") for item in checked}
        targets = [t for t in self._farm_targets if str(t.console_id) in ids]
        if not targets:
            messagebox.showinfo("Фарм", "Нет выбранных профилей для запуска.", parent=self._dialog_parent())
            return
        config = load_config()
        from services.antidetect import resolve_onboarding_extension_path

        ext_path = resolve_onboarding_extension_path(config.onboarding_extension_path)
        if not ext_path:
            messagebox.showerror(
                "Фарм",
                "Не найдена папка расширения (нужен manifest.json).\n\n"
                "Укажи путь в Настройки → CRM → «Путь расширения»\n"
                "обычно: Documents\\FARM\\dolphin-onboarding",
                parent=self._dialog_parent(),
            )
            return
        if not config.crm_integration_token.strip():
            if not messagebox.askyesno(
                "Фарм",
                "Не задан Integration token (Настройки → CRM).\n"
                "Профили откроются с расширением, но Bearer/account id не подставятся.\n\n"
                "Продолжить без токена?",
                parent=self._dialog_parent(),
            ):
                return
        self.set_busy(True, f"Фарм: открываю 0/{len(targets)}")
        threading.Thread(target=self._open_farm_worker, args=(targets, config), daemon=True).start()
        self.after(100, lambda: self._poll_queue(total=len(targets), done=0))

    def start_check_farm_launch(self) -> None:
        if self._is_busy:
            return
        panel = getattr(self, "farm_panel", None)
        if panel is None:
            return
        checked = panel.get_checked_items() or panel.get_selected_items()
        if not checked:
            messagebox.showinfo(
                "Фарм",
                "Отметьте или выберите консоли, затем нажмите «Проверить запуск».",
                parent=self._dialog_parent(),
            )
            return
        ids = {str(item.get("id") or "") for item in checked}
        targets = [t for t in self._farm_targets if str(t.console_id) in ids]
        if not targets:
            messagebox.showinfo("Фарм", "Нет выбранных профилей для проверки.", parent=self._dialog_parent())
            return
        config = load_config()
        self.set_busy(True, f"Фарм: проверяю запуск 0/{len(targets)}")
        threading.Thread(target=self._check_farm_launch_worker, args=(targets, config), daemon=True).start()
        self.after(100, lambda: self._poll_queue(total=len(targets), done=0))

    def _farm_as_check_target(self, target) -> CheckTarget:
        return CheckTarget(
            url=getattr(target, "url", "") or "",
            profile=getattr(target, "profile", "") or "",
            console_id=str(getattr(target, "console_id", "") or ""),
            upload_status=str(getattr(target, "upload_status", "") or ""),
            uuid=str(getattr(target, "uuid", "") or "—"),
            octo_status=str(getattr(target, "octo_status", "") or "—"),
            browser_type=str(getattr(target, "browser_type", BROWSER_OCTO) or BROWSER_OCTO),
            login_email=str(getattr(target, "email", "") or ""),
        )

    def _open_farm_worker(self, targets: list, config: Config) -> None:
        from urllib.parse import urlsplit

        from services.farm_consoles import push_onboarding_config_via_cdp, wait_for_cdp

        uuid_cache: dict[str, str] = {}
        for target in targets:
            proxy = self._farm_as_check_target(target)
            label = browser_label(proxy.browser_type)
            self._queue.put(("farm_open_start", (proxy.console_id, f"Запуск {label}…")))
            resolve_target_profile_id(proxy, config, uuid_cache)
            target.uuid = proxy.uuid
            target.browser_type = proxy.browser_type
            ok, message = open_console_in_browser(
                proxy,
                config,
                force_start=True,
                extension_path=getattr(config, "onboarding_extension_path", "") or "",
            )
            ext_note = ""
            if ok and config.crm_integration_token.strip():
                endpoint, cdp_error = wait_for_cdp(
                    browser_type=proxy.browser_type,
                    profile_id=proxy.uuid,
                    dolphin_local_api=config.dolphin_local_api,
                    dolphin_token=config.dolphin_api_token,
                    octo_local_api=config.octo_local_api,
                )
                if endpoint:
                    local_port = ""
                    local_token = ""
                    if normalize_browser_type(proxy.browser_type) == BROWSER_DOLPHIN:
                        local_port = str(urlsplit(config.dolphin_local_api).port or 3001)
                        local_token = config.dolphin_api_token
                    else:
                        local_port = str(urlsplit(config.octo_local_api).port or 58888)
                    profile_id = proxy.uuid if proxy.uuid and proxy.uuid != "—" else ""
                    pushed, push_detail = push_onboarding_config_via_cdp(
                        endpoint,
                        api_base=config.crm_api_base,
                        bearer=config.crm_integration_token,
                        account_id=proxy.console_id,
                        profile_uuid=profile_id,
                        local_api_port=local_port,
                        local_api_token=local_token,
                        provider=proxy.browser_type,
                        extension_path=getattr(config, "onboarding_extension_path", "") or "",
                    )
                    ext_note = f" · {push_detail}" if pushed else f" · расширение: {push_detail}"
                else:
                    ext_note = f" · расширение: нет CDP ({cdp_error})"
            elif ok:
                ext_note = " · без токена расширения"
            target.octo_status = message + ext_note
            self._queue.put(
                (
                    "farm_open_result",
                    (proxy.console_id, "Открыто" if ok else "Ошибка", message + ext_note),
                )
            )
        self._queue.put(("farm_open_done", None))

    def _open_octo_worker(self, targets: list[CheckTarget], config: Config) -> None:
        uuid_cache: dict[str, str] = {}
        for target in targets:
            label = browser_label(getattr(target, "browser_type", BROWSER_OCTO) or detect_browser_type(profile=target.profile))
            self._queue.put(("octo_start", (target.console_id, "Запуск", f"Отправка запроса в {label}...")))
            resolve_target_profile_id(target, config, uuid_cache)
            ok, message = open_console_in_browser(target, config)
            target.octo_status = message
            self._queue.put(("octo_result", (target.console_id, "Открыто" if ok else "Ошибка", message)))
        self._queue.put(("octo_done", None))

    def _check_launch_worker(self, targets: list[CheckTarget], config: Config) -> None:
        uuid_cache: dict[str, str] = {}
        for target in targets:
            label = browser_label(
                getattr(target, "browser_type", BROWSER_OCTO) or detect_browser_type(profile=target.profile)
            )
            self._queue.put(("launch_check_start", (target.console_id, "Проверка", f"запрос в {label}...")))
            ok, message = check_console_can_launch(target, config, uuid_cache)
            target.octo_status = message
            self._queue.put(("launch_check_result", (target.console_id, "Готово" if ok else "Ошибка", message)))
        self._queue.put(("launch_check_done", None))

    def _check_farm_launch_worker(self, targets: list, config: Config) -> None:
        uuid_cache: dict[str, str] = {}
        for target in targets:
            proxy = self._farm_as_check_target(target)
            label = browser_label(proxy.browser_type)
            self._queue.put(("farm_check_start", (proxy.console_id, f"Проверка {label}…")))
            ok, message = check_console_can_launch(proxy, config, uuid_cache)
            target.uuid = proxy.uuid
            target.browser_type = proxy.browser_type
            target.octo_status = message
            self._queue.put(
                (
                    "farm_check_result",
                    (proxy.console_id, "Готово" if ok else "Ошибка", message),
                )
            )
        self._queue.put(("farm_check_done", None))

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
                self._last_crm_sync_at = datetime.now().strftime("%d.%m.%Y %H:%M")
                self._update_crm_sidebar_status()
                self._update_stat_cards()
                if hasattr(self, "_automation_refresh_targets"):
                    try:
                        self._automation_refresh_targets()
                    except Exception:
                        pass
                return

            if event == "sync_done":
                generation, targets = payload
                self._sync_in_flight = False
                if generation != self._sync_generation:
                    continue
                merged, stats = self._merge_crm_targets(list(targets or []))
                self._targets = merged
                self._fill_consoles(merged)
                self._last_crm_sync_at = datetime.now().strftime("%d.%m.%Y %H:%M")
                self._update_crm_sidebar_status()
                self._update_stat_cards()
                if hasattr(self, "_automation_refresh_targets"):
                    try:
                        self._automation_refresh_targets()
                    except Exception:
                        pass
                summary = (
                    f"CRM sync: +{stats['added']} · ~{stats['updated']} · "
                    f"локальных {stats['kept']} · удалено {stats['removed']}"
                )
                self.status_label.configure(text=summary)
                self.quick_stat_label.configure(text=f"Консолей: {len(merged)}")
                try:
                    from services.ui_prefs import load_ui_prefs

                    if bool(load_ui_prefs().get("notify_crm_sync", True)):
                        ToastNotification.show(self, summary, kind="success")
                except Exception:
                    pass
                continue

            if event == "sync_error":
                generation, message = payload
                self._sync_in_flight = False
                if generation != self._sync_generation:
                    continue
                self._update_crm_sidebar_status(error=str(message))
                self.status_label.configure(text="Ошибка фоновой синхронизации CRM")
                try:
                    from services.ui_prefs import load_ui_prefs

                    if bool(load_ui_prefs().get("notify_crm_sync", True)):
                        ToastNotification.show(self, f"CRM sync: {message}", kind="error")
                except Exception:
                    pass
                continue

            if event == "statistics_done":
                dataset = payload
                self.set_busy(False, "Готово")
                period = ""
                try:
                    period = str((dataset.dashboard or {}).get("period_label") or "")
                except Exception:
                    period = ""
                source_text = (
                    f"CRM efficiency-dashboard · {period} · синхронизация: {dataset.synced_at}"
                    if dataset.source == "live"
                    else f"CRM недоступна — локальный снимок efficiency-dashboard от {dataset.synced_at}"
                )
                cards = len((dataset.dashboard or {}).get("cards") or [])
                self.quick_stat_label.configure(text=f"Эффективность: {cards} блоков · {source_text}")
                self._show_statistics_dataset(dataset, source_text)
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

            elif event in {"octo_result", "launch_check_result"}:
                done += 1
                console_id, status, details = payload
                self._update_octo_status(console_id, status, details)
                verb = "Проверяю запуск" if event == "launch_check_result" else "Открываю в Octo"
                self.status_label.configure(text=f"{verb}: {done}/{total}")
                self.quick_stat_label.configure(text=f"{verb}: {done}/{total}")

            elif event in {"octo_start", "launch_check_start"}:
                console_id, status, details = payload
                self._update_octo_status(console_id, status, details)

            elif event in {"octo_done", "launch_check_done"}:
                label = "Проверка запуска" if event == "launch_check_done" else "Octo"
                self.set_busy(False, f"{label}: готово {done}/{total}")
                return

            elif event == "farm_load_done":
                from services.farm_consoles import farm_targets_to_rows

                targets = payload or []
                self._farm_targets = list(targets)
                if hasattr(self, "farm_panel"):
                    self.farm_panel.set_data(farm_targets_to_rows(self._farm_targets))
                self._refresh_farm_bulk_label()
                self.set_busy(False, f"Фарм: загружено {len(self._farm_targets)}")
                self.quick_stat_label.configure(text=f"Фарм: {len(self._farm_targets)} консолей")
                try:
                    ToastNotification.show(self, f"Фарм загружен: {len(self._farm_targets)}", kind="success")
                except Exception:
                    pass
                return

            elif event in {"farm_open_start", "farm_check_start"}:
                console_id, details = payload
                if hasattr(self, "farm_panel"):
                    self.farm_panel.patch_row(str(console_id), octo=str(details))
                self.status_label.configure(text=f"Фарм · {console_id}: {details}")

            elif event in {"farm_open_result", "farm_check_result"}:
                done += 1
                console_id, status, details = payload
                octo_text = f"{status}: {details}"
                patch: dict[str, str] = {"octo": octo_text}
                for target in self._farm_targets:
                    if str(target.console_id) == str(console_id):
                        target.octo_status = octo_text
                        if getattr(target, "uuid", ""):
                            patch["uuid"] = str(target.uuid)
                        break
                if hasattr(self, "farm_panel"):
                    self.farm_panel.patch_row(str(console_id), **patch)
                verb = "проверяю запуск" if event == "farm_check_result" else "открываю"
                self.status_label.configure(text=f"Фарм: {verb} {done}/{total}")
                self.quick_stat_label.configure(text=f"Фарм {verb}: {done}/{total}")

            elif event in {"farm_open_done", "farm_check_done"}:
                label = "проверка запуска" if event == "farm_check_done" else "готово"
                self.set_busy(False, f"Фарм: {label} {done}/{total}")
                try:
                    ToastNotification.show(self, f"Фарм: {label} {done}/{total}", kind="success")
                except Exception:
                    pass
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

            elif event == "quick_sites_done":
                if isinstance(payload, tuple) and len(payload) >= 4:
                    ok, message, profile, action_title = payload[0], payload[1], payload[2], payload[3]
                elif isinstance(payload, tuple):
                    ok, message, profile = payload[0], payload[1], payload[2] if len(payload) > 2 else ""
                    action_title = "Открыть сайты"
                else:
                    ok, message, profile, action_title = False, str(payload), "", "Открыть сайты"
                self.set_busy(False, f"{action_title}: готово" if ok else f"{action_title}: ошибка")
                title = f"{action_title} · {profile}" if profile else str(action_title)
                if ok:
                    ToastNotification.show(self, str(message), kind="success")
                else:
                    messagebox.showwarning(title, str(message), parent=self._dialog_parent())
                return

            elif event == "automation_log":
                self._append_automation_log(str(payload))

            elif event == "automation_toast":
                message, kind = payload if isinstance(payload, tuple) else (str(payload), "info")
                try:
                    ToastNotification.show(self._automation_window or self, str(message), kind=str(kind or "info"))
                except Exception:
                    self._automation_show_message("Профиль", str(message), kind="info" if kind == "success" else kind)

            elif event == "automation_fill_ids":
                developer_id, app_id, url = payload if isinstance(payload, tuple) else ("", "", "")
                if self._automation_vars:
                    if developer_id:
                        self._automation_vars["developerId"].set(str(developer_id))
                    if app_id:
                        self._automation_vars["appId"].set(str(app_id))
                    if url and not str(self._automation_vars.get("consoleUrl").get() if self._automation_vars.get("consoleUrl") else "").strip():
                        self._automation_vars["consoleUrl"].set(str(url))

            elif event == "automation_queue_progress":
                index, total, profile = payload
                self.set_busy(True, f"Автоматизация: {index}/{total} · {profile}")
                self.status_label.configure(text=f"Автоматизация: {index}/{total} · {profile}")

            elif event == "automation_done":
                ok, message, *rest = payload
                stopped = rest[0] == "stopped" if rest else False
                self._automation_force_stop_after = None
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
        rows = targets_to_rows(targets)
        sync_console_panels(self.console_panel, None, rows)
        if hasattr(self, "_import_preview"):
            self._import_preview.delete(*self._import_preview.get_children())
            for row in rows[:80]:
                self._import_preview.insert(
                    "",
                    tk.END,
                    values=(row.get("browser") or "Octo", row["uuid"], row["upload_status"], "В списке", row["profile"]),
                )
            summary = getattr(self, "_last_import_summary", None) or {
                "rows": len(rows),
                "new": len(rows),
                "updates": 0,
                "duplicates": 0,
                "errors": 0,
            }
            if hasattr(self, "_import_summary_label"):
                self._import_summary_label.configure(
                    text=(
                        f"Строк: {summary.get('rows', len(rows))}\n"
                        f"Новых: {summary.get('new', 0)}\n"
                        f"Обновлений: {summary.get('updates', 0)}\n"
                        f"Дубликатов: {summary.get('duplicates', 0)}\n"
                        f"Ошибок: {summary.get('errors', 0)}"
                    )
                )
        self.input_text.delete("1.0", tk.END)
        self._console_item_by_id.clear()

        for target in targets:
            parts = [part for part in (target.url, target.profile, target.uuid if target.uuid != "—" else "") if part]
            self.input_text.insert(tk.END, "\t".join(parts) + "\n")

        self._refresh_consoles_bulk_label()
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

        fields = getattr(self, "_detail_field_vars", None) or {}
        selected = self._selected_detail_target() if hasattr(self, "_selected_detail_target") else None
        if selected is not None and str(selected.console_id) == str(console_id):
            if "octo" in fields:
                fields["octo"].configure(text=octo_text)
            if "uuid" in fields and selected.uuid:
                uuid = str(selected.uuid)
                fields["uuid"].configure(
                    text=uuid if len(uuid) <= 22 else f"{uuid[:10]}…{uuid[-8:]}",
                    fg=StyleManager.TEXT_UUID,
                )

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
            "id": result.target.console_id,
            "profile": result.target.profile,
            "browser": browser_label(
                getattr(result.target, "browser_type", BROWSER_OCTO)
                or detect_browser_type(profile=result.target.profile)
            ),
            "status": result.status,
            "apps": app_text,
            "error": result.error or "—",
            "details": result.details,
            "checked_at": result.checked_at or result.target.last_checked_at or "—",
            "url": result.target.url,
        })
        self.result_count_label.configure(
            text=f"· {len(self._last_results)} из {self._summary_total}"
        )
        self._schedule_stat_cards_update()
        self.console_panel.patch_row(
            result.target.console_id,
            last_checked_at=result.target.last_checked_at or result.checked_at or "—",
            check_status=result.status,
            check_error=result.error or "",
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
        from ui.automation_builder import build_automation_ui

        host = self._automation_page_host or self._pages.get("automation")
        if host is None:
            return

        selected = self._selected_target_for_automation()
        already_built = self._automation_initialized and bool(host.winfo_children()) and bool(getattr(self, "_automation_vars", None))

        if not already_built:
            console_url_value = selected.url if selected and selected.url else ""
            parsed_ids = parse_play_console_url(console_url_value)
            if selected is not None:
                developer_from_crm = str(getattr(selected, "developer_id", "") or "").strip() or parse_play_developer_id(
                    console_url_value
                )
                if developer_from_crm:
                    app_id = parsed_ids[1] if parsed_ids else ""
                    parsed_ids = (developer_from_crm, app_id)
            build_automation_ui(self, host, selected, parsed_ids)
            self._automation_initialized = True
            try:
                from ui.clipboard import bind_widget_tree

                bind_widget_tree(host)
            except Exception:
                pass
            default_template = Path("automation_config.json")
            if default_template.exists():
                try:
                    self._automation_apply_config(json.loads(default_template.read_text(encoding="utf-8")), preserve_console=True)
                    self._automation_set_bool("dryRun", True)
                except Exception:
                    pass
        else:
            # Fast path: reuse existing widgets, only refresh profile list / selection.
            refresh = getattr(self, "_automation_refresh_targets", None)
            apply = getattr(self, "_automation_apply_target", None)
            if callable(refresh):
                refresh(selected)
            elif callable(apply) and selected is not None:
                apply(selected)

        self._activate_nav("automation")

    def _close_automation_window(self) -> None:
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
            queue_n = len(getattr(self, "_automation_queue", []) or [])
            label = f"Запустить ({queue_n})" if queue_n > 1 else "Запустить"
            self._automation_start_button.configure(state="disabled" if running else "normal", text=label)
        for button in self._automation_stop_buttons:
            if button.winfo_exists():
                button.configure(state="normal" if running else "disabled")
        self._automation_refresh_queue_label()

    def _automation_refresh_queue_label(self) -> None:
        label = getattr(self, "_automation_queue_label", None)
        if label is None or not label.winfo_exists():
            return
        queue = getattr(self, "_automation_queue", []) or []
        if not queue:
            label.configure(text="Очередь пуста — отметьте профили слева или добавьте выбранные с Консолей")
        else:
            names = ", ".join(item.get("profile") or "?" for item in queue[:3])
            extra = f" +{len(queue) - 3}" if len(queue) > 3 else ""
            label.configure(text=f"Очередь: {len(queue)} · {names}{extra}")

    @staticmethod
    def _parse_console_ids(url: str) -> tuple[str, str]:
        match = re.search(r"developers/(\d+)/app/(\d+)", url or "")
        if match:
            return match.group(1), match.group(2)
        developer_id = parse_play_developer_id(url or "")
        return developer_id, ""

    def _automation_job_from_target(self, target: CheckTarget) -> dict[str, str] | None:
        """Build queue job. developerId/appId may be empty — filled later from open Console."""
        uuid = target.uuid if target.uuid and target.uuid != "—" else ""
        if not uuid:
            return None
        developer_id, app_id = self._parse_console_ids(target.url or "")
        developer_id = str(getattr(target, "developer_id", "") or "").strip() or developer_id
        browser_type = detect_browser_type(
            profile=target.profile,
            profile_id=uuid,
            explicit=getattr(target, "browser_type", "") or "",
        )
        return {
            "console_id": str(target.console_id or ""),
            "profile": str(target.profile or ""),
            "uuid": uuid,
            "url": str(target.url or ""),
            "developerId": developer_id,
            "appId": app_id,
            "browser_type": browser_type,
            "password": str(getattr(target, "password", "") or ""),
            "two_fa": str(getattr(target, "two_fa", "") or ""),
            "login_email": str(getattr(target, "login_email", "") or ""),
        }

    def _automation_queue_job_key(self, job: dict[str, str]) -> str:
        return str(job.get("console_id") or job.get("uuid") or job.get("profile") or "")

    def _automation_queue_contains(self, key: str) -> bool:
        key = str(key or "")
        if not key:
            return False
        return any(self._automation_queue_job_key(item) == key for item in self._automation_queue)

    def _automation_queue_toggle_target(self, target: CheckTarget) -> bool:
        job = self._automation_job_from_target(target)
        if job is None:
            ToastNotification.show(self, f"Нет Profile ID у «{target.profile}»", kind="warning")
            return False
        key = self._automation_queue_job_key(job)
        if self._automation_queue_contains(key):
            self._automation_queue = [item for item in self._automation_queue if self._automation_queue_job_key(item) != key]
        else:
            self._automation_queue.append(job)
        self._automation_update_run_buttons()
        return True

    def _automation_queue_add_checked(self) -> None:
        added = 0
        skipped = 0
        panel = self.console_panel
        checked = panel.get_checked_items() or panel.get_selected_items()
        if not checked:
            ToastNotification.show(self, "Отметьте консоли на вкладке «Консоли»", kind="warning")
            return
        ids = {str(item["id"]) for item in checked}
        for target in self._targets:
            if target.console_id not in ids:
                continue
            job = self._automation_job_from_target(target)
            if job is None:
                skipped += 1
                continue
            key = self._automation_queue_job_key(job)
            if not self._automation_queue_contains(key):
                self._automation_queue.append(job)
                added += 1
        self._automation_update_run_buttons()
        if hasattr(self, "_automation_refresh_targets"):
            try:
                self._automation_refresh_targets()
            except Exception:
                pass
        ToastNotification.show(
            self,
            f"В очередь: +{added}" + (f", без Profile ID: {skipped}" if skipped else ""),
            kind="success" if added else "warning",
        )

    def _automation_queue_clear(self) -> None:
        self._automation_queue = []
        self._automation_update_run_buttons()
        if hasattr(self, "_automation_refresh_targets"):
            try:
                self._automation_refresh_targets()
            except Exception:
                pass

    def _automation_stop_from_ui(self) -> None:
        if not self._automation_running and not self._automation_stop_requested:
            return
        if self._automation_stop_requested:
            # Second click — force unlock UI immediately.
            self._append_automation_log("Принудительная остановка...\n")
            self._automation_kill_process_tree(self._automation_process)
            self._queue.put(("automation_done", (False, "Остановлено принудительно.", "stopped")))
            return
        self._automation_stop_requested = True
        self._append_automation_log("\n=== STOP ===\nОстановка автоматизации...\n")
        self._automation_kill_process_tree(self._automation_process)
        # If worker is stuck on a silent Playwright step, unlock UI shortly.
        token = f"stop-{datetime.now().timestamp()}"
        self._automation_force_stop_after = token
        self.after(3500, lambda t=token: self._automation_force_stop_cleanup(t))

    def _automation_force_stop_cleanup(self, token: str) -> None:
        if self._automation_force_stop_after != token:
            return
        if not self._automation_running or not self._automation_stop_requested:
            return
        self._append_automation_log("Остановка зависла — сбрасываю состояние.\n")
        self._automation_kill_process_tree(self._automation_process)
        self._queue.put(("automation_done", (False, "Остановлено принудительно (таймаут).", "stopped")))

    @staticmethod
    def _automation_kill_process_tree(process: subprocess.Popen | None) -> None:
        if process is None:
            return
        pid = getattr(process, "pid", None)
        try:
            if process.poll() is not None:
                return
        except Exception:
            pass
        try:
            if sys.platform == "win32" and pid:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    check=False,
                    timeout=8,
                )
            else:
                process.terminate()
        except Exception:
            pass
        try:
            if process.stdout is not None:
                process.stdout.close()
        except Exception:
            pass
        try:
            process.kill()
        except Exception:
            pass
        try:
            process.wait(timeout=2)
        except Exception:
            pass

    def _automation_terminate_process(self, process: subprocess.Popen) -> None:
        self._automation_kill_process_tree(process)

    def _selected_target_for_automation(self) -> CheckTarget | None:
        panel = self.console_panel
        checked = panel.get_checked_items()
        if checked:
            console_id = str(checked[0]["id"])
            return next((target for target in self._targets if target.console_id == console_id), None)
        selected = panel.get_selected_items()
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

    def _automation_open_profile_now(self) -> None:
        """Open Octo/Dolphin profile for manual Google login, then attach later."""
        if self._is_busy or self._automation_running:
            self._automation_show_message(
                "Профиль",
                "Сейчас идёт другая операция. Дождитесь окончания.",
                kind="warning",
            )
            return
        if not self._automation_vars:
            self._automation_show_message("Профиль", "Сначала откройте вкладку автоматизации.")
            return

        profile_id = str(self._automation_vars.get("uuid").get() if self._automation_vars.get("uuid") else "").strip()
        profile_name = str(self._automation_vars.get("profile").get() if self._automation_vars.get("profile") else "").strip()
        console_url = str(self._automation_vars.get("consoleUrl").get() if self._automation_vars.get("consoleUrl") else "").strip()
        if not profile_id:
            selected = self._selected_target_for_automation()
            if selected is not None and selected.uuid and selected.uuid != "—":
                profile_id = selected.uuid
                profile_name = profile_name or selected.profile
                console_url = console_url or (selected.url or "")
                self._automation_vars["uuid"].set(profile_id)
                if profile_name:
                    self._automation_vars["profile"].set(profile_name)
                if console_url:
                    self._automation_vars["consoleUrl"].set(console_url)
        if not profile_id:
            self._automation_show_message(
                "Профиль",
                "Выберите профиль слева или укажите Profile ID (Octo UUID / Dolphin ID).\n"
                "developerId и appId сейчас не нужны — их подтянем из Console после входа.",
                kind="warning",
            )
            return

        browser_type = detect_browser_type(
            profile=profile_name,
            profile_id=profile_id,
            explicit="",
        )
        if browser_type == BROWSER_DOLPHIN:
            saved_id, _ = read_dolphin_cdp_env()
            if saved_id and saved_id != profile_id:
                clear_dolphin_cdp_env()
                self._append_automation_log(
                    f"Смена профиля: сбрасываю CDP ({saved_id} → {profile_id}), открываю нужный.\n"
                )
        target = CheckTarget(
            profile=profile_name or profile_id,
            console_id=f"automation-{profile_id}",
            url=console_url,
            uuid=profile_id,
            browser_type=browser_type,
        )

        def worker() -> None:
            try:
                config = load_config()
                resolve_target_profile_id(target, config, {})
                ok, message = open_console_in_browser(target, config, force_start=True)
                self._queue.put(
                    (
                        "automation_log",
                        f"\n=== Открытие профиля ({browser_label(browser_type)}) ===\n"
                        f"Profile ID: {target.uuid}\n{message}\n",
                    )
                )
                if ok:
                    hint = (
                        f"{message}\n"
                        "Войдите в Google, откройте приложение в Play Console — потом «2. Заполнить»."
                    )
                    self._queue.put(("automation_toast", (hint, "success")))
                else:
                    self._queue.put(("automation_toast", (message, "error")))
            except Exception as error:
                self._queue.put(("automation_toast", (str(error), "error")))
                self._queue.put(("automation_log", f"\nОшибка открытия профиля: {error}\n"))

        self._append_automation_log(f"\nОткрываю профиль {profile_name or profile_id}...\n")
        threading.Thread(target=worker, daemon=True).start()
        self.after(100, self._poll_queue)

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

    def _automation_write_config(self, config: dict | None = None) -> Path:
        payload = config if config is not None else self._automation_config_from_ui()
        path = Path("automation_config.json")
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _automation_resolve_npm(self) -> str | None:
        npm_executable = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm_executable:
            candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "npm.cmd"
            if candidate.exists():
                npm_executable = str(candidate)
        return npm_executable

    def _automation_jobs_for_start(self) -> list[dict[str, str]]:
        queue_jobs = list(getattr(self, "_automation_queue", []) or [])
        if queue_jobs:
            return queue_jobs
        v = self._automation_vars
        profile = v["profile"].get().strip()
        profile_id = v["uuid"].get().strip()
        if not profile_id and not profile:
            return []
        url = v["consoleUrl"].get().strip()
        developer_id = v["developerId"].get().strip()
        app_id = v["appId"].get().strip()
        if (not developer_id or not app_id) and url:
            parsed_dev, parsed_app = self._parse_console_ids(url)
            developer_id = developer_id or parsed_dev
            app_id = app_id or parsed_app
        browser_type = detect_browser_type(profile=profile, profile_id=profile_id)
        return [
            {
                "console_id": "",
                "profile": profile,
                "uuid": profile_id,
                "url": url,
                "developerId": developer_id,
                "appId": app_id,
                "browser_type": browser_type,
            }
        ]

    def _automation_extract_ids_via_cdp(self, job: dict[str, str], npm_executable: str) -> tuple[str, str, str]:
        """Return (developerId, appId, error). Reads IDs from open Play Console tab."""
        profile_id = str(job.get("uuid") or "").strip()
        browser_type = detect_browser_type(
            profile=str(job.get("profile") or ""),
            profile_id=profile_id,
            explicit=str(job.get("browser_type") or ""),
        )
        config = self._automation_config_from_ui(dry_run=True)
        config["uuid"] = profile_id
        config["profile"] = str(job.get("profile") or "")
        config["browserProvider"] = browser_type
        config["developerId"] = str(job.get("developerId") or config.get("developerId") or "0")
        config["appId"] = str(job.get("appId") or config.get("appId") or "0")
        config_path = self._automation_write_config(config)
        npm_command = f'"{npm_executable}"'
        command = f'{npm_command} run extract-ids -- --config={config_path.name}'
        env = os.environ.copy()
        env.update(self._automation_runner_env(browser_type, profile_id))
        output_chunks: list[str] = []
        line_q: queue.Queue[str | None] = queue.Queue()
        try:
            process = subprocess.Popen(
                command,
                cwd=Path.cwd(),
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
                **(
                    {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
                    if sys.platform == "win32"
                    else {}
                ),
            )
            self._automation_process = process
            assert process.stdout is not None

            def _reader() -> None:
                try:
                    for line in process.stdout:
                        line_q.put(line)
                except Exception:
                    pass
                finally:
                    line_q.put(None)

            threading.Thread(target=_reader, daemon=True).start()
            while True:
                if self._automation_stop_requested:
                    self._automation_kill_process_tree(process)
                    self._automation_process = None
                    return "", "", "stopped"
                try:
                    line = line_q.get(timeout=0.25)
                except queue.Empty:
                    if process.poll() is not None:
                        while True:
                            try:
                                leftover = line_q.get_nowait()
                            except queue.Empty:
                                break
                            if leftover is None:
                                break
                            output_chunks.append(leftover)
                        break
                    continue
                if line is None:
                    break
                output_chunks.append(line)
            self._automation_process = None
        except Exception as error:
            self._automation_process = None
            return "", "", str(error)
        output = "".join(output_chunks)
        payload = None
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if not isinstance(payload, dict):
            return "", "", "Не удалось прочитать ответ extract-ids"
        if not payload.get("ok"):
            return "", "", str(payload.get("error") or "ID не найдены в открытом профиле")
        return str(payload.get("developerId") or ""), str(payload.get("appId") or ""), ""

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

            jobs = self._automation_jobs_for_start()
            if not jobs:
                self._automation_show_message(
                    "Автоматизация",
                    "Выберите профиль слева или укажите Profile ID.\n\n"
                    "developerId/appId можно не знать заранее — откройте профиль, зайдите в приложение "
                    "в Play Console, и программа подтянет ID сама.",
                    kind="warning",
                )
                return

            npm_executable = self._automation_resolve_npm()
            if not npm_executable:
                self._automation_show_message(
                    "Автоматизация",
                    "Node.js/npm не найден. Установите Node.js LTS и перезапустите программу.",
                )
                return

            v = self._automation_vars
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
            if bool(v["sectionStoreListing"].get()):
                short_desc = v["shortDescription"].get().strip()
                app_name = v["appName"].get().strip()
                full_widget = getattr(self, "_automation_full_description", None)
                if full_widget is not None:
                    full_desc = full_widget.get("1.0", "end").strip()
                else:
                    full_desc = ""
                listing_errors: list[str] = []
                if not app_name or len(app_name) > 30:
                    listing_errors.append(f"Название приложения: нужно 1–30 символов (сейчас {len(app_name)})")
                if not short_desc or len(short_desc) > 80:
                    listing_errors.append(f"Краткое описание: нужно 1–80 символов (сейчас {len(short_desc)})")
                if not full_desc or len(full_desc) > 4000:
                    listing_errors.append(f"Полное описание: нужно 1–4000 символов (сейчас {len(full_desc)})")
                if listing_errors:
                    self._automation_show_message(
                        "Store listing",
                        "Исправьте поля перед запуском:\n\n" + "\n".join(listing_errors),
                        kind="warning",
                    )
                    return

            dry_run = bool(v["dryRun"].get())
            start_octo = bool(v["startOcto"].get())
            missing_uuid = [job.get("profile") or "?" for job in jobs if not job.get("uuid")]
            if missing_uuid:
                self._automation_show_message(
                    "Автоматизация",
                    "Нет Profile ID (Octo UUID / Dolphin ID):\n\n" + "\n".join(missing_uuid[:12]),
                )
                return
            confirm_submit = ""
            if not dry_run:
                queue_hint = f"\n\nПрофилей в очереди: {len(jobs)}" if len(jobs) > 1 else ""
                if not messagebox.askyesno(
                    "Реальный запуск",
                    "Dry-run выключен. Бот будет сохранять изменения в Google Play Console. Запустить?"
                    + queue_hint,
                    parent=self._dialog_parent(),
                ):
                    return
                if bool(v["releaseSubmit"].get()):
                    if not messagebox.askyesno(
                        "Отправка на проверку",
                        "После заполнения бот попытается отправить изменения на проверку Google. Подтвердить этот отдельный шаг?",
                        parent=self._dialog_parent(),
                    ):
                        return
                    confirm_submit = " --confirm-submit=true"

            base_config = self._automation_config_from_ui(dry_run=dry_run)
            if self._automation_tabs is not None and self._automation_tabs.notebook.winfo_exists():
                self._automation_tabs.select_by_index(4)
            self._append_automation_log(f"\n=== START QUEUE ({len(jobs)}) ===\n")
            self._automation_running = True
            self._automation_stop_requested = False
            self._automation_update_run_buttons()
            self.set_busy(True, f"Автоматизация: 0/{len(jobs)}")
            threading.Thread(
                target=self._automation_queue_worker,
                args=(jobs, base_config, npm_executable, start_octo, confirm_submit),
                daemon=True,
            ).start()
            self.after(100, self._poll_queue)
        except Exception as error:
            self._automation_running = False
            self._automation_stop_requested = False
            self._automation_update_run_buttons()
            self.set_busy(False, "Ошибка запуска автоматизации")
            self._automation_show_message("Автоматизация", f"Не удалось запустить:\n\n{error}")

    @staticmethod
    def _automation_runner_env(browser_type: str, profile_id: str) -> dict[str, str]:
        """Per-job env so Octo/Dolphin never share leftover CDP across consoles."""
        provider = normalize_browser_type(browser_type)
        profile_id = str(profile_id or "").strip()
        if provider == BROWSER_DOLPHIN:
            saved_id, endpoint = read_dolphin_cdp_env()
            # Only pass CDP when .env FILE binds it to THIS profile. Never inherit a
            # stale DOLPHIN_CDP_URL from the parent process for another console.
            trusted_cdp = ""
            if saved_id == profile_id and endpoint and dolphin_cdp_alive(endpoint):
                trusted_cdp = endpoint
            return {
                "BROWSER_PROVIDER": BROWSER_DOLPHIN,
                "DOLPHIN_PROFILE_ID": profile_id,
                "DOLPHIN_CDP_URL": trusted_cdp,
                "OCTO_CDP_URL": "",
                "OCTO_PROFILE_UUID": "",
            }
        return {
            "BROWSER_PROVIDER": BROWSER_OCTO,
            "OCTO_PROFILE_UUID": profile_id,
            "DOLPHIN_CDP_URL": "",
            "DOLPHIN_PROFILE_ID": "",
            "OCTO_CDP_URL": "",
        }

    def _automation_run_commands(self, commands: list) -> tuple[bool, str]:
        for item in commands:
            if self._automation_stop_requested:
                return False, "stopped"
            if isinstance(item, dict):
                command = str(item.get("command") or "")
                extra_env = dict(item.get("env") or {})
            else:
                command = str(item)
                extra_env = {}
            # Не светим JWT/токены в журнале.
            safe_command = re.sub(
                r'(DOLPHIN_API_TOKEN|OCTO_API_TOKEN|--token=)("[^"]*"|[^\s&"]+)',
                lambda m: f'{m.group(1)}***',
                command,
                flags=re.IGNORECASE,
            )
            if extra_env:
                hidden = ", ".join(f"{key}=***" for key in extra_env)
                safe_command = f"{safe_command}  [{hidden}]"
            self._queue.put(("automation_log", f"\n> {safe_command}\n"))
            env = os.environ.copy()
            env.update({str(k): str(v) for k, v in extra_env.items() if v is not None})
            popen_kwargs: dict = {
                "args": command,
                "cwd": Path.cwd(),
                "shell": True,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "env": env,
                "bufsize": 1,
            }
            if sys.platform == "win32":
                # Own process group so taskkill /T can wipe npm → node tree.
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            process = subprocess.Popen(**popen_kwargs)
            self._automation_process = process
            assert process.stdout is not None

            # Read stdout in a side thread — main loop can poll Stop every 250ms
            # even when Playwright prints nothing for a long time.
            line_q: queue.Queue[str | None] = queue.Queue()

            def _reader() -> None:
                try:
                    for line in process.stdout:
                        line_q.put(line)
                except Exception:
                    pass
                finally:
                    line_q.put(None)

            threading.Thread(target=_reader, daemon=True).start()
            while True:
                if self._automation_stop_requested:
                    self._automation_kill_process_tree(process)
                    self._automation_process = None
                    return False, "stopped"
                try:
                    line = line_q.get(timeout=0.25)
                except queue.Empty:
                    if process.poll() is not None:
                        # Process ended — drain leftover lines.
                        while True:
                            try:
                                leftover = line_q.get_nowait()
                            except queue.Empty:
                                break
                            if leftover is None:
                                break
                            self._queue.put(("automation_log", leftover))
                        break
                    continue
                if line is None:
                    break
                self._queue.put(("automation_log", line))

            if self._automation_stop_requested:
                self._automation_kill_process_tree(process)
                self._automation_process = None
                return False, "stopped"
            code = process.poll()
            if code is None:
                try:
                    code = process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._automation_kill_process_tree(process)
                    code = process.poll() if process.poll() is not None else 1
            self._automation_process = None
            if code != 0:
                return False, f"Команда завершилась с кодом {code}: {safe_command}"
        return True, "ok"

    def _automation_queue_worker(
        self,
        jobs: list[dict[str, str]],
        base_config: dict,
        npm_executable: str,
        start_octo: bool,
        confirm_submit: str,
    ) -> None:
        npm_command = f'"{npm_executable}"'
        total = len(jobs)
        ok_count = 0
        fail_count = 0
        try:
            for index, job in enumerate(jobs, 1):
                if self._automation_stop_requested:
                    break
                profile = job.get("profile") or f"#{index}"
                self._queue.put(("automation_log", f"\n=== QUEUE {index}/{total}: {profile} ===\n"))
                self._queue.put(("automation_queue_progress", (index, total, profile)))
                config = dict(base_config)
                config["uuid"] = job.get("uuid") or ""
                config["profile"] = job.get("profile") or ""
                config["developerId"] = job.get("developerId") or ""
                config["appId"] = job.get("appId") or ""
                profile_id = str(job.get("uuid") or "").strip()
                browser_type = detect_browser_type(
                    profile=str(job.get("profile") or ""),
                    profile_id=profile_id,
                    explicit=str(job.get("browser_type") or job.get("browser") or ""),
                )
                config["browserProvider"] = browser_type
                self._queue.put(("automation_log", f"Браузер: {browser_label(browser_type)} · Profile ID: {profile_id or '—'}\n"))
                commands: list = []
                force_restart = bool(start_octo)
                # ALWAYS prepare CDP for the selected provider before run/dry-run.
                # Checkbox means "force restart", not "maybe skip browser entirely".
                if browser_type == BROWSER_DOLPHIN:
                    saved_id, _saved_endpoint = read_dolphin_cdp_env()
                    if saved_id and saved_id != profile_id:
                        clear_dolphin_cdp_env()
                        self._queue.put(
                            (
                                "automation_log",
                                f"Смена профиля Dolphin: был {saved_id} → нужен {profile_id}. Старый CDP сброшен.\n",
                            )
                        )
                    ok_attach, attach_detail = ensure_dolphin_attach_ready(profile_id)
                    if ok_attach and not force_restart:
                        self._queue.put(
                            (
                                "automation_log",
                                f"Dolphin уже открыт с CDP именно для {profile_id}: {attach_detail}\n",
                            )
                        )
                    else:
                        try:
                            site = load_config()
                            dolphin_api = site.dolphin_local_api or "http://127.0.0.1:3001/v1.0"
                            dolphin_token = site.dolphin_api_token or ""
                        except Exception:
                            dolphin_api = "http://127.0.0.1:3001/v1.0"
                            dolphin_token = ""
                        restart_flag = "true" if force_restart else "false"
                        self._queue.put(
                            (
                                "automation_log",
                                (
                                    f"Принудительный перезапуск Dolphin профиля {profile_id}...\n"
                                    if force_restart
                                    else (
                                        f"Готовлю CDP для Dolphin профиля {profile_id} "
                                        "(чужой CDP не используем; при need — stop+start этого профиля)...\n"
                                    )
                                ),
                            )
                        )
                        commands.append(
                            {
                                "command": (
                                    f'{npm_command} run dolphin-start -- '
                                    f'--id={profile_id} --local-api={dolphin_api} --auto-restart={restart_flag}'
                                ),
                                "env": {
                                    "BROWSER_PROVIDER": BROWSER_DOLPHIN,
                                    "DOLPHIN_PROFILE_ID": profile_id,
                                    # Never pass a previous console's CDP into start.
                                    "DOLPHIN_CDP_URL": "",
                                    **({"DOLPHIN_API_TOKEN": dolphin_token} if dolphin_token else {}),
                                },
                            }
                        )
                else:
                    self._queue.put(("automation_log", "Готовлю Octo профиль / CDP...\n"))
                    commands.append(
                        {
                            "command": f'{npm_command} run octo-start -- --uuid={profile_id}',
                            "env": {
                                "BROWSER_PROVIDER": BROWSER_OCTO,
                                "OCTO_PROFILE_UUID": profile_id,
                                # Isolate from any previous Dolphin session in .env
                                "DOLPHIN_CDP_URL": "",
                                "DOLPHIN_PROFILE_ID": "",
                            },
                        }
                    )

                # Prepare browser/CDP first (needed both for ID extraction and fill).
                if commands:
                    ok_prep, prep_detail = self._automation_run_commands(commands)
                    if not ok_prep:
                        fail_count += 1
                        self._queue.put(("automation_log", f"\n✗ Не удалось подготовить профиль: {profile}\n{prep_detail}\n"))
                        continue
                    commands = []

                # developerId/appId optional up front — pull from open Play Console tab.
                if not str(config.get("developerId") or "").strip() or not str(config.get("appId") or "").strip():
                    self._queue.put(
                        (
                            "automation_log",
                            "developerId/appId пустые — читаю из открытой вкладки Play Console...\n",
                        )
                    )
                    developer_id, app_id, extract_error = self._automation_extract_ids_via_cdp(job, npm_executable)
                    if extract_error == "stopped" or self._automation_stop_requested:
                        break
                    if not developer_id or not app_id:
                        fail_count += 1
                        self._queue.put(
                            (
                                "automation_log",
                                "\n✗ Нет developerId/appId.\n"
                                "1) Откройте профиль\n"
                                "2) В браузере зайдите в нужное приложение Play Console\n"
                                "3) Нажмите «Заполнить» снова\n"
                                f"Детали: {extract_error}\n",
                            )
                        )
                        continue
                    config["developerId"] = developer_id
                    config["appId"] = app_id
                    job["developerId"] = developer_id
                    job["appId"] = app_id
                    if self._automation_vars:
                        self._queue.put(("automation_fill_ids", (developer_id, app_id, job.get("url") or "")))
                    self._queue.put(
                        (
                            "automation_log",
                            f"ID из Console: developerId={developer_id} · appId={app_id}\n",
                        )
                    )

                config_path = self._automation_write_config(config)
                # Isolated env for the Playwright runner — provider locked to this job.
                run_env = self._automation_runner_env(browser_type, profile_id)
                if bool(config.get("dryRun")):
                    commands.append(
                        {
                            "command": f'{npm_command} run dry-run -- --config={config_path.name}',
                            "env": run_env,
                        }
                    )
                else:
                    commands.append(
                        {
                            "command": f'{npm_command} run run -- --config={config_path.name}{confirm_submit}',
                            "env": run_env,
                        }
                    )
                ok, detail = self._automation_run_commands(commands)
                if detail == "stopped":
                    break
                if ok:
                    ok_count += 1
                    self._queue.put(("automation_log", f"\n✓ Готово: {profile}\n"))
                else:
                    fail_count += 1
                    self._queue.put(("automation_log", f"\n✗ Ошибка: {profile}\n{detail}\n"))
            if self._automation_stop_requested:
                self._queue.put(("automation_done", (False, "Очередь остановлена пользователем.", "stopped")))
            elif fail_count and ok_count:
                self._queue.put(
                    (
                        "automation_done",
                        (False, f"Очередь завершена с ошибками: успешно {ok_count}, ошибок {fail_count} из {total}."),
                    )
                )
            elif fail_count:
                self._queue.put(("automation_done", (False, f"Очередь завершилась с ошибками: {fail_count}/{total}.")))
            else:
                self._queue.put(
                    (
                        "automation_done",
                        (True, f"Очередь готова: {ok_count}/{total}. Проверь логи и скриншоты в папке logs."),
                    )
                )
        except Exception as error:
            if self._automation_stop_requested:
                self._queue.put(("automation_done", (False, "Очередь остановлена пользователем.", "stopped")))
            else:
                self._queue.put(("automation_done", (False, str(error))))
        finally:
            self._automation_process = None

    def _automation_worker(self, commands: list[str]) -> None:
        # Kept for compatibility; queue worker is the primary path.
        try:
            ok, detail = self._automation_run_commands(commands)
            if detail == "stopped" or self._automation_stop_requested:
                self._queue.put(("automation_done", (False, "Автоматизация остановлена пользователем.", "stopped")))
            elif ok:
                self._queue.put(("automation_done", (True, "Готово. Проверь логи и скриншоты в папке logs.")))
            else:
                self._queue.put(("automation_done", (False, detail)))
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
        self._refresh_consoles_bulk_label()
        self.result_count_label.configure(text="· нет данных")
        self.status_label.configure(text="Готово")
        self.quick_stat_label.configure(text="Выберите консоли или проверьте все")
        self._update_stat_cards()


if __name__ == "__main__":
    AppChecker().mainloop()
