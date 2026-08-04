"""Local console distribution statuses (not written to CRM)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import atomic_write_json, read_json

WORKFLOW_PATH = Path("data") / "console_workflow.json"

STATUS_TEST = "Отправлен в тестовый"
KIND_TEST = "test"


def now_label() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M")


def load_workflow() -> dict[str, dict[str, Any]]:
    data = read_json(WORKFLOW_PATH, default={})
    if not isinstance(data, dict):
        return {}
    cleaned: dict[str, dict[str, Any]] = {}
    for key, value in data.items():
        console_id = str(key or "").strip()
        if not console_id or not isinstance(value, dict):
            continue
        status = str(value.get("status") or "").strip()
        if not status:
            continue
        cleaned[console_id] = {
            "status": status,
            "crm_status": str(value.get("crm_status") or "").strip(),
            "at": str(value.get("at") or "").strip(),
        }
    return cleaned


def save_workflow(data: dict[str, dict[str, Any]]) -> None:
    WORKFLOW_PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(WORKFLOW_PATH, data)


def get_workflow_status(console_id: str) -> str:
    entry = load_workflow().get(str(console_id or "").strip())
    if not entry:
        return ""
    return str(entry.get("status") or "").strip()


def mark_sent_to_test(console_ids: list[str], *, crm_statuses: dict[str, str] | None = None) -> int:
    """Mark consoles as sent to test locally. Returns how many were newly marked."""
    workflow = load_workflow()
    crm_statuses = crm_statuses or {}
    changed = 0
    stamped = now_label()
    for raw_id in console_ids:
        console_id = str(raw_id or "").strip()
        if not console_id:
            continue
        previous = workflow.get(console_id) or {}
        if str(previous.get("status") or "") == STATUS_TEST:
            continue
        workflow[console_id] = {
            "status": STATUS_TEST,
            "crm_status": str(crm_statuses.get(console_id) or previous.get("crm_status") or "").strip(),
            "at": stamped,
        }
        changed += 1
    if changed:
        save_workflow(workflow)
    return changed


def clear_workflow_status(console_ids: list[str]) -> int:
    """Remove local override (return to CRM status in UI)."""
    workflow = load_workflow()
    changed = 0
    for raw_id in console_ids:
        console_id = str(raw_id or "").strip()
        if console_id in workflow:
            del workflow[console_id]
            changed += 1
    if changed:
        save_workflow(workflow)
    return changed


def effective_status(console_id: str, crm_status: str) -> str:
    local = get_workflow_status(console_id)
    return local or str(crm_status or "").strip()
