"""Browser provider helpers: Octo vs Dolphin Anty from CRM + Local API."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

ENV_PATH = Path(".env")
DEFAULT_ONBOARDING_EXTENSION = Path.home() / "Documents" / "FARM" / "dolphin-onboarding"

BROWSER_OCTO = "octo"
BROWSER_DOLPHIN = "dolphin"

QUICK_SITE_URLS = (
    "https://app-privacy-policy-generator.firebaseapp.com/",
    "https://myaccount.google.com/",
)
APP_PASSWORDS_URL = "https://myaccount.google.com/apppasswords"

DOLPHIN_ID_RE = re.compile(r"^\d{3,}$")
OCTO_UUID_RE = re.compile(r"^[0-9a-f]{32}$", re.IGNORECASE)


def normalize_browser_type(value: str | None) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return BROWSER_OCTO
    if text in {"dolphin", "dolphin anty", "dolphin_anty", "anty", "dolf"}:
        return BROWSER_DOLPHIN
    if text in {"octo", "octobrowser", "octo browser"}:
        return BROWSER_OCTO
    if "dolphin" in text or "anty" in text or text.startswith("dolf"):
        return BROWSER_DOLPHIN
    if "octo" in text:
        return BROWSER_OCTO
    return BROWSER_OCTO


def infer_browser_from_profile(profile: str) -> str:
    name = str(profile or "").strip().upper()
    if name.startswith("DOLF"):
        return BROWSER_DOLPHIN
    return BROWSER_OCTO


def detect_browser_from_profile_id(profile_id: str) -> str:
    """Infer provider from ID shape: Dolphin numeric vs Octo 32-hex UUID."""
    text = str(profile_id or "").strip()
    if not text or text == "—":
        return ""
    if DOLPHIN_ID_RE.match(text):
        return BROWSER_DOLPHIN
    cleaned = text.replace("-", "").lower()
    if OCTO_UUID_RE.match(cleaned):
        return BROWSER_OCTO
    return ""


def detect_browser_type(
    *,
    profile: str = "",
    profile_id: str = "",
    browser_cell_text: str = "",
    page_html: str = "",
    explicit: str = "",
) -> str:
    # Strongest signal: ID format (numeric Dolphin vs 32-hex Octo).
    by_id = detect_browser_from_profile_id(profile_id)
    if by_id:
        return by_id

    if explicit and str(explicit).strip():
        normalized = normalize_browser_type(explicit)
        # Don't let a stale "octo" override a Dolphin-looking profile name later —
        # only trust explicit when it is a real non-default choice OR no better signal.
        if normalized == BROWSER_DOLPHIN:
            return BROWSER_DOLPHIN

    cell = str(browser_cell_text or "").strip()
    if cell:
        return normalize_browser_type(cell)

    html = str(page_html or "")
    if html:
        lowered = html.lower()
        dolphin_hits = len(re.findall(r"dolphin(?:\s*anty)?", lowered))
        octo_hits = len(re.findall(r"\bocto\b", lowered))
        # Prefer explicit labeled profile id blocks over filter chrome noise.
        if re.search(r"dolphin(?:\s*anty)?\s*(?:id|uuid|profile)", lowered):
            return BROWSER_DOLPHIN
        if re.search(r"octo\s*(?:id|uuid|profile)", lowered):
            return BROWSER_OCTO
        if dolphin_hits > octo_hits and dolphin_hits > 0:
            return BROWSER_DOLPHIN

    if explicit and str(explicit).strip():
        return normalize_browser_type(explicit)

    return infer_browser_from_profile(profile)


def extract_browser_from_row(row) -> str:
    """Read CRM browser column when present (`data-column=\"browser\"`)."""
    if row is None:
        return ""
    cell = row.select_one('td[data-column="browser"], td[data-column="antidetect_browser"]')
    if cell is None:
        return ""
    return cell.get_text(" ", strip=True)


def extract_dolphin_id_from_page(page_html: str) -> str:
    if not page_html:
        return "—"

    patterns = [
        r"Dolphin(?:\s*Anty)?\s*ID:\s*(\d{3,})\b",
        r"Dolphin(?:\s*Anty)?\s*UUID:\s*(\d{3,})\b",
        r"Profile ID Dolphin[\s\S]{0,300}?<code[^>]*>\s*(\d{3,})\s*</code>",
        r"Dolphin(?:\s*Anty)?:\s*(\d{3,})\b",
        r"dolphin[_-]?(?:anty[_-]?)?(?:id|profile[_-]?id)['\"]?\s*[:=]\s*['\"]?(\d{3,})",
        r"copyRegistrationField\('(\d{3,})'\)",
    ]
    for pattern in patterns:
        match = re.search(pattern, page_html, re.IGNORECASE)
        if match:
            return match.group(1)

    text = BeautifulSoup(page_html, "html.parser").get_text("\n", strip=True)
    for pattern in (
        r"Dolphin(?:\s*Anty)?\s*ID:\s*(\d{3,})",
        r"Dolphin(?:\s*Anty)?:\s*(\d{3,})",
        r"Profile ID Dolphin\s*(\d{3,})",
        r"Profile ID\s+(\d{6,})\s+already running",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1)

    return "—"


def normalize_profile_id(value: str, browser_type: str = BROWSER_OCTO) -> str:
    text = str(value or "").strip()
    if not text or text == "—":
        return "—"
    provider = normalize_browser_type(browser_type)
    if provider == BROWSER_DOLPHIN:
        digits = re.sub(r"\D", "", text)
        return digits if DOLPHIN_ID_RE.match(digits) else "—"
    cleaned = text.replace("-", "").lower()
    return cleaned if OCTO_UUID_RE.match(cleaned) else "—"


def is_valid_profile_id(value: str, browser_type: str = BROWSER_OCTO) -> bool:
    return normalize_profile_id(value, browser_type) != "—"


def dolphin_local_base(local_api: str) -> str:
    base = str(local_api or "http://127.0.0.1:3001/v1.0").rstrip("/")
    # Accept either full base or bare host:port.
    if base.endswith("/browser_profiles") or "/browser_profiles/" in base:
        base = re.sub(r"/browser_profiles(?:/.*)?$", "", base)
    if not re.search(r"/v\d+(?:\.\d+)?$", base):
        base = f"{base}/v1.0"
    return base


def _dolphin_error_text(data: Any, response: requests.Response | None = None) -> str:
    if isinstance(data, dict):
        err_obj = data.get("errorObject") if isinstance(data.get("errorObject"), dict) else {}
        for key in ("error", "message", "errorMessage", "text"):
            value = data.get(key) or err_obj.get(key)
            if value:
                return str(value)
        code = data.get("code") or err_obj.get("code")
        if code:
            return str(code)
    if response is not None:
        return str(response.text or response.reason or f"HTTP {response.status_code}")
    return "unknown error"


def _dolphin_already_running(detail: str, data: Any = None) -> bool:
    text = f"{detail} {data}".lower()
    return any(
        marker in text
        for marker in (
            "already running",
            "already started",
            "already_started",
            "e_browser_run_duplicate",
            "duplicate",
        )
    )


def ensure_dolphin_auth(
    local_api: str,
    token: str,
    timeout: float = 15.0,
    session: requests.Session | None = None,
) -> tuple[bool, str]:
    if not token.strip():
        return True, "token skipped"
    url = f"{dolphin_local_base(local_api)}/auth/login-with-token"
    client = session or requests
    try:
        response = client.post(url, json={"token": token.strip()}, timeout=timeout)
        data = response.json() if response.content else {}
        if response.status_code >= 400 or data.get("success") is False:
            detail = _dolphin_error_text(data, response)
            return False, f"HTTP {response.status_code}: {detail}"
        return True, "authorized"
    except Exception as error:
        return False, str(error)


def extract_dolphin_endpoint(payload: Any) -> str:
    """Build CDP URL from Dolphin start/profile response (port + wsEndpoint)."""
    if not isinstance(payload, dict):
        return ""
    nested = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    automation = payload.get("automation") or (nested.get("automation") if isinstance(nested, dict) else {}) or {}
    if not isinstance(automation, dict):
        automation = {}
    port = automation.get("port") or payload.get("port") or nested.get("port")
    ws_endpoint = (
        automation.get("wsEndpoint")
        or automation.get("ws_endpoint")
        or payload.get("wsEndpoint")
        or nested.get("wsEndpoint")
        or ""
    )
    ws_text = str(ws_endpoint or "").strip()
    if ws_text.startswith(("ws://", "wss://", "http://", "https://")):
        return ws_text
    if port and ws_text:
        path = ws_text if ws_text.startswith("/") else f"/{ws_text}"
        return f"ws://127.0.0.1:{port}{path}"
    if port:
        return f"http://127.0.0.1:{port}"
    return ""


def _update_env_value(path: Path, key: str, value: str) -> None:
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{key}={value}"
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    if pattern.search(content):
        content = pattern.sub(line, content)
    else:
        if content and not content.endswith("\n"):
            content += "\n"
        content += f"{line}\n"
    path.write_text(content, encoding="utf-8")


_DOLPHIN_CDP_BY_ID: dict[str, str] = {}


def save_dolphin_cdp_env(profile_id: str, endpoint: str, *, env_path: Path | None = None) -> None:
    """Persist Dolphin CDP binding for Playwright attach (same keys as dolphin-start.mjs)."""
    path = env_path or ENV_PATH
    profile_id = str(profile_id or "").strip()
    endpoint = str(endpoint or "").strip()
    if not profile_id or not endpoint:
        return
    normalized = normalize_profile_id(profile_id, BROWSER_DOLPHIN)
    if normalized != "—":
        _DOLPHIN_CDP_BY_ID[normalized] = endpoint
    _update_env_value(path, "BROWSER_PROVIDER", "dolphin")
    _update_env_value(path, "DOLPHIN_CDP_URL", endpoint)
    _update_env_value(path, "DOLPHIN_PROFILE_ID", profile_id)
    # Do not mirror into OCTO_CDP_URL — that breaks later Octo jobs.


def read_dolphin_cdp_env(*, env_path: Path | None = None) -> tuple[str, str]:
    """Return (profile_id, endpoint) from .env."""
    path = env_path or ENV_PATH
    if not path.exists():
        return "", ""
    profile_id = ""
    endpoint = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("DOLPHIN_PROFILE_ID="):
            profile_id = line.split("=", 1)[1].strip()
        elif line.startswith("DOLPHIN_CDP_URL="):
            endpoint = line.split("=", 1)[1].strip()
        elif line.startswith("OCTO_CDP_URL=") and not endpoint:
            endpoint = line.split("=", 1)[1].strip()
    return profile_id, endpoint


def clear_dolphin_cdp_env(*, env_path: Path | None = None, profile_id: str = "") -> None:
    """Drop stale Dolphin CDP bindings so a zombie port cannot fake 'profile open'."""
    wanted = normalize_profile_id(profile_id, BROWSER_DOLPHIN) if profile_id else "—"
    if wanted != "—":
        _DOLPHIN_CDP_BY_ID.pop(wanted, None)
    else:
        _DOLPHIN_CDP_BY_ID.clear()
    path = env_path or ENV_PATH
    _update_env_value(path, "DOLPHIN_CDP_URL", "")
    _update_env_value(path, "DOLPHIN_PROFILE_ID", "")


def dolphin_cdp_alive(endpoint: str, *, timeout: float = 2.5) -> bool:
    """True only when Chrome DevTools /json/version answers with a real debugger URL."""
    value = str(endpoint or "").strip()
    if not value:
        return False
    if value.startswith("ws://") or value.startswith("wss://"):
        http_url = value.replace("ws://", "http://", 1).replace("wss://", "https://", 1)
        http_url = re.sub(r"/devtools/browser/.*$", "/json/version", http_url)
    else:
        http_url = value.rstrip("/") + "/json/version"
    try:
        response = requests.get(http_url, timeout=timeout)
        if response.status_code != 200:
            return False
        payload = response.json()
        if not isinstance(payload, dict):
            return False
        ws = str(payload.get("webSocketDebuggerUrl") or "").strip()
        browser = str(payload.get("Browser") or "").strip()
        return bool(ws) and bool(browser)
    except (requests.RequestException, ValueError, TypeError):
        return False


def ensure_dolphin_attach_ready(profile_id: str) -> tuple[bool, str]:
    """Check that cached / .env CDP is alive and bound to THIS Dolphin profile id."""
    wanted = normalize_profile_id(profile_id, BROWSER_DOLPHIN)
    if wanted == "—":
        return False, "Нет Dolphin Profile ID"
    cached = _DOLPHIN_CDP_BY_ID.get(wanted, "")
    if cached and dolphin_cdp_alive(cached):
        return True, cached
    saved_id, endpoint = read_dolphin_cdp_env()
    saved_norm = normalize_profile_id(saved_id, BROWSER_DOLPHIN) if saved_id else "—"
    if saved_norm != "—" and saved_norm != wanted:
        return False, (
            f"CDP был от другого профиля ({saved_id}), нужен {wanted}. "
            "Откройте нужный профиль кнопкой «Открыть профиль»."
        )
    if not endpoint or saved_norm == "—":
        return False, (
            "Нет CDP для этого Dolphin-профиля.\n"
            "Сначала «Открыть профиль», затем повторите."
        )
    if not dolphin_cdp_alive(endpoint):
        _DOLPHIN_CDP_BY_ID.pop(wanted, None)
        return False, (
            f"CDP профиля {wanted} не отвечает ({endpoint}).\n"
            "Профиль закрыт или открыт без automation. Откройте его снова через программу."
        )
    _DOLPHIN_CDP_BY_ID[wanted] = endpoint
    return True, endpoint


def _dolphin_start_request(
    session: requests.Session,
    *,
    local_api: str,
    profile_id: str,
    automation: bool,
    headless: bool,
    timeout: float = 120,
) -> tuple[requests.Response, Any]:
    params: dict[str, int] = {}
    if automation:
        params["automation"] = 1
    if headless:
        params["headless"] = 1
    start_url = f"{dolphin_local_base(local_api)}/browser_profiles/{profile_id}/start"
    response = session.get(start_url, params=params or None, timeout=timeout)
    try:
        data = response.json() if response.content else {}
    except Exception:
        data = {}
    return response, data


def _dolphin_get_profile(
    session: requests.Session,
    *,
    local_api: str,
    profile_id: str,
    timeout: float = 8,
) -> dict:
    url = f"{dolphin_local_base(local_api)}/browser_profiles/{profile_id}"
    try:
        response = session.get(url, timeout=timeout)
        data = response.json() if response.content else {}
    except Exception:
        return {}
    if isinstance(data, dict):
        nested = data.get("data")
        if isinstance(nested, dict):
            return nested
        return data
    return {}


def _dolphin_stop_request(session: requests.Session, *, local_api: str, profile_id: str) -> None:
    stop_url = f"{dolphin_local_base(local_api)}/browser_profiles/{profile_id}/stop"
    try:
        session.get(stop_url, timeout=45)
    except requests.RequestException:
        pass


def open_console_in_dolphin(
    profile_id: str,
    *,
    local_api: str,
    token: str = "",
    command_template: str = "",
    url: str = "",
    profile: str = "",
    headless: bool = False,
    automation: bool = True,
    force_start: bool = False,
) -> tuple[bool, str]:
    """Start Dolphin profile. force_start=True always hits Local API (UI «Открыть профиль»)."""
    normalized = normalize_profile_id(profile_id, BROWSER_DOLPHIN)
    if normalized == "—":
        return False, "Dolphin ID не найден"

    try:
        if command_template:
            command = command_template.format(url=url, uuid=normalized, id=normalized, profile=profile)
            import subprocess
            import time

            subprocess.Popen(command, shell=True)
            # Template path cannot prove the window opened — wait briefly for CDP if any.
            deadline = time.time() + 8
            while time.time() < deadline:
                ok_attach, endpoint = ensure_dolphin_attach_ready(normalized)
                if ok_attach:
                    return True, f"Открыто в Dolphin (CDP {endpoint})"
                time.sleep(0.5)
            return False, (
                "Команда Dolphin запущена, но профиль/CDP не подтверждены. "
                "Проверьте, что в Dolphin профиль реально стартовал (кнопка стала «Стоп»)."
            )

        session = requests.Session()
        auth_warning = ""
        if token.strip():
            ok, auth_detail = ensure_dolphin_auth(local_api, token, session=session)
            if not ok:
                # Desktop app may already be logged in — try start anyway.
                auth_warning = f"auth warn: {auth_detail}"

        # «Открыть профиль» must call Dolphin start. Stale CDP in .env often stays alive
        # as a zombie port after the UI shows ЗАПУСК — never trust it alone.
        if automation and not force_start:
            ok_attach, endpoint = ensure_dolphin_attach_ready(normalized)
            if ok_attach:
                return True, f"Уже открыт в Dolphin (CDP {endpoint})"

        def accept_start(data: Any, *, note: str = "") -> tuple[bool, str] | None:
            endpoint = extract_dolphin_endpoint(data)
            if automation and endpoint:
                save_dolphin_cdp_env(normalized, endpoint)
                if not dolphin_cdp_alive(endpoint):
                    clear_dolphin_cdp_env()
                    return False, (
                        f"Dolphin вернул CDP, но порт не отвечает ({endpoint}). "
                        "Попробуйте ещё раз или перезапустите Dolphin Anty."
                    )
                suffix = f" ({auth_warning})" if auth_warning else ""
                extra = f" · {note}" if note else ""
                return True, f"Запущено в Dolphin с CDP{extra}{suffix}"
            if automation:
                return None
            port = (data.get("automation") or {}).get("port") or data.get("port") if isinstance(data, dict) else None
            if port:
                return True, f"Запущено в Dolphin (port {port})"
            return True, "Запущено в Dolphin"

        response, data = _dolphin_start_request(
            session,
            local_api=local_api,
            profile_id=normalized,
            automation=automation,
            headless=headless,
        )
        detail = _dolphin_error_text(data, response)

        if _dolphin_already_running(detail, data):
            if not force_start:
                ok_attach, attach_detail = ensure_dolphin_attach_ready(normalized)
                if ok_attach:
                    return True, f"Уже запущено в Dolphin (CDP {attach_detail})"
                clear_dolphin_cdp_env()
                return False, (
                    "Профиль уже открыт в Dolphin, но без automation CDP.\n"
                    "Закройте его в Dolphin и откройте кнопкой «Открыть профиль» в программе."
                )

            # force_start («Открыть профиль»): never trust zombie CDP — stop and start clean.
            clear_dolphin_cdp_env()
            _dolphin_stop_request(session, local_api=local_api, profile_id=normalized)
            import time

            time.sleep(2.0)
            response, data = _dolphin_start_request(
                session,
                local_api=local_api,
                profile_id=normalized,
                automation=automation,
                headless=headless,
            )
            detail = _dolphin_error_text(data, response)
            if _dolphin_already_running(detail, data):
                return False, (
                    f"Dolphin всё ещё считает профиль {normalized} запущенным.\n"
                    "Закройте его вручную в Dolphin (Стоп) и нажмите «Открыть профиль» снова."
                )
            if response.status_code >= 400 or (isinstance(data, dict) and data.get("success") is False):
                return False, f"Dolphin API после перезапуска: {detail}"
            accepted = accept_start(data, note="после перезапуска")
            if accepted is not None:
                return accepted
            return False, "Dolphin не вернул automation CDP после перезапуска."

        if response.status_code >= 400 or (isinstance(data, dict) and data.get("success") is False):
            if response.status_code == 401:
                return False, (
                    "Dolphin 401 Unauthorized. Включи Local API в Dolphin и проверь токен "
                    f"(Настройки → Dolphin Anty). {auth_warning or detail}"
                )
            return False, f"Dolphin API: {detail}"

        accepted = accept_start(data)
        if accepted is not None:
            return accepted
        return False, (
            "Dolphin ответил без automation CDP. "
            "Убедитесь, что Local API включён и профиль реально стартовал в Dolphin."
        )
    except requests.RequestException as error:
        return False, f"Dolphin API недоступен: {error}"
    except Exception as error:
        return False, f"Ошибка Dolphin: {error}"

def fetch_dolphin_id_by_profile(profile: str, token: str, cloud_api_base: str, cache: dict[str, str]) -> str:
    profile = str(profile or "").strip()
    if not profile:
        return "—"
    if profile in cache:
        return cache[profile]
    if not token.strip():
        cache[profile] = "—"
        return "—"

    bases = [
        str(cloud_api_base or "").rstrip("/"),
        "https://dolphin-anty-api.com",
        "https://anty-api.com",
    ]
    seen: set[str] = set()
    headers = {"Authorization": f"Bearer {token.strip()}", "Accept": "application/json"}

    for base in bases:
        if not base or base in seen:
            continue
        seen.add(base)
        endpoint = urljoin(base + "/", "browser_profiles")
        try:
            response = requests.get(
                endpoint,
                params={"query": profile, "limit": 50},
                headers=headers,
                timeout=25,
            )
            response.raise_for_status()
            payload = response.json()
        except Exception:
            continue

        items = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            items = payload["data"].get("data") or payload["data"].get("items") or []
        if not isinstance(items, list):
            continue

        exact = ""
        fuzzy = ""
        profile_lower = profile.lower()
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("title") or "").strip()
            raw_id = str(item.get("id") or item.get("browserProfileId") or "").strip()
            profile_id = normalize_profile_id(raw_id, BROWSER_DOLPHIN)
            if profile_id == "—":
                continue
            if name.lower() == profile_lower:
                exact = profile_id
                break
            if profile_lower in name.lower() and not fuzzy:
                fuzzy = profile_id
        found = exact or fuzzy
        if found:
            cache[profile] = found
            return found

    cache[profile] = "—"
    return "—"


def probe_dolphin(local_api: str, token: str = "", timeout: float = 8.0) -> tuple[bool, str]:
    base = dolphin_local_base(local_api)
    try:
        # Health-ish endpoint: list endpoint or auth.
        if token.strip():
            ok, detail = ensure_dolphin_auth(local_api, token, timeout=timeout)
            if not ok:
                return False, f"Auth: {detail}"
        response = requests.get(f"{base}/browser_profiles", params={"limit": 1}, timeout=timeout)
        if response.status_code in {200, 401, 403}:
            # Local app is up even if unauthorized for list.
            return True, f"Local OK (HTTP {response.status_code})"
        response.raise_for_status()
        return True, f"Local OK (HTTP {response.status_code})"
    except Exception as error:
        return False, str(error)


def octo_local_base(local_api: str) -> str:
    base = str(local_api or "http://127.0.0.1:58888").rstrip("/")
    return re.sub(r"/api/profiles(?:/start)?/?$", "", base, flags=re.IGNORECASE) or "http://127.0.0.1:58888"


def check_octo_can_launch(uuid: str, local_api: str, *, command_template: str = "") -> tuple[bool, str]:
    """Preflight: profile id + Local API. Does not start the browser."""
    normalized = normalize_profile_id(uuid, BROWSER_OCTO)
    if normalized == "—":
        return False, "UUID не найден"
    if str(command_template or "").strip():
        return True, "запустится в Octo по шаблону команды"
    try:
        response = requests.get(f"{octo_local_base(local_api)}/api/profiles/active", timeout=8)
        response.raise_for_status()
        payload = response.json()
        profiles = payload if isinstance(payload, list) else (payload.get("data") if isinstance(payload, dict) else [])
        wanted = normalized.replace("-", "").lower()
        for item in profiles or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("uuid") or "").replace("-", "").lower() != wanted:
                continue
            port = item.get("debug_port") or item.get("debugPort")
            if port:
                return True, f"уже запущено в Octo (port {port})"
            return True, "уже запущено в Octo"
        return True, "запустится в Octo — UUID найден, Local API OK"
    except requests.RequestException as error:
        return False, f"Octo API недоступен: {error}"


def check_dolphin_can_launch(
    profile_id: str,
    *,
    local_api: str,
    token: str = "",
    command_template: str = "",
) -> tuple[bool, str]:
    """Preflight: profile id + Local API. Does not start the browser."""
    normalized = normalize_profile_id(profile_id, BROWSER_DOLPHIN)
    if normalized == "—":
        return False, "Dolphin ID не найден"
    if str(command_template or "").strip():
        return True, "запустится в Dolphin по шаблону команды"
    ok, detail = probe_dolphin(local_api, token)
    if not ok:
        return False, f"Dolphin API недоступен: {detail}"
    saved_id, endpoint = read_dolphin_cdp_env()
    if saved_id == normalized and endpoint and dolphin_cdp_alive(endpoint):
        return True, f"уже запущено в Dolphin (CDP {endpoint})"
    return True, f"запустится в Dolphin — ID {normalized}, Local API OK"


def browser_label(browser_type: str) -> str:
    return "Dolphin" if normalize_browser_type(browser_type) == BROWSER_DOLPHIN else "Octo"


def default_onboarding_extension_path() -> str:
    return str(DEFAULT_ONBOARDING_EXTENSION)


def resolve_onboarding_extension_path(configured: str = "") -> str:
    """Return absolute path to unpacked onboarding extension, or '' if missing."""
    candidates = []
    raw = str(configured or "").strip().strip('"')
    if raw:
        candidates.append(Path(raw))
    candidates.append(DEFAULT_ONBOARDING_EXTENSION)
    # Suite sibling / common local checkouts
    here = Path(__file__).resolve().parents[1]
    candidates.extend(
        [
            here / "dolphin-onboarding",
            here.parent / "dolphin-onboarding",
            Path.home() / "Documents" / "FARM" / "dolphin-onboarding",
        ]
    )
    seen: set[str] = set()
    for path in candidates:
        try:
            resolved = path.expanduser().resolve()
        except Exception:
            continue
        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)
        if (resolved / "manifest.json").is_file():
            return str(resolved)
    return ""


def chromium_load_extension_flags(extension_path: str) -> list[str]:
    """
    Chromium flags to load an unpacked MV3 extension at profile start.

    Needed for Farm «Открыть с расширением»: Octo profiles often have no
    cloud-synced onboarding extension, so we inject the local unpacked folder.
    """
    path = resolve_onboarding_extension_path(extension_path)
    if not path:
        return []
    # Chromium on Windows accepts backslashes; keep absolute path as-is.
    return [
        f"--load-extension={path}",
        "--disable-features=DisableLoadExtensionCommandLineSwitch",
        "--enable-unsafe-extension-debugging",
    ]


def cdp_http_base(endpoint: str) -> str:
    """Normalize ws/http CDP endpoint to http://host:port for /json/* calls."""
    value = str(endpoint or "").strip()
    if not value:
        return ""
    if value.startswith("ws://"):
        value = "http://" + value[len("ws://") :]
    elif value.startswith("wss://"):
        value = "https://" + value[len("wss://") :]
    parsed = urlsplit(value)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def open_url_via_cdp(endpoint: str, url: str, *, timeout: float = 8.0) -> tuple[bool, str]:
    """Open a URL in a running Chromium profile via DevTools /json/new."""
    from urllib.parse import quote

    base = cdp_http_base(endpoint)
    target = str(url or "").strip()
    if not base:
        return False, "Нет CDP endpoint"
    if not target:
        return False, "Пустой URL"
    # CRITICAL: raw '#' in /json/new?<url> is treated as fragment of the CDP
    # request and strips the onboard token. Encode it (and other reserved chars).
    encoded = quote(target, safe=":/?&=%+")
    new_url = f"{base}/json/new?{encoded}"
    last_error = ""
    for method in ("PUT", "GET"):
        try:
            response = requests.request(method, new_url, timeout=timeout)
            if response.status_code < 400:
                return True, "ok"
            last_error = f"HTTP {response.status_code}: {(response.text or '')[:160]}"
        except requests.RequestException as error:
            last_error = str(error)
    return False, last_error or "Не удалось открыть вкладку"


