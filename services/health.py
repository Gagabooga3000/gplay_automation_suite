"""Connection health probes for CRM, Octo, Dolphin, filesystem and Play config."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import requests

from services.antidetect import probe_dolphin as probe_dolphin_api


@dataclass
class ProbeResult:
    name: str
    ok: bool
    detail: str


def probe_filesystem(paths: list[Path | str] | None = None) -> ProbeResult:
    targets = paths or [Path("site_config.json"), Path("automation_config.json"), Path("logs"), Path("data")]
    missing = [str(path) for path in targets if not Path(path).exists()]
    if missing:
        return ProbeResult("Файловая система", False, f"Нет: {', '.join(missing[:3])}")
    return ProbeResult("Файловая система", True, "Каталоги и конфиги доступны")


def probe_crm_login_page(login_url: str, timeout: float = 12.0) -> ProbeResult:
    if not login_url.strip():
        return ProbeResult("CRM", False, "login_url не задан")
    try:
        response = requests.get(login_url, timeout=timeout)
        response.raise_for_status()
        text = response.text.lower()
        ok = "login" in text or "email" in text or "password" in text or response.status_code == 200
        return ProbeResult("CRM", ok, f"HTTP {response.status_code}, {len(response.content)} байт")
    except Exception as error:
        return ProbeResult("CRM", False, str(error))


def probe_octo(local_api: str, cloud_base: str, token: str, timeout: float = 8.0) -> ProbeResult:
    import re

    local_endpoint = re.sub(
        r"/api/profiles/start/?$",
        "/api/profiles/active",
        (local_api or "").rstrip("/"),
        flags=re.IGNORECASE,
    ) or "http://127.0.0.1:58888/api/profiles/active"
    local_ok = False
    local_detail = ""
    try:
        response = requests.get(local_endpoint, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        active = len(payload) if isinstance(payload, list) else len(payload.get("data", []))
        local_ok = True
        local_detail = f"Local OK, активных: {active}"
    except Exception as error:
        local_detail = f"Local: {error}"

    if not token:
        return ProbeResult("Octo Browser", local_ok, local_detail + "; Cloud token не задан")

    try:
        endpoint = f"{cloud_base.rstrip('/')}/profiles"
        response = requests.get(
            endpoint,
            params={"page_len": 5, "page": 0},
            headers={"X-Octo-Api-Token": token},
            timeout=max(timeout, 15),
        )
        response.raise_for_status()
        payload = response.json()
        total = payload.get("total", "?")
        return ProbeResult("Octo Browser", True, f"{local_detail}; Cloud OK, профилей: {total}")
    except Exception as error:
        return ProbeResult("Octo Browser", local_ok, f"{local_detail}; Cloud: {error}")


def probe_dolphin(local_api: str, token: str = "", timeout: float = 8.0) -> ProbeResult:
    ok, detail = probe_dolphin_api(local_api, token, timeout=timeout)
    return ProbeResult("Dolphin Anty", ok, detail)


def probe_play_config(path: Path | str = "automation_config.json") -> ProbeResult:
    file_path = Path(path)
    if not file_path.exists():
        return ProbeResult("Google Play", False, "automation_config.json отсутствует")
    try:
        data = __import__("json").loads(file_path.read_text(encoding="utf-8"))
    except Exception as error:
        return ProbeResult("Google Play", False, f"JSON: {error}")
    developer = str(data.get("developerId") or "").strip()
    app_id = str(data.get("appId") or "").strip()
    if developer and app_id:
        return ProbeResult("Google Play", True, f"developerId/appId заданы ({developer[:6]}…/{app_id[:6]}…)")
    return ProbeResult("Google Play", False, "В шаблоне нет developerId/appId")
