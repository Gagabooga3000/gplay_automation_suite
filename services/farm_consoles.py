"""Registration / farm consoles from CRM ``/admin/registration-consoles``."""

from __future__ import annotations

import base64
import html as html_lib
import json
import re
import time
from dataclasses import dataclass
import requests
from bs4 import BeautifulSoup

from services.antidetect import (
    BROWSER_DOLPHIN,
    BROWSER_OCTO,
    detect_browser_type,
    normalize_browser_type,
    normalize_profile_id,
    open_url_via_cdp,
    resolve_octo_cdp_endpoint,
    resolve_running_profile_cdp,
)

DEFAULT_REGISTRATION_URL = "https://farm.farmchel.org/admin/registration-consoles"
DEFAULT_CRM_API_BASE = "https://farm.farmchel.org"

# CRM RegistrationStatsFilterWidget → label shown in UI / row badge
REGISTRATION_STATUSES: tuple[tuple[str, str, str], ...] = (
    ("all", "Все", "Все"),
    ("testing", "Тест", "Тестирование"),
    ("preparation", "Подготовка", "Подготовка"),
    ("ready_for_registration", "Готов к реги", "Готов к регистрации"),
    ("in_work", "В работе", "Взяли в работу"),
    ("moderation", "Модерация", "Модерация"),
    ("site", "Сайта", "Сайт"),
    ("number", "Номер", "Номер"),
    ("re_moderation", "Повт. модер.", "Повторная модерация"),
    ("documents_failed", "Не прош. доки", "Не прошли доки"),
)

STATUS_KEY_BY_LABEL = {
    label.casefold(): key
    for key, _short, label in REGISTRATION_STATUSES
    if key != "all"
}
# Aliases from farm-table-op-status__label / titles
STATUS_KEY_BY_LABEL.update(
    {
        "взяли в работу": "in_work",
        "повторная модерация": "re_moderation",
        "не прошли доки": "documents_failed",
        "готов к реги": "ready_for_registration",
        "готов к регистрации": "ready_for_registration",
        "тестирование": "testing",
        "сайт": "site",
        "сайта": "site",
    }
)


@dataclass
class FarmTarget:
    console_id: str
    profile: str
    uuid: str = "—"
    upload_status: str = ""
    status_key: str = ""
    geo: str = ""
    email: str = ""
    assignee: str = ""
    notes: str = ""
    automation_run: str = ""
    browser_type: str = BROWSER_OCTO
    octo_status: str = "—"
    url: str = ""


def registration_status_label(key: str) -> str:
    for item_key, _short, label in REGISTRATION_STATUSES:
        if item_key == key:
            return label
    return key


def status_key_from_label(label: str) -> str:
    text = str(label or "").strip()
    if not text:
        return ""
    # Row badge may be "Подготовка" or longer "Взяли в работу В работе с …"
    first = text.split()[0] if text else ""
    for candidate in (text, first, text.split(" С ")[0].strip(), text.split(" В ")[0].strip()):
        key = STATUS_KEY_BY_LABEL.get(candidate.casefold())
        if key:
            return key
    lowered = text.casefold()
    for label_cf, key in STATUS_KEY_BY_LABEL.items():
        if label_cf and label_cf in lowered:
            return key
    return ""


def _cell_title(row, column: str) -> str:
    cell = row.select_one(f'[data-column="{column}"]')
    if cell is None:
        return ""
    btn = cell.select_one("button[title], [title]")
    return str((btn.get("title") if btn else cell.get("title")) or "")


def _parse_profile_from_octo_title(title: str) -> tuple[str, str, str]:
    profile_id = ""
    browser_name = ""
    octo_status = ""
    match = re.search(r"Profile ID:\s*#?([0-9a-fA-F\-]{8,})", title or "")
    if match:
        profile_id = match.group(1).replace("-", "").lower()
    match = re.search(r"Browser:\s*([^\n\r]+)", title or "")
    if match:
        browser_name = match.group(1).strip()
    match = re.search(r"Статус:\s*([^\n\r]+)", title or "")
    if match:
        octo_status = match.group(1).strip()
    return profile_id, browser_name, octo_status