def open_urls_via_cdp(endpoint: str, urls: list[str] | tuple[str, ...], *, timeout: float = 8.0) -> tuple[bool, str]:
    opened = 0
    errors: list[str] = []
    for url in urls:
        ok, detail = open_url_via_cdp(endpoint, url, timeout=timeout)
        if ok:
            opened += 1
        else:
            errors.append(f"{url}: {detail}")
    if opened == 0:
        return False, errors[0] if errors else "Не удалось открыть ссылки"
    if errors:
        return True, f"Открыто {opened}/{len(list(urls))}. Ошибки: {'; '.join(errors[:2])}"
    return True, f"Открыто вкладок: {opened}"


def resolve_octo_cdp_endpoint(local_api: str, profile_uuid: str) -> tuple[str, str]:
    """Return (endpoint, error) for an already-running Octo profile."""
    uuid = normalize_profile_id(profile_uuid, BROWSER_OCTO)
    if uuid == "—":
        return "", "Нет Octo UUID"
    base = str(local_api or "http://127.0.0.1:58888").rstrip("/")
    base = re.sub(r"/api/profiles(?:/start)?/?$", "", base, flags=re.IGNORECASE) or "http://127.0.0.1:58888"
    try:
        response = requests.get(f"{base}/api/profiles/active", timeout=8)
        response.raise_for_status()
        payload = response.json()
        profiles = payload if isinstance(payload, list) else (payload.get("data") if isinstance(payload, dict) else [])
        wanted = uuid.replace("-", "").lower()
        for item in profiles or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("uuid") or "").replace("-", "").lower() != wanted:
                continue
            endpoint = str(item.get("ws_endpoint") or item.get("wsEndpoint") or "").strip()
            if not endpoint:
                port = item.get("debug_port") or item.get("debugPort")
                if port:
                    endpoint = f"http://127.0.0.1:{port}"
            if endpoint and dolphin_cdp_alive(endpoint):
                return endpoint, ""
            if endpoint:
                return "", f"Профиль Octo запущен, но CDP не отвечает ({endpoint})"
            return "", "Профиль Octo запущен без debug_port/CDP"
        return "", "Консоль не открыта в Octo. Сначала нажмите «Открыть профиль»."
    except requests.RequestException as error:
        return "", f"Octo Local API недоступен: {error}"


