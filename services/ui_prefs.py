"""UI preferences persisted locally (Interface / Notifications / Advanced tabs)."""

from __future__ import annotations

from pathlib import Path

from . import atomic_write_json, read_json

UI_PREFS_PATH = Path("data") / "ui_prefs.json"

DEFAULT_PREFS = {
    "theme": "dark",
    "language": "ru",
    "dense_tables": False,
    "confirm_dangerous": True,
    "autoscroll_logs": True,
    "notify_crm_sync": True,
    "notify_check_done": True,
    "notify_automation_done": True,
    "logs_retention_days": 90,
    "default_page": "dashboard",
    "screenshots_dir": "logs",
    "templates_dir": "templates",
    # Sync behaviour (Settings → CRM). Wired to background CRM sync in AppChecker.
    "sync_auto": False,
    "sync_statuses": True,
    "sync_logs": False,
    "sync_conflict_policy": "crm_wins",
    "sync_cleanup_stale": False,
    "sync_interval_min": 30,
    "sync_timeout_sec": 60,
}


def load_ui_prefs() -> dict:
    data = read_json(UI_PREFS_PATH, default={})
    if not isinstance(data, dict):
        data = {}
    merged = dict(DEFAULT_PREFS)
    merged.update({key: data[key] for key in DEFAULT_PREFS if key in data})
    return merged


def save_ui_prefs(prefs: dict) -> None:
    UI_PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
    current = load_ui_prefs()
    for key, value in prefs.items():
        if key in DEFAULT_PREFS:
            current[key] = value
    atomic_write_json(UI_PREFS_PATH, current)
