"""Shared config I/O helpers (atomic save, secret masking)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SECRET_KEYS = {
    "password",
    "api_key",
    "api_hash",
    "octo_api_token",
    "dolphin_api_token",
    "token",
    "secret",
    "loginPassword",
}


def read_json(path: Path | str, default: Any = None) -> Any:
    file_path = Path(path)
    if not file_path.exists():
        return {} if default is None else default
    return json.loads(file_path.read_text(encoding="utf-8"))


def atomic_write_json(path: Path | str, data: Any) -> None:
    file_path = Path(path)
    tmp = file_path.with_suffix(file_path.suffix + ".tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(file_path)


def mask_email(value: str) -> str:
    text = str(value or "").strip()
    if not text or "@" not in text:
        return "••••••" if text else ""
    local, _, domain = text.partition("@")
    if len(local) <= 2:
        masked_local = "••"
    else:
        masked_local = f"{local[0]}•••{local[-1]}"
    return f"{masked_local}@{domain}"


def mask_secrets(value: Any, *, reveal: bool = False) -> Any:
    if reveal:
        return value
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            key_l = str(key).lower()
            if key_l in SECRET_KEYS or any(part in key_l for part in ("password", "token", "secret")):
                text = str(item or "")
                out[key] = ("•" * min(12, max(4, len(text)))) if text else ""
            elif key_l in {"email", "login", "username"}:
                out[key] = mask_email(str(item or ""))
            elif "url" in key_l and isinstance(item, str) and item:
                # keep host readable, trim long query/path for screenshots
                text = item
                out[key] = text if len(text) < 48 else text[:36] + "…"
            else:
                out[key] = mask_secrets(item, reveal=False)
        return out
    if isinstance(value, list):
        return [mask_secrets(item, reveal=False) for item in value]
    return value


def deep_set(data: dict, key: str, value: Any) -> None:
    data[key] = value


def merge_site_fields(
    data: dict,
    *,
    login_url: str,
    consoles_url: str,
    email: str,
    password: str,
    registration_consoles_url: str = "",
    crm_integration_token: str = "",
    crm_api_base: str = "",
    onboarding_extension_path: str = "",
) -> dict:
    merged = dict(data)
    if login_url.strip():
        merged["login_url"] = login_url.strip()
    if consoles_url.strip():
        merged["consoles_url"] = consoles_url.strip()
    if email.strip():
        merged["email"] = email.strip()
    if password:
        merged["password"] = password
    if registration_consoles_url.strip():
        merged["registration_consoles_url"] = registration_consoles_url.strip()
    if crm_integration_token:
        merged["crm_integration_token"] = crm_integration_token
    if crm_api_base.strip():
        merged["crm_api_base"] = crm_api_base.strip()
    if onboarding_extension_path.strip():
        merged["onboarding_extension_path"] = onboarding_extension_path.strip()
    return merged


def merge_octo_fields(
    data: dict,
    *,
    octo_local_api: str,
    octo_cloud_api_base: str,
    octo_api_token: str,
    octo_command_template: str,
) -> dict:
    merged = dict(data)
    if octo_local_api.strip():
        merged["octo_local_api"] = octo_local_api.strip()
    if octo_cloud_api_base.strip():
        merged["octo_cloud_api_base"] = octo_cloud_api_base.strip()
    if octo_api_token:
        merged["octo_api_token"] = octo_api_token
    merged["octo_command_template"] = octo_command_template
    return merged


def merge_dolphin_fields(
    data: dict,
    *,
    dolphin_local_api: str,
    dolphin_cloud_api_base: str,
    dolphin_api_token: str,
    dolphin_command_template: str,
) -> dict:
    merged = dict(data)
    if dolphin_local_api.strip():
        merged["dolphin_local_api"] = dolphin_local_api.strip()
    if dolphin_cloud_api_base.strip():
        merged["dolphin_cloud_api_base"] = dolphin_cloud_api_base.strip()
    if dolphin_api_token:
        merged["dolphin_api_token"] = dolphin_api_token
    merged["dolphin_command_template"] = dolphin_command_template
    return merged
