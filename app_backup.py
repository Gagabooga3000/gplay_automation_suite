import html
import json
import queue
import re
import subprocess
import threading
import os
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup


CONFIG_PATH = Path("site_config.json")
LEGACY_CONFIG_PATH = Path("config.json")
APP_LINK_RE = re.compile(r"/store/apps/details\?id=([A-Za-z0-9._]+)")
PROFILE_RE = re.compile(r"\b[A-Z0-9][A-Z0-9_-]*_[A-Z]{2}_\d{2}\.\d{2}\.\d{4}\.\d{2}\b")
UUID_RE = re.compile(r"\b(?:[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.IGNORECASE)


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


@dataclass
class CheckResult:
    target: CheckTarget
    status: str
    apps: list[AppInfo]
    details: str
    error: str = ""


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
        or soup.select_one(".fi-resource-app-upload-consoles[wire\\:snapshot]")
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
    if not config.octo_api_token:
        return False, "В config.json не заполнен octo_api_token"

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
        return True, f"Octo API OK ({used_endpoint}). Профилей в аккаунте: {total}"
    return True, f"Octo API OK ({used_endpoint}). Ключ валиден."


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


def parse_consoles(html_text: str, blocked_statuses: list[str]) -> list[CheckTarget]:
    soup = BeautifulSoup(html_text, "html.parser")
    targets: list[CheckTarget] = []

    for row in soup.select("table tbody tr"):
        cells = row.select("td")
        if len(cells) < 6:
            continue

        console_id = cells[1].get_text(" ", strip=True)
        console_text = cells[2].get_text(" ", strip=True)
        upload_status = cells[4].get_text(" ", strip=True)

        if is_blocked_status(upload_status, blocked_statuses):
            continue

        link = next(
            (
                anchor.get("href", "")
                for anchor in cells[2].select("a[href]")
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
            )
        )

    return targets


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


def parse_manual_targets(raw_text: str) -> list[CheckTarget]:
    targets: list[CheckTarget] = []

    for line_number, raw_line in enumerate(raw_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue

        parts = re.split(r"\s+", line, maxsplit=1)
        url = parts[0].strip()
        profile = parts[1].strip() if len(parts) > 1 else f"Строка {line_number}"

        if not url.startswith(("http://", "https://")):
            raise ValueError(f"Строка {line_number}: ссылка должна начинаться с http:// или https://")

        host = urlparse(url).netloc.lower()
        if "play.google.com" not in host:
            raise ValueError(f"Строка {line_number}: это не ссылка Google Play")

        targets.append(CheckTarget(url=url, profile=profile))

    if not targets:
        raise ValueError("Добавьте ссылки вручную или нажмите «Заполнить с сайта»")

    return targets


def fetch_page(url: str) -> str:
    response = make_session().get(url, timeout=25)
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
    try:
        page = fetch_page(target.url)
    except requests.HTTPError as error:
        code = error.response.status_code if error.response is not None else "?"
        return CheckResult(target, "Ошибка", [], "Ссылка не открылась", f"HTTP {code}")
    except requests.RequestException as error:
        return CheckResult(target, "Ошибка", [], "Ссылка не открылась", str(error))
    except Exception as error:
        return CheckResult(target, "Ошибка", [], "Ссылка не открылась", str(error))

    page_error = looks_like_google_play_error(page)
    if page_error:
        return CheckResult(target, "Ошибка", [], "Google Play вернул страницу ошибки", page_error)

    apps = extract_apps(page)
    if apps:
        return CheckResult(target, "Есть", apps, f"Найдено приложений: {len(apps)}", "")

    return CheckResult(target, "Нет", [], "На странице не найдено приложений", "")


class ScrollableFrame(ttk.Frame):
    def __init__(self, container, *args, **kwargs):
        super().__init__(container, *args, **kwargs)
        canvas = tk.Canvas(self, bg="#0f172a", highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        self.scrollable_frame = ttk.Frame(canvas, style="Root.TFrame")

        self.scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(
                scrollregion=canvas.bbox("all")
            )
        )

        canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        # Поддержка колесика мыши
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
            
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

class AppChecker(tk.Tk):
    def __init__(self) -> None:
        super().__init__()

        self.title("Google Play Console Checker")
        self.geometry("1220x760")
        self.minsize(1040, 650)

        self._targets: list[CheckTarget] = []
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._is_busy = False
        self._summary_total = 0
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._console_item_by_id: dict[str, str] = {}
        self._automation_window = None
        self._automation_vars: dict[str, object] = {}
        self._automation_full_description = None
        self._automation_release_notes = None
        self._automation_login_instructions = None
        self._automation_log_text = None

        self._configure_style()
        self._build_ui()

    def _configure_style(self) -> None:
        self.configure(bg="#0f172a")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background="#0f172a", foreground="#e2e8f0")
        style.configure("Root.TFrame", background="#0f172a")
        style.configure("Card.TFrame", background="#111827", relief=tk.FLAT)
        style.configure("Topbar.TFrame", background="#111827", relief=tk.FLAT)
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 22), background="#111827", foreground="#f8fafc")
        style.configure("Muted.TLabel", font=("Segoe UI", 10), background="#111827", foreground="#94a3b8")
        style.configure("CardTitle.TLabel", font=("Segoe UI Semibold", 12), background="#111827", foreground="#f1f5f9")
        style.configure("Stat.TLabel", font=("Segoe UI Semibold", 10), background="#111827", foreground="#cbd5e1")
        style.configure("Summary.TLabel", font=("Segoe UI Semibold", 10), background="#111827", foreground="#93c5fd")

        style.configure(
            "Primary.TButton",
            font=("Segoe UI Semibold", 10),
            padding=(20, 10),
            background="#2563eb",
            foreground="#ffffff",
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "Primary.TButton",
            background=[("active", "#1d4ed8"), ("disabled", "#1e293b")],
            foreground=[("disabled", "#64748b")],
        )
        style.configure(
            "Secondary.TButton",
            font=("Segoe UI Semibold", 10),
            padding=(16, 10),
            background="#1e293b",
            foreground="#f8fafc",
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "Secondary.TButton",
            background=[("active", "#334155"), ("disabled", "#0f172a")],
            foreground=[("disabled", "#475569")],
        )

        style.configure(
            "Treeview",
            rowheight=30,
            background="#111827",
            fieldbackground="#111827",
            foreground="#e2e8f0",
            borderwidth=0,
        )
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9), background="#1e293b", foreground="#e2e8f0")
        style.map("Treeview", background=[("selected", "#1d4ed8")], foreground=[("selected", "#f8fafc")])

        style.configure(
            "Dark.TEntry",
            fieldbackground="#0b1220",
            foreground="#e2e8f0",
            background="#111827",
            insertcolor="#e2e8f0",
            bordercolor="#334155",
            lightcolor="#334155",
            darkcolor="#334155",
        )
        style.map(
            "Dark.TEntry",
            fieldbackground=[("readonly", "#1e293b"), ("disabled", "#1e293b")],
            foreground=[("readonly", "#cbd5e1"), ("disabled", "#64748b")],
        )
        style.configure("Dark.TNotebook", background="#0f172a", borderwidth=0)
        style.configure("Dark.TNotebook.Tab", background="#1e293b", foreground="#cbd5e1", padding=(12, 6))
        style.map("Dark.TNotebook.Tab", background=[("selected", "#2563eb")], foreground=[("selected", "#ffffff")])
        style.configure("Dark.TLabelframe", background="#0f172a", foreground="#e2e8f0")
        style.configure("Dark.TLabelframe.Label", background="#0f172a", foreground="#e2e8f0")

    def _build_ui(self) -> None:
        root = ttk.Frame(self, style="Root.TFrame", padding=16)
        root.pack(fill=tk.BOTH, expand=True)
        root.rowconfigure(2, weight=1)
        root.columnconfigure(0, weight=1)

        topbar = ttk.Frame(root, style="Topbar.TFrame", padding=(16, 14))
        topbar.grid(row=0, column=0, sticky="ew")
        topbar.columnconfigure(0, weight=1)
        topbar.columnconfigure(1, weight=1)

        title_block = ttk.Frame(topbar, style="Topbar.TFrame")
        title_block.grid(row=0, column=0, sticky="w")
        ttk.Label(title_block, text="Google Play Console Checker", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            title_block,
            text="Адаптивный мониторинг консолей: загрузка из CRM, проверка публикации, фильтр исключенных статусов.",
            style="Muted.TLabel",
        ).pack(anchor=tk.W, pady=(2, 0))

        toolbar = ttk.Frame(topbar, style="Topbar.TFrame")
        toolbar.grid(row=0, column=1, sticky="e")

        self.load_button = ttk.Button(toolbar, text="Заполнить с сайта", style="Primary.TButton", command=self.start_load)
        self.load_button.grid(row=0, column=0, padx=(10, 0), pady=(0, 5))

        self.check_button = ttk.Button(toolbar, text="Проверить", style="Primary.TButton", command=self.start_check)
        self.check_button.grid(row=0, column=1, padx=(10, 0), pady=(0, 5))

        self.open_octo_button = ttk.Button(toolbar, text="В Octo", style="Secondary.TButton", command=self.start_open_octo)
        self.open_octo_button.grid(row=0, column=2, padx=(10, 0), pady=(0, 5))

        self.automation_button = ttk.Button(toolbar, text="Автоматизация", style="Primary.TButton", command=self.open_automation_window)
        self.automation_button.grid(row=1, column=0, padx=(10, 0))

        self.check_octo_api_button = ttk.Button(toolbar, text="Octo API", style="Secondary.TButton", command=self.start_check_octo_api)
        self.check_octo_api_button.grid(row=1, column=1, padx=(10, 0))

        self.clear_button = ttk.Button(toolbar, text="Очистить", style="Secondary.TButton", command=self.clear_all)
        self.clear_button.grid(row=1, column=2, padx=(10, 0))

        status_row = ttk.Frame(root, style="Root.TFrame", padding=(2, 8, 2, 8))
        status_row.grid(row=1, column=0, sticky="ew")
        status_row.columnconfigure(0, weight=1)
        status_row.columnconfigure(1, weight=1)
        self.status_label = ttk.Label(status_row, text="Готово", style="Stat.TLabel")
        self.status_label.grid(row=0, column=0, sticky="w")

        self.quick_stat_label = ttk.Label(
            status_row,
            text="Выберите консоли или проверьте все",
            style="Muted.TLabel",
        )
        self.quick_stat_label.grid(row=0, column=1, sticky="e")

        panes = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        panes.grid(row=2, column=0, sticky="nsew")

        left_card = ttk.Frame(panes, style="Card.TFrame", padding=12)
        right_card = ttk.Frame(panes, style="Card.TFrame", padding=12)
        panes.add(left_card, weight=5)
        panes.add(right_card, weight=4)

        ttk.Label(left_card, text="Консоли", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.console_count_label = ttk.Label(left_card, text="Пока нет данных", style="Muted.TLabel")
        self.console_count_label.pack(anchor=tk.W, pady=(0, 8))

        console_columns = ("id", "profile", "uuid", "upload_status", "octo", "url")
        left_table_frame = ttk.Frame(left_card, style="Card.TFrame")
        left_table_frame.pack(fill=tk.BOTH, expand=True)

        self.console_tree = ttk.Treeview(left_table_frame, columns=console_columns, show="headings", selectmode="extended")
        self._setup_tree(self.console_tree, {
            "id": ("ID", 58),
            "profile": ("Профиль", 190),
            "uuid": ("UUID", 220),
            "upload_status": ("Статус", 140),
            "octo": ("Octo", 140),
            "url": ("Ссылка", 360),
        })
        self.console_tree.tag_configure("odd", background="#0f172a")
        self.console_tree.tag_configure("even", background="#111827")
        self._attach_tree_scrollbars(left_table_frame, self.console_tree)

        ttk.Label(right_card, text="Результаты", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.result_count_label = ttk.Label(right_card, text="Справа появится, где вышло приложение и какое именно", style="Muted.TLabel")
        self.result_count_label.pack(anchor=tk.W, pady=(0, 8))

        result_columns = ("profile", "status", "apps", "error", "details")
        right_table_frame = ttk.Frame(right_card, style="Card.TFrame")
        right_table_frame.pack(fill=tk.BOTH, expand=True)

        self.result_tree = ttk.Treeview(right_table_frame, columns=result_columns, show="headings")
        self._setup_tree(self.result_tree, {
            "profile": ("Профиль", 180),
            "status": ("Итог", 70),
            "apps": ("Приложение", 320),
            "error": ("Ошибка ссылки", 190),
            "details": ("Детали", 220),
        })
        self.result_tree.tag_configure("ok", foreground="#047857")
        self.result_tree.tag_configure("missing", foreground="#b91c1c")
        self.result_tree.tag_configure("error", foreground="#b45309")
        self.result_tree.tag_configure("odd", background="#0f172a")
        self.result_tree.tag_configure("even", background="#111827")
        self._attach_tree_scrollbars(right_table_frame, self.result_tree)

        summary_frame = ttk.Frame(right_card, style="Card.TFrame", padding=(0, 8, 0, 0))
        summary_frame.pack(fill=tk.X)
        self.summary_label = ttk.Label(summary_frame, text="Итоги: еще нет проверок", style="Summary.TLabel")
        self.summary_label.pack(anchor=tk.W)

        manual_card = ttk.Frame(root, style="Card.TFrame", padding=12)
        manual_card.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        ttk.Label(manual_card, text="Ручной ввод, если нужно проверить отдельные ссылки", style="CardTitle.TLabel").pack(anchor=tk.W)
        self.input_text = tk.Text(
            manual_card,
            height=4,
            wrap=tk.WORD,
            relief=tk.FLAT,
            bg="#0b1220",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            font=("Segoe UI", 10),
        )
        self.input_text.pack(fill=tk.X, pady=(8, 0))
        self._setup_text_actions()

    def _setup_tree(self, tree: ttk.Treeview, columns: dict[str, tuple[str, int]]) -> None:
        for key, (title, width) in columns.items():
            tree.heading(key, text=title)
            tree.column(key, width=width, anchor=tk.W, stretch=(key in {"url", "apps", "details", "error"}))

    def _attach_tree_scrollbars(self, parent: ttk.Frame, tree: ttk.Treeview) -> None:
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)

        y_scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview)
        x_scroll = ttk.Scrollbar(parent, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")

    def _setup_text_actions(self) -> None:
        self.context_menu = tk.Menu(self, tearoff=False)
        self.context_menu.add_command(label="Вырезать", command=lambda: self.input_text.event_generate("<<Cut>>"))
        self.context_menu.add_command(label="Копировать", command=lambda: self.input_text.event_generate("<<Copy>>"))
        self.context_menu.add_command(label="Вставить", command=self._paste_into_input)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Выделить все", command=self._select_all_input)

        self.input_text.bind("<Button-3>", self._show_context_menu)
        self.input_text.bind("<Control-v>", self._paste_into_input)
        self.input_text.bind("<Control-V>", self._paste_into_input)
        self.input_text.bind("<Shift-Insert>", self._paste_into_input)
        self.input_text.bind("<Control-a>", self._select_all_input)
        self.input_text.bind("<Control-A>", self._select_all_input)
        self.input_text.bind("<Control-KeyPress>", self._handle_control_keypress)

    def _show_context_menu(self, event: tk.Event) -> str:
        self.input_text.focus_set()
        self.context_menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def _paste_into_input(self, event: tk.Event | None = None) -> str:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return "break"

        try:
            self.input_text.delete(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            pass

        self.input_text.insert(tk.INSERT, text)
        return "break"

    def _select_all_input(self, event: tk.Event | None = None) -> str:
        self.input_text.tag_add(tk.SEL, "1.0", tk.END)
        self.input_text.mark_set(tk.INSERT, "1.0")
        self.input_text.see(tk.INSERT)
        return "break"

    def _handle_control_keypress(self, event: tk.Event) -> str | None:
        if event.keycode == 86:
            return self._paste_into_input(event)
        if event.keycode == 65:
            return self._select_all_input(event)
        return None

    def _bind_clipboard_entry(self, entry: tk.Entry, *, readonly: bool = False) -> None:
        def paste(_event: tk.Event | None = None) -> str:
            if readonly:
                return "break"
            try:
                text = self.clipboard_get()
            except tk.TclError:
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
            if event.keycode == 86 and not readonly:
                return paste(event)
            if event.keycode == 65:
                return select_all(event)
            if event.keycode == 67:
                return copy(event)
            if event.keycode == 88 and not readonly:
                return cut(event)
            return None

        entry.bind("<Control-v>", paste)
        entry.bind("<Control-V>", paste)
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
            try:
                text = self.clipboard_get()
            except tk.TclError:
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
            if event.keycode == 86 and not readonly:
                return paste(event)
            if event.keycode == 65:
                return select_all(event)
            if event.keycode == 67:
                return copy(event)
            if event.keycode == 88 and not readonly:
                return cut(event)
            return None

        text_widget.bind("<Control-v>", paste)
        text_widget.bind("<Control-V>", paste)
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
        self.load_button.configure(state=state)
        self.check_button.configure(state=state)
        self.open_octo_button.configure(state=state)
        self.automation_button.configure(state=state)
        self.check_octo_api_button.configure(state=state)
        self.clear_button.configure(state=state)
        self.status_label.configure(text=text)

    def start_load(self) -> None:
        if self._is_busy:
            return

        self.set_busy(True, "Вхожу в CRM и загружаю консоли...")
        self.console_tree.delete(*self.console_tree.get_children())
        self.result_tree.delete(*self.result_tree.get_children())
        self._targets = []

        threading.Thread(target=self._load_worker, daemon=True).start()
        self.after(100, self._poll_queue)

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

        self.result_tree.delete(*self.result_tree.get_children())
        self._summary_total = len(targets)
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._update_summary_label()
        self.set_busy(True, f"Проверка: 0/{len(targets)}")
        threading.Thread(target=self._check_worker, args=(targets,), daemon=True).start()
        self.after(100, lambda: self._poll_queue(total=len(targets), done=0))

    def start_open_octo(self) -> None:
        if self._is_busy:
            return

        if not self._targets:
            messagebox.showerror("Ошибка", "Сначала загрузите консоли кнопкой «Заполнить с сайта»")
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
        selected_ids = self.console_tree.selection()
        if selected_ids:
            selected_console_ids = {str(self.console_tree.item(item_id, "values")[0]) for item_id in selected_ids}
            return [target for target in self._targets if target.console_id in selected_console_ids]

        if self._targets:
            return self._targets

        return parse_manual_targets(self.input_text.get("1.0", tk.END))

    def _check_worker(self, targets: list[CheckTarget]) -> None:
        for target in targets:
            self._queue.put(("check_result", check_target(target)))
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
        while True:
            try:
                event, payload = self._queue.get_nowait()
            except queue.Empty:
                break

            if event == "load_done":
                targets = payload
                self._targets = targets
                self._fill_consoles(targets)
                self.set_busy(False, f"Загружено консолей: {len(targets)}")
                return

            if event == "check_result":
                done += 1
                self._add_result(payload)
                self.status_label.configure(text=f"Проверка: {done}/{total}")
                self.result_count_label.configure(text=f"Проверено: {done}/{total}")
                self.quick_stat_label.configure(text=f"Прогресс: {done}/{total}")

            if event == "check_done":
                self.set_busy(False, f"Готово: {done}/{total}")
                return

            if event == "octo_result":
                done += 1
                console_id, status, details = payload
                self._update_octo_status(console_id, status, details)
                self.status_label.configure(text=f"Открываю в Octo: {done}/{total}")
                self.quick_stat_label.configure(text=f"Открыто: {done}/{total}")

            if event == "octo_start":
                console_id, status, details = payload
                self._update_octo_status(console_id, status, details)

            if event == "octo_done":
                self.set_busy(False, f"Octo: готово {done}/{total}")
                return

            if event == "octo_api_done":
                ok, message = payload
                self.set_busy(False, "Готово")
                if ok:
                    self.quick_stat_label.configure(text=message)
                    messagebox.showinfo("Octo API", message)
                else:
                    self.quick_stat_label.configure(text=message)
                    messagebox.showerror("Octo API", message)
                return

            if event == "automation_log":
                self._append_automation_log(str(payload))

            if event == "automation_done":
                ok, message = payload
                self.set_busy(False, "Автоматизация завершена" if ok else "Автоматизация завершилась с ошибкой")
                self._append_automation_log("\n" + message + "\n")
                if ok:
                    messagebox.showinfo("Автоматизация", message)
                else:
                    messagebox.showerror("Автоматизация", message)
                return

            if event == "error":
                self.set_busy(False, "Ошибка")
                messagebox.showerror("Ошибка", str(payload))
                return

        self.after(100, lambda: self._poll_queue(total=total, done=done))

    def _fill_consoles(self, targets: list[CheckTarget]) -> None:
        self.console_tree.delete(*self.console_tree.get_children())
        self.input_text.delete("1.0", tk.END)
        self._console_item_by_id.clear()

        for target in targets:
            row_index = len(self.console_tree.get_children())
            stripe_tag = "even" if row_index % 2 == 0 else "odd"
            item_id = self.console_tree.insert(
                "",
                tk.END,
                values=(
                    target.console_id,
                    target.profile,
                    target.uuid,
                    target.upload_status,
                    target.octo_status,
                    target.url,
                ),
                tags=(stripe_tag,),
            )
            self._console_item_by_id[target.console_id] = item_id
            self.input_text.insert(tk.END, f"{target.url}\t{target.profile}\n")

        self.console_count_label.configure(text=f"Показано: {len(targets)} без статусов бан/апел/повт. апел")
        self.result_count_label.configure(text="Нажмите «Проверить», чтобы увидеть приложения справа")
        self.quick_stat_label.configure(text=f"Загружено консолей: {len(targets)}")

    def _update_octo_status(self, console_id: str, status: str, details: str) -> None:
        item_id = self._console_item_by_id.get(console_id)
        if not item_id:
            return
        values = list(self.console_tree.item(item_id, "values"))
        if len(values) >= 5:
            target = next((t for t in self._targets if t.console_id == console_id), None)
            if target:
                values[2] = target.uuid
            values[4] = f"{status}: {details}"
            self.console_tree.item(item_id, values=values)

    def _add_result(self, result: CheckResult) -> None:
        tag = "ok" if result.status == "Есть" else "missing" if result.status == "Нет" else "error"
        if tag == "ok":
            self._summary_with_apps += 1
        elif tag == "missing":
            self._summary_without_apps += 1
        else:
            self._summary_errors += 1
        self._update_summary_label()

        app_text = "; ".join(f"{app.name} ({app.package_id})" for app in result.apps) or "—"
        row_index = len(self.result_tree.get_children())
        stripe_tag = "even" if row_index % 2 == 0 else "odd"
        self.result_tree.insert(
            "",
            tk.END,
            values=(result.target.profile, result.status, app_text, result.error or "—", result.details),
            tags=(tag, stripe_tag),
        )

    def _update_summary_label(self) -> None:
        if self._summary_total == 0:
            self.summary_label.configure(text="Итоги: еще нет проверок")
            return

        self.summary_label.configure(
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
            return

        selected = self._selected_target_for_automation()
        win = tk.Toplevel(self)
        win.title("Google Play Автоматизация")
        win.geometry("980x820")
        win.minsize(900, 720)
        win.configure(bg="#0f172a")
        self._automation_window = win
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_automation_window())

        root = ttk.Frame(win, style="Root.TFrame", padding=12)
        root.pack(fill=tk.BOTH, expand=True)
        root.rowconfigure(1, weight=1)
        root.columnconfigure(0, weight=1)

        header = ttk.Frame(root, style="Card.TFrame", padding=10)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="Автоматизация выбранной консоли", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
        target_text = "Консоль не выбрана" if selected is None else f"#{selected.console_id} · {selected.profile} · UUID {selected.uuid}"
        ttk.Label(header, text=target_text, style="Muted.TLabel").grid(row=1, column=0, columnspan=2, sticky="w", pady=(3, 0))

        notebook = ttk.Notebook(root, style="Dark.TNotebook")
        notebook.grid(row=1, column=0, sticky="nsew")

        basic_scroll = ScrollableFrame(notebook)
        listing_scroll = ScrollableFrame(notebook)
        release_scroll = ScrollableFrame(notebook)
        
        basic = basic_scroll.scrollable_frame
        listing = listing_scroll.scrollable_frame
        release = release_scroll.scrollable_frame
        
        # Задаем отступы
        for f in (basic, listing, release):
            f.configure(padding=12)

        logs = ttk.Frame(notebook, style="Root.TFrame", padding=12)
        notebook.add(basic_scroll, text="1. Основные настройки")
        notebook.add(listing_scroll, text="2. Оформление (Store listing)")
        notebook.add(release_scroll, text="3. Сборка (AAB / Релиз)")
        notebook.add(logs, text="Логи выполнения")

        self._automation_vars = {}

        def sv(name: str, value: str = "") -> tk.StringVar:
            var = tk.StringVar(win, value=value)
            self._automation_vars[name] = var
            return var

        def bv(name: str, value: bool = False) -> tk.BooleanVar:
            var = tk.BooleanVar(win, value=value)
            self._automation_vars[name] = var
            return var

        uuid_value = selected.uuid if selected and selected.uuid != "—" else ""
        profile_value = selected.profile if selected else ""
        sv("uuid", uuid_value)
        sv("profile", profile_value)
        sv("developerId", "")
        sv("appId", "")
        sv("consoleUrl", "")
        sv("privacyPolicyUrl", "https://example.com/privacy")
        sv("contactEmail", "support@example.com")
        sv("storeCategory", "Tools")
        sv("storeWebsite", "")
        sv("storePhone", "")
        sv("contentRatingEmail", "support@example.com")
        sv("contentRatingCategory", "All Other App Types")

        # Policy toggles. False means the common safe "No" preset.
        bv("sectionPrivacy", True)
        bv("sectionAppAccess", True)
        bv("sectionAds", True)
        bv("sectionContentRating", True)
        bv("sectionTargetAudience", True)
        bv("sectionDataSafety", True)
        bv("sectionGovernment", True)
        bv("sectionFinance", True)
        bv("sectionAdId", True)
        bv("sectionHealth", True)
        bv("sectionStoreSettings", True)
        bv("sectionStoreListing", True)
        bv("sectionReleaseUpload", False)
        bv("dryRun", True)
        bv("screenshots", True)
        bv("containsAds", False)
        bv("requiresLogin", False)
        bv("collectsData", False)
        bv("dataSafetySkip", True)
        bv("governmentApp", False)
        bv("financialFeatures", False)
        sv("financialSelectedFeatures", "")
        bv("usesAdId", False)
        bv("healthFeatures", False)
        sv("healthSelectedFeatures", "")
        bv("age_13_15", False)
        bv("age_16_17", False)
        bv("age_18", True)
        bv("appealsToChildren", False)
        bv("restrictMinors", False)
        bv("contentRatingAllNo", True)
        bv("startOcto", True)
        bv("saveRelease", False)
        bv("releaseSubmit", False)
        sv("loginUsername", "")
        sv("loginPassword", "")

        # Store listing vars.
        sv("appName", "")
        sv("shortDescription", "")
        sv("iconPath", "")
        sv("featureGraphicPath", "")
        sv("phoneScreenshots", "")
        sv("sevenInchScreenshots", "")
        sv("tenInchScreenshots", "")

        # Release vars.
        sv("track", "internal-testing")
        sv("aabPath", "")
        sv("releaseName", "")

        def add_entry(parent, row, label, name, width=58, readonly=False):
            ttk.Label(parent, text=label, style="Stat.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            entry = tk.Entry(
                parent,
                textvariable=self._automation_vars[name],
                width=width,
                bg="#0b1220",
                fg="#e2e8f0",
                insertbackground="#e2e8f0",
                relief=tk.FLAT,
                highlightthickness=1,
                highlightbackground="#334155",
                highlightcolor="#2563eb",
                readonlybackground="#1e293b",
                disabledbackground="#1e293b",
                disabledforeground="#64748b",
            )
            if readonly:
                entry.configure(state="readonly")
            entry.grid(row=row, column=1, sticky="ew", padx=(8, 0), pady=4)
            self._bind_clipboard_entry(entry, readonly=readonly)
            return entry

        def add_check(parent, row, text, name, col=0, colspan=1):
            chk = ttk.Checkbutton(parent, text=text, variable=self._automation_vars[name])
            chk.grid(row=row, column=col, columnspan=colspan, sticky="w", pady=3)
            return chk

        basic.columnconfigure(1, weight=1)
        add_entry(basic, 0, "Octo UUID", "uuid")
        add_entry(basic, 1, "Профиль", "profile", readonly=True)
        add_entry(basic, 2, "Ссылка на Play Console", "consoleUrl")
        ttk.Button(basic, text="Взять ID из URL", style="Secondary.TButton", command=self._automation_parse_console_url).grid(row=2, column=2, padx=(8, 0))
        add_entry(basic, 3, "ID Разработчика", "developerId")
        add_entry(basic, 4, "ID Приложения", "appId")
        add_entry(basic, 5, "Ссылка на Политику Конфиденциальности", "privacyPolicyUrl")
        add_entry(basic, 6, "Email для связи", "contactEmail")
        add_entry(basic, 7, "Категория", "storeCategory")
        add_entry(basic, 8, "Email для возрастного рейтинга", "contentRatingEmail")
        add_entry(basic, 9, "Категория рейтинга", "contentRatingCategory")
        add_entry(basic, 10, "Сайт (необязательно)", "storeWebsite")
        add_entry(basic, 11, "Телефон (необязательно)", "storePhone")

        policy_frame = ttk.LabelFrame(basic, text="Разделы для запуска (галочка = запускать)", padding=10, style="Dark.TLabelframe")
        policy_frame.grid(row=12, column=0, columnspan=3, sticky="ew", pady=(15, 0))
        for i, (text, name) in enumerate([
            ("Privacy policy", "sectionPrivacy"), ("App access", "sectionAppAccess"), ("Ads", "sectionAds"),
            ("Content rating", "sectionContentRating"), ("Target audience", "sectionTargetAudience"), ("Data safety", "sectionDataSafety"),
            ("Government", "sectionGovernment"), ("Financial", "sectionFinance"), ("Advertising ID", "sectionAdId"),
            ("Health", "sectionHealth"), ("Store settings", "sectionStoreSettings"), ("Store listing", "sectionStoreListing"),
            ("Release upload", "sectionReleaseUpload"),
        ]):
            add_check(policy_frame, i // 3, text, name, i % 3)

        answers = ttk.LabelFrame(basic, text="Ответы для шаблона (галочка = Yes / Включено)", padding=10, style="Dark.TLabelframe")
        answers.grid(row=13, column=0, columnspan=3, sticky="ew", pady=(15, 0))
        for i, (text, name) in enumerate([
            ("Есть реклама", "containsAds"), ("Нужен логин", "requiresLogin"), ("Собирает данные", "collectsData"),
            ("Гос. приложение", "governmentApp"), ("Финансовые функции", "financialFeatures"), ("Использует Advertising ID", "usesAdId"),
            ("Функции здоровья", "healthFeatures"), ("Ограничить для несовершеннолетних", "restrictMinors"), ("Пропустить Data Safety", "dataSafetySkip"),
            ("Привлекает детей", "appealsToChildren"), ("Возрастной рейтинг везде 'Нет'", "contentRatingAllNo"),
        ]):
            add_check(answers, i // 3, text, name, i % 3)

        age = ttk.LabelFrame(basic, text="Целевая аудитория (Возраст)", padding=10, style="Dark.TLabelframe")
        age.grid(row=14, column=0, columnspan=3, sticky="ew", pady=(15, 0))
        add_check(age, 0, "13-15 лет", "age_13_15", 0)
        add_check(age, 0, "16-17 лет", "age_16_17", 1)
        add_check(age, 0, "18 лет и старше", "age_18", 2)

        login_frame = ttk.LabelFrame(basic, text="Если требуется логин (App access = login required)", padding=10, style="Dark.TLabelframe")
        login_frame.grid(row=15, column=0, columnspan=3, sticky="ew", pady=(15, 0))
        login_frame.columnconfigure(1, weight=1)
        add_entry(login_frame, 0, "Логин/Email", "loginUsername")
        add_entry(login_frame, 1, "Пароль", "loginPassword")
        add_entry(login_frame, 2, "Финансовые функции (;)", "financialSelectedFeatures")
        add_entry(login_frame, 3, "Функции здоровья (;)", "healthSelectedFeatures")
        ttk.Label(login_frame, text="Инструкция для входа", style="Stat.TLabel").grid(row=4, column=0, sticky="nw", pady=4)
        self._automation_login_instructions = tk.Text(
            login_frame,
            height=4,
            wrap=tk.WORD,
            bg="#0b1220",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#334155",
            highlightcolor="#2563eb",
        )
        self._automation_login_instructions.grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=4)
        self._bind_clipboard_text(self._automation_login_instructions)

        listing.columnconfigure(1, weight=1)
        add_entry(listing, 0, "Название приложения", "appName")
        add_entry(listing, 1, "Краткое описание", "shortDescription")
        ttk.Label(listing, text="Полное описание", style="Stat.TLabel").grid(row=2, column=0, sticky="nw", pady=4)
        self._automation_full_description = tk.Text(listing, height=9, wrap=tk.WORD, bg="#0b1220", fg="#e2e8f0", insertbackground="#e2e8f0", relief=tk.FLAT)
        self._automation_full_description.grid(row=2, column=1, sticky="nsew", padx=(8, 0), pady=4)
        self._bind_clipboard_text(self._automation_full_description)
        listing.rowconfigure(2, weight=1)

        def add_file(parent, row, label, name, multi=False):
            add_entry(parent, row, label, name)
            def browse():
                if multi:
                    files = filedialog.askopenfilenames(title=label)
                    if files:
                        self._automation_vars[name].set(";".join(files))
                else:
                    file = filedialog.askopenfilename(title=label)
                    if file:
                        self._automation_vars[name].set(file)
            ttk.Button(parent, text="Выбрать", style="Secondary.TButton", command=browse).grid(row=row, column=2, padx=(8, 0), pady=4)

        add_file(listing, 3, "Иконка 512x512", "iconPath")
        add_file(listing, 4, "Баннер для стора", "featureGraphicPath")
        add_file(listing, 5, "Скриншоты для телефона", "phoneScreenshots", multi=True)
        add_file(listing, 6, "Скриншоты для планшета 7\"", "sevenInchScreenshots", multi=True)
        add_file(listing, 7, "Скриншоты для планшета 10\"", "tenInchScreenshots", multi=True)

        release.columnconfigure(1, weight=1)
        add_entry(release, 0, "Трек релиза", "track")
        add_file(release, 1, "Файл AAB", "aabPath")
        add_entry(release, 2, "Название релиза", "releaseName")
        ttk.Label(release, text="Что нового (Release notes)", style="Stat.TLabel").grid(row=3, column=0, sticky="nw", pady=4)
        self._automation_release_notes = tk.Text(release, height=7, wrap=tk.WORD, bg="#0b1220", fg="#e2e8f0", insertbackground="#e2e8f0", relief=tk.FLAT)
        self._automation_release_notes.grid(row=3, column=1, sticky="nsew", padx=(8, 0), pady=4)
        self._bind_clipboard_text(self._automation_release_notes)
        add_check(release, 4, "Сохранить/Отправить релиз после загрузки", "saveRelease", 1)
        add_check(release, 5, "Submit - подтвердить релиз в ревью (опасно)", "releaseSubmit", 1)
        release.rowconfigure(3, weight=1)

        self._automation_log_text = tk.Text(logs, height=18, wrap=tk.WORD, bg="#020617", fg="#e2e8f0", insertbackground="#e2e8f0", relief=tk.FLAT)
        self._automation_log_text.pack(fill=tk.BOTH, expand=True)
        self._bind_clipboard_text(self._automation_log_text, readonly=True)

        bottom = ttk.Frame(root, style="Root.TFrame", padding=(0, 10, 0, 0))
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)

        options_frame = ttk.Frame(bottom, style="Root.TFrame")
        options_frame.grid(row=0, column=0, sticky="w", pady=(0, 10))
        ttk.Checkbutton(options_frame, text="Авто-запуск Octo профиля", variable=self._automation_vars["startOcto"]).pack(side=tk.LEFT)
        ttk.Checkbutton(options_frame, text="Режим тестирования (Dry-run)", variable=self._automation_vars["dryRun"]).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Checkbutton(options_frame, text="Делать скриншоты", variable=self._automation_vars["screenshots"]).pack(side=tk.LEFT, padx=(12, 0))

        buttons_frame = ttk.Frame(bottom, style="Root.TFrame")
        buttons_frame.grid(row=1, column=0, sticky="e")
        ttk.Button(buttons_frame, text="Загрузить шаблон", style="Secondary.TButton", command=self._automation_load_template).pack(side=tk.LEFT)
        ttk.Button(buttons_frame, text="Сохранить шаблон", style="Secondary.TButton", command=self._automation_save_template).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons_frame, text="Запустить автоматизацию", style="Primary.TButton", command=self._automation_start_from_ui).pack(side=tk.LEFT, padx=(8, 0))

        default_template = Path("automation_config.json")
        if default_template.exists():
            try:
                self._automation_apply_config(json.loads(default_template.read_text(encoding="utf-8")), preserve_console=True)
            except Exception:
                pass

    def _close_automation_window(self) -> None:
        if self._automation_window is not None and self._automation_window.winfo_exists():
            self._automation_window.destroy()
        self._automation_window = None
        self._automation_log_text = None
        self._automation_login_instructions = None

    def _selected_target_for_automation(self) -> CheckTarget | None:
        selected_ids = self.console_tree.selection()
        if len(selected_ids) == 1:
            console_id = str(self.console_tree.item(selected_ids[0], "values")[0])
            return next((target for target in self._targets if target.console_id == console_id), None)
        return None

    def _automation_parse_console_url(self) -> None:
        value = self._automation_vars.get("consoleUrl").get().strip()
        match = re.search(r"/developers/(\d+)/app/(\d+)", value)
        if not match:
            messagebox.showerror("URL", "Вставь URL вида https://play.google.com/console/.../developers/<developerId>/app/<appId>/...")
            return
        self._automation_vars["developerId"].set(match.group(1))
        self._automation_vars["appId"].set(match.group(2))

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
            "developerId": v["developerId"].get().strip(),
            "appId": v["appId"].get().strip(),
            "dryRun": dry_run,
            "screenshots": bool(v["screenshots"].get()),
            "stopOnError": True,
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
        )
        if not file:
            return
        Path(file).write_text(json.dumps(self._automation_config_from_ui(), ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("Шаблон", "Шаблон сохранён")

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
        )
        if not file:
            return
        try:
            data = json.loads(Path(file).read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            messagebox.showerror("Шаблон", f"Неверный JSON: {error}")
            return
        if not isinstance(data, dict):
            messagebox.showerror("Шаблон", "Файл шаблона должен содержать JSON-объект")
            return
        self._automation_apply_config(data, preserve_console=True)
        messagebox.showinfo("Шаблон", f"Шаблон загружен:\n{Path(file).name}")

    def _automation_start_from_ui(self) -> None:
        if self._is_busy:
            return
        v = self._automation_vars
        if not v.get("developerId") or not v["developerId"].get().strip() or not v["appId"].get().strip():
            messagebox.showerror("Автоматизация", "Заполни developerId и appId. Их можно взять из URL Play Console кнопкой парсинга.")
            return
        config_path = self._automation_write_config()
        uuid = v["uuid"].get().strip()
        commands = []
        if bool(v["startOcto"].get()):
            if not uuid:
                messagebox.showerror("Автоматизация", "Нет Octo UUID для запуска профиля")
                return
            commands.append(f'npm run octo-start -- --uuid={uuid}')
        if bool(v["dryRun"].get()):
            commands.append(f'npm run dry-run -- --config={config_path.name}')
        else:
            if not messagebox.askyesno("Реальный запуск", "Dry-run выключен. Бот будет сохранять изменения в Google Play Console. Запустить?"):
                return
            commands.append(f'npm run run -- --config={config_path.name}')
        self._append_automation_log("\n=== START ===\n")
        self.set_busy(True, "Автоматизация выполняется...")
        threading.Thread(target=self._automation_worker, args=(commands,), daemon=True).start()
        self.after(100, self._poll_queue)

    def _automation_worker(self, commands: list[str]) -> None:
        try:
            for command in commands:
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
                assert process.stdout is not None
                for line in process.stdout:
                    self._queue.put(("automation_log", line))
                code = process.wait()
                if code != 0:
                    self._queue.put(("automation_done", (False, f"Команда завершилась с кодом {code}: {command}")))
                    return
            self._queue.put(("automation_done", (True, "Готово. Проверь логи и скриншоты в папке logs.")))
        except Exception as error:
            self._queue.put(("automation_done", (False, str(error))))

    def _append_automation_log(self, text: str) -> None:
        if self._automation_log_text is not None and self._automation_log_text.winfo_exists():
            self._automation_log_text.insert(tk.END, text)
            self._automation_log_text.see(tk.END)
        else:
            print(text, end="")

    def clear_all(self) -> None:
        if self._is_busy:
            return

        self._targets = []
        self._console_item_by_id.clear()
        self.console_tree.delete(*self.console_tree.get_children())
        self.result_tree.delete(*self.result_tree.get_children())
        self.input_text.delete("1.0", tk.END)
        self._summary_total = 0
        self._summary_with_apps = 0
        self._summary_without_apps = 0
        self._summary_errors = 0
        self._update_summary_label()
        self.console_count_label.configure(text="Пока нет данных")
        self.result_count_label.configure(text="Справа появится, где вышло приложение и какое именно")
        self.status_label.configure(text="Готово")
        self.quick_stat_label.configure(text="Выберите консоли или проверьте все")


if __name__ == "__main__":
    AppChecker().mainloop()