def resolve_dolphin_cdp_endpoint(
    local_api: str,
    profile_id: str,
    token: str = "",
) -> tuple[str, str]:
    """Find a live CDP for an already-open Dolphin profile (memory, .env, Local API)."""
    wanted = normalize_profile_id(profile_id, BROWSER_DOLPHIN)
    if wanted == "—":
        return "", "Нет Dolphin Profile ID"

    def accept(endpoint: str) -> str:
        value = str(endpoint or "").strip()
        if value and dolphin_cdp_alive(value):
            save_dolphin_cdp_env(wanted, value)
            return value
        return ""

    live = accept(_DOLPHIN_CDP_BY_ID.get(wanted, ""))
    if live:
        return live, ""

    saved_id, env_endpoint = read_dolphin_cdp_env()
    saved_norm = normalize_profile_id(saved_id, BROWSER_DOLPHIN) if saved_id else "—"
    if saved_norm == wanted:
        live = accept(env_endpoint)
        if live:
            return live, ""

    session = requests.Session()
    if str(token or "").strip():
        ensure_dolphin_auth(local_api, token, session=session)

    profile = _dolphin_get_profile(session, local_api=local_api, profile_id=wanted)
    live = accept(extract_dolphin_endpoint(profile))
    if live:
        return live, ""

    try:
        response, data = _dolphin_start_request(
            session,
            local_api=local_api or "http://127.0.0.1:3001/v1.0",
            profile_id=wanted,
            automation=True,
            headless=False,
            timeout=15,
        )
    except requests.RequestException as error:
        return "", f"Dolphin API недоступен: {error}"

    live = accept(extract_dolphin_endpoint(data))
    if live:
        return live, ""

    detail = _dolphin_error_text(data, response)
    if _dolphin_already_running(detail, data):
        return "", (
            "Профиль открыт в Dolphin, но Local API не отдал automation CDP.\n"
            "Закройте его в Dolphin (Стоп) и откройте заново кнопкой «Открыть профиль»."
        )
    return "", (
        "Консоль не открыта в Dolphin (нет живого CDP).\n"
        "Сначала нажмите «Открыть профиль», затем повторите."
    )