def _parse_email_from_title(title: str) -> str:
    match = re.search(r"(?:Почта\s*\n\s*|Почта\s+)([^\n\r]+)", title or "")
    if match:
        value = match.group(1).strip()
        if "@" in value:
            return value
    match = re.search(r"([\w.+\-]+@[\w.\-]+\.\w+)", title or "")
    return match.group(1) if match else ""


def parse_registration_consoles(html_text: str) -> list[FarmTarget]:
    soup = BeautifulSoup(html_text or "", "html.parser")
    targets: list[FarmTarget] = []
    seen: set[str] = set()

    for row in soup.select("table tbody tr"):
        id_btn = row.select_one("button.farm-reg-id-geo, [wire\\:click*='selectConsole']")
        console_id = ""
        geo = ""
        if id_btn is not None:
            id_el = id_btn.select_one(".farm-reg-id-geo__id")
            geo_el = id_btn.select_one(".farm-reg-id-geo__geo")
            console_id = (id_el.get_text(strip=True) if id_el else "") or ""
            geo = (geo_el.get_text(" ", strip=True) if geo_el else "") or ""
            if not console_id:
                match = re.search(r"selectConsole\('(\d+)'\)", id_btn.get("wire:click") or "")
                console_id = match.group(1) if match else ""
        if not console_id:
            match = re.search(r"\.records\.(\d+)", str(row.get("wire:key") or ""))
            console_id = match.group(1) if match else ""
        if not console_id or console_id in seen:
            continue
        seen.add(console_id)

        op_label_el = row.select_one(".farm-table-op-status__label")
        status_label = op_label_el.get_text(" ", strip=True) if op_label_el else ""
        if not status_label:
            op_wrap = row.select_one(".farm-table-op-status")
            status_label = op_wrap.get_text(" ", strip=True) if op_wrap else ""
        status_key = status_key_from_label(status_label)
        if status_key and not status_label:
            status_label = registration_status_label(status_key)

        octo_title = _cell_title(row, "resource_octo")
        # Some rows may expose Dolphin under the same resource column title
        dolphin_title = ""
        if "dolphin" in (octo_title or "").lower():
            dolphin_title = octo_title
        profile_id, browser_name, resource_status = _parse_profile_from_octo_title(octo_title)
        if not profile_id and dolphin_title:
            match = re.search(r"(?:Dolphin(?:\s*Anty)?\s*ID|Profile ID):\s*#?(\d{3,})", dolphin_title, re.I)
            if match:
                profile_id = match.group(1)
            match = re.search(r"Browser:\s*([^\n\r]+)", dolphin_title)
            if match:
                browser_name = match.group(1).strip()

        email = _parse_email_from_title(_cell_title(row, "resource_email"))
        assignee_cell = row.select_one('[data-column="user.name"]')
        assignee = assignee_cell.get_text(" ", strip=True) if assignee_cell else ""
        notes_cell = row.select_one('[data-column="registration_notes"]')
        notes = notes_cell.get_text(" ", strip=True) if notes_cell else ""
        if notes in {"—", "-", "–"}:
            notes = ""
        run_cell = row.select_one('[data-column="active_automation_run"]')
        run_text = run_cell.get_text(" ", strip=True) if run_cell else ""
        if run_text in {"—", "-", "–"}:
            run_text = ""

        browser_type = detect_browser_type(
            profile=browser_name,
            profile_id=profile_id,
            browser_cell_text="dolphin" if "dolphin" in (octo_title or "").lower() else "octo",
            page_html=octo_title,
        )
        uuid = normalize_profile_id(profile_id, browser_type) if profile_id else "—"

        targets.append(
            FarmTarget(
                console_id=console_id,
                profile=browser_name or f"#{console_id}",
                uuid=uuid,
                upload_status=status_label or "—",
                status_key=status_key,
                geo=geo,
                email=email,
                assignee=assignee,
                notes=notes,
                automation_run=run_text,
                browser_type=browser_type,
                octo_status=resource_status or "—",
                url="",
            )
        )
    return targets