def resolve_running_profile_cdp(
    *,
    browser_type: str,
    profile_id: str,
    dolphin_local_api: str = "",
    dolphin_token: str = "",
    octo_local_api: str = "",
) -> tuple[str, str]:
    """CDP for an already-open profile — never force-restarts the browser."""
    provider = normalize_browser_type(browser_type)
    if provider == BROWSER_DOLPHIN:
        return resolve_dolphin_cdp_endpoint(dolphin_local_api, profile_id, dolphin_token)
    return resolve_octo_cdp_endpoint(octo_local_api, profile_id)


def open_quick_sites_in_running_profile(
    *,
    browser_type: str,
    profile_id: str,
    urls: list[str] | tuple[str, ...] | None = None,
    dolphin_local_api: str = "",
    dolphin_token: str = "",
    octo_local_api: str = "",
) -> tuple[bool, str]:
    """Open helper sites in the already-running antidetect profile."""
    endpoint, error = resolve_running_profile_cdp(
        browser_type=browser_type,
        profile_id=profile_id,
        dolphin_local_api=dolphin_local_api,
        dolphin_token=dolphin_token,
        octo_local_api=octo_local_api,
    )
    if not endpoint:
        return False, error or "Консоль не открыта"
    return open_urls_via_cdp(endpoint, urls or QUICK_SITE_URLS)