_REG_TABLE_ISLAND = "pipeline-table"
_MAX_REG_PAGES = 80


def _registration_livewire_context(page_html: str) -> tuple[str, str, str] | None:
    soup = BeautifulSoup(page_html, "html.parser")
    csrf = soup.select_one('meta[name="csrf-token"]')
    component = soup.select_one('[wire\\:snapshot][wire\\:name*="ManageRegistrationConsoles"]')
    script = soup.select_one("script[data-update-uri]")
    if not csrf or not component or not script:
        return None
    return csrf["content"], html_lib.unescape(component["wire:snapshot"]), script["data-update-uri"]


def _registration_per_page_value(page_html: str, wanted: str = "100") -> str:
    soup = BeautifulSoup(page_html, "html.parser")
    options: list[int] = []
    for select in soup.select(
        'select[wire\\:model\\.live="tableRecordsPerPage"], select[wire\\:model="tableRecordsPerPage"]'
    ):
        for opt in select.select("option"):
            value = str(opt.get("value") or opt.get_text(strip=True) or "").strip()
            if value.isdigit():
                options.append(int(value))
    if not options:
        return wanted if str(wanted).isdigit() else "100"
    target = int(wanted) if str(wanted).isdigit() else max(options)
    return str(min(max(options), max(target, min(options))))


def _effects_table_html(effects: object) -> str:
    if not isinstance(effects, dict):
        return ""
    fragments = effects.get("islandFragments") or []
    if isinstance(fragments, list) and fragments:
        joined = "\n".join(fragment for fragment in fragments if isinstance(fragment, str))
        if "farm-reg-id-geo" in joined or "table tbody" in joined:
            return joined
    html_part = effects.get("html") or ""
    if isinstance(html_part, str) and ("farm-reg-id-geo" in html_part or "table tbody tr" in html_part):
        return html_part
    return ""


def _livewire_post(
    session: requests.Session,
    *,
    update_uri: str,
    csrf: str,
    snapshot: str,
    page_url: str,
    updates: dict | None = None,
    calls: list[dict[str, object]] | None = None,
) -> tuple[str, str]:
    payload = {
        "_token": csrf,
        "components": [
            {
                "snapshot": snapshot,
                "updates": updates or {},
                "calls": calls or [],
            }
        ],
    }
    response = session.post(
        update_uri,
        json=payload,
        timeout=60,
        headers={
            "X-CSRF-TOKEN": csrf,
            "X-Livewire": "true",
            "Accept": "application/json, text/plain, */*",
            "Referer": page_url,
        },
    )
    response.raise_for_status()
    data = response.json()
    component = (data.get("components") or [{}])[0]
    next_snapshot = component.get("snapshot") or snapshot
    if not isinstance(next_snapshot, str):
        next_snapshot = json.dumps(next_snapshot)
    body = _effects_table_html(component.get("effects") or {})
    return next_snapshot, body


def expand_registration_table(
    session: requests.Session,
    page_html: str,
    page_url: str,
    per_page: str = "100",
) -> str:
    """
    Load ALL registration-console rows across Livewire pages.

    The Filament table lives in the ``pipeline-table`` island — parent-only
    updates return an empty shell, so every request must scope that island.
    """
    ctx = _registration_livewire_context(page_html)
    if ctx is None:
        return page_html

    csrf, snapshot, update_uri = ctx
    per_page = _registration_per_page_value(page_html, per_page)
    island_call = {
        "method": "$set",
        "params": [],
        "metadata": {"island": {"name": _REG_TABLE_ISLAND, "mode": "morph"}},
    }

    snapshot, first_html = _livewire_post(
        session,
        update_uri=update_uri,
        csrf=csrf,
        snapshot=snapshot,
        page_url=page_url,
        updates={"tableRecordsPerPage": per_page},
        calls=[island_call],
    )
    chunks: list[str] = []
    if first_html:
        chunks.append(first_html)
    elif "farm-reg-id-geo" in page_html:
        chunks.append(page_html)

    # Walk remaining pages when CRM still paginates (e.g. >100 rows).
    for page in range(2, _MAX_REG_PAGES + 1):
        snapshot, page_html_chunk = _livewire_post(
            session,
            update_uri=update_uri,
            csrf=csrf,
            snapshot=snapshot,
            page_url=page_url,
            calls=[
                {
                    "path": "",
                    "method": "gotoPage",
                    "params": [page, "page"],
                    "metadata": {"island": {"name": _REG_TABLE_ISLAND, "mode": "morph"}},
                }
            ],
        )
        if not page_html_chunk or "farm-reg-id-geo" not in page_html_chunk:
            break
        # Stop if this page repeats the previous chunk's first id (no new data).
        ids = re.findall(r'farm-reg-id-geo__id">(\d+)<', page_html_chunk)
        if not ids:
            break
        prev_ids = set(re.findall(r'farm-reg-id-geo__id">(\d+)<', chunks[-1])) if chunks else set()
        if prev_ids and set(ids).issubset(prev_ids):
            break
        chunks.append(page_html_chunk)

    if not chunks:
        return page_html
    return "\n".join(chunks)


def load_farm_consoles(
    *,
    session: requests.Session,
    login_url: str,
    email: str,
    password: str,
    registration_url: str = DEFAULT_REGISTRATION_URL,
    login_fn=None,
) -> list[FarmTarget]:
    """
    Load registration consoles from every table page.

    ``login_fn(session, login_url, email, password)`` must authenticate the session
    when provided; otherwise caller must already be logged in.
    """
    if login_fn is not None:
        login_fn(session, login_url, email, password)
    url = (registration_url or DEFAULT_REGISTRATION_URL).strip()
    response = session.get(url, timeout=40)
    response.raise_for_status()
    html = expand_registration_table(session, response.text, response.url)
    targets = parse_registration_consoles(html)
    if len(targets) < 5:
        fallback = parse_registration_consoles(response.text)
        if len(fallback) > len(targets):
            targets = fallback
    return targets


def farm_targets_to_rows(targets: list[FarmTarget]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for target in targets:
        browser = normalize_browser_type(target.browser_type)
        rows.append(
            {
                "id": target.console_id,
                "profile": target.profile,
                "uuid": target.uuid,
                "browser": "Dolphin" if browser == BROWSER_DOLPHIN else "Octo",
                "upload_status": target.upload_status or "—",
                "status_key": target.status_key or status_key_from_label(target.upload_status),
                "geo": target.geo,
                "email": target.email,
                "assignee": target.assignee,
                "notes": target.notes,
                "run": target.automation_run,
                "octo": target.octo_status or "—",
                "url": target.url,
            }
        )
    return rows


def build_onboarding_payload(
    *,
    api_base: str,
    bearer: str,
    account_id: str,
    profile_uuid: str = "",
    local_api_port: str = "",
    local_api_token: str = "",
    provider: str = "",
) -> dict[str, object]:
    base = (api_base or DEFAULT_CRM_API_BASE).rstrip("/")
    browser = normalize_browser_type(provider) if provider else ""
    if not browser and profile_uuid:
        browser = detect_browser_type(profile_id=profile_uuid)
    return {
        "apiBase": base,
        "bearer": str(bearer or "").strip(),
        "accountId": str(account_id or "").strip(),
        "profileUuid": str(profile_uuid or "").replace("-", "").strip(),
        "localApiPort": str(local_api_port or "").strip(),
        "localApiToken": str(local_api_token or "").strip(),
        "provider": browser or BROWSER_OCTO,
        "autoLoad": True,
        "ts": int(time.time()),
    }


def encode_onboarding_hash(payload: dict[str, object]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return raw.rstrip("=")


def build_onboarding_configure_url(
    *,
    api_base: str,
    bearer: str,
    account_id: str,
    profile_uuid: str = "",
    local_api_port: str = "",
    local_api_token: str = "",
    provider: str = "",
    landing_url: str = "",
) -> str:
    """Build configure URL. Prefer localhost landing — never CRM admin pages."""
    payload = build_onboarding_payload(
        api_base=api_base,
        bearer=bearer,
        account_id=account_id,
        profile_uuid=profile_uuid,
        local_api_port=local_api_port,
        local_api_token=local_api_token,
        provider=provider,
    )
    token = encode_onboarding_hash(payload)
    base = (landing_url or "http://127.0.0.1/").rstrip("/")
    # Query param — not hash. CDP /json/new strips raw '#' as request fragment.
    return f"{base}/?farmchel-onboard={token}"


def _serve_onboarding_bridge(payload_hash: str, *, lifetime_sec: float = 12.0) -> tuple[str, object]:
    """
    Tiny local HTTP page the extension content-script can read (localhost match).
    Returns (url, server) — caller should shut the server down after open.
    """
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    html_page = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Farmchel onboard</title></head>
<body>
<p style="font:14px sans-serif;color:#444">Настройка расширения… можно закрыть вкладку.</p>
<script>
// Also set hash for older content-script builds; primary token is in ?query=.
if (!location.hash) {{
  location.hash = 'farmchel-onboard={payload_hash}';
}}
</script>
</body></html>
"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = html_page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):  # silence
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _shutdown_later() -> None:
        time.sleep(max(3.0, lifetime_sec))
        try:
            server.shutdown()
        except Exception:
            pass

    threading.Thread(target=_shutdown_later, daemon=True).start()
    return f"http://127.0.0.1:{port}/?farmchel-onboard={payload_hash}", server


def load_extension_via_cdp(endpoint: str, extension_path: str) -> tuple[bool, str]:
    """Force-load unpacked extension into a running profile (Playwright CDP)."""
    import subprocess
    from pathlib import Path

    from services.antidetect import cdp_http_base, resolve_onboarding_extension_path

    path = resolve_onboarding_extension_path(extension_path)
    if not path:
        return False, "Нет папки расширения"
    cdp = cdp_http_base(endpoint)
    if not cdp:
        return False, "Нет CDP"
    script = Path(__file__).resolve().parents[1] / "src" / "load-extension-cdp.mjs"
    if not script.is_file():
        return False, "Нет src/load-extension-cdp.mjs"
    try:
        proc = subprocess.run(
            ["node", str(script), f"--cdp={cdp}", f"--path={path}"],
            capture_output=True,
            text=True,
            timeout=45,
            cwd=str(script.parent.parent),
        )
    except FileNotFoundError:
        return False, "Node.js не найден (нужен для CDP loadUnpacked)"
    except Exception as error:
        return False, str(error)
    raw = (proc.stdout or proc.stderr or "").strip()
    try:
        data = json.loads(raw.splitlines()[-1] if raw else "{}")
    except Exception:
        data = {}
    if proc.returncode == 0 and data.get("ok"):
        ext_id = data.get("extensionId") or ""
        return True, f"расширение загружено{(' · ' + ext_id) if ext_id else ''}"
    err = data.get("error") or raw or f"exit {proc.returncode}"
    return False, str(err)[:220]


def push_onboarding_via_extension_page(
    endpoint: str,
    *,
    extension_path: str,
    token: str,
) -> tuple[bool, str]:
    """Open chrome-extension://…/onboard.html?farmchel-onboard=… via Playwright CDP."""
    import subprocess
    from pathlib import Path

    from services.antidetect import cdp_http_base, resolve_onboarding_extension_path

    path = resolve_onboarding_extension_path(extension_path)
    if not path:
        return False, "Нет папки расширения"
    cdp = cdp_http_base(endpoint)
    if not cdp:
        return False, "Нет CDP"
    script = Path(__file__).resolve().parents[1] / "src" / "push-onboard-cdp.mjs"
    if not script.is_file():
        return False, "Нет src/push-onboard-cdp.mjs"
    try:
        proc = subprocess.run(
            ["node", str(script), f"--cdp={cdp}", f"--path={path}", f"--token={token}"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(script.parent.parent),
        )
    except FileNotFoundError:
        return False, "Node.js не найден"
    except Exception as error:
        return False, str(error)
    raw = (proc.stdout or proc.stderr or "").strip()
    line = raw.splitlines()[-1] if raw else "{}"
    try:
        data = json.loads(line)
    except Exception:
        data = {"ok": False, "error": raw[:220] or f"exit {proc.returncode}"}
    if proc.returncode == 0 and data.get("ok"):
        status = str(data.get("status") or "").strip()
        ext_id = str(data.get("extensionId") or "")
        note = "onboard page OK"
        if status:
            note += f" · {status[:120]}"
        if ext_id:
            note += f" · {ext_id}"
        return True, note
    err = data.get("error") or data.get("status") or raw or f"exit {proc.returncode}"
    return False, str(err)[:220]


def push_onboarding_config_via_cdp(
    endpoint: str,
    *,
    api_base: str,
    bearer: str,
    account_id: str,
    profile_uuid: str = "",
    local_api_port: str = "",
    local_api_token: str = "",
    provider: str = "",
    extension_path: str = "",
) -> tuple[bool, str]:
    """
    1) Prefer chrome-extension://onboard.html (writes storage + loads account).
    2) Fallback: local 127.0.0.1 bridge for content-script.
    """
    notes: list[str] = []

    if not str(bearer or "").strip():
        loaded, load_detail = load_extension_via_cdp(endpoint, extension_path)
        return loaded, load_detail + "; без токена — только загрузка расширения"
    if not str(account_id or "").strip():
        return False, "нет account id"

    payload = build_onboarding_payload(
        api_base=api_base,
        bearer=bearer,
        account_id=account_id,
        profile_uuid=profile_uuid,
        local_api_port=local_api_port,
        local_api_token=local_api_token,
        provider=provider,
    )
    token = encode_onboarding_hash(payload)

    direct_ok, direct_detail = push_onboarding_via_extension_page(
        endpoint,
        extension_path=extension_path,
        token=token,
    )
    notes.append(direct_detail if direct_ok else f"ext-page: {direct_detail}")
    if direct_ok:
        return True, "; ".join(notes)

    # Fallback: localhost bridge (content script) — query param, not hash.
    landing, server = _serve_onboarding_bridge(token)
    try:
        ok, detail = open_url_via_cdp(endpoint, landing, timeout=12.0)
        if not ok:
            return False, "; ".join(notes) + f"; bridge: {detail}"
        notes.append("token/account переданы локально (bridge)")
        time.sleep(2.5)
        return True, "; ".join(notes)
    finally:
        try:
            server.shutdown()
        except Exception:
            pass


def wait_for_cdp(
    *,
    browser_type: str,
    profile_id: str,
    dolphin_local_api: str = "",
    dolphin_token: str = "",
    octo_local_api: str = "",
    attempts: int = 12,
    delay_sec: float = 0.75,
) -> tuple[str, str]:
    last_error = ""
    for _ in range(max(1, attempts)):
        endpoint, error = resolve_running_profile_cdp(
            browser_type=browser_type,
            profile_id=profile_id,
            dolphin_local_api=dolphin_local_api,
            dolphin_token=dolphin_token,
            octo_local_api=octo_local_api,
        )
        if endpoint:
            return endpoint, ""
        last_error = error or "CDP ещё не готов"
        # Dolphin may only expose CDP via .env right after start — resolve_running
        # already checks that. For Octo, active list may lag.
        if normalize_browser_type(browser_type) == BROWSER_OCTO:
            endpoint, error = resolve_octo_cdp_endpoint(octo_local_api, profile_id)
            if endpoint:
                return endpoint, ""
            last_error = error or last_error
        time.sleep(delay_sec)
    return "", last_error
