"""Persist short import/export history for the Import page."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from . import atomic_write_json, read_json

HISTORY_PATH = Path("data") / "import_history.json"
MAX_ENTRIES = 40


def load_import_history() -> list[dict[str, Any]]:
    data = read_json(HISTORY_PATH, default=[])
    return data if isinstance(data, list) else []


def append_import_event(
    *,
    source: str,
    rows: int,
    new: int = 0,
    updates: int = 0,
    duplicates: int = 0,
    errors: int = 0,
    note: str = "",
) -> list[dict[str, Any]]:
    history = load_import_history()
    history.insert(
        0,
        {
            "at": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
            "source": source,
            "rows": rows,
            "new": new,
            "updates": updates,
            "duplicates": duplicates,
            "errors": errors,
            "note": note,
        },
    )
    history = history[:MAX_ENTRIES]
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(HISTORY_PATH, history)
    return history


def format_history_text(limit: int = 15) -> str:
    rows = load_import_history()[:limit]
    if not rows:
        return "История импорта пуста."
    lines = []
    for item in rows:
        lines.append(
            f"{item.get('at')}  ·  {item.get('source')}  ·  строк {item.get('rows')}  "
            f"(+{item.get('new')}/upd {item.get('updates')}/dup {item.get('duplicates')}/err {item.get('errors')})"
        )
        if item.get("note"):
            lines.append(f"   {item['note']}")
    return "\n".join(lines)
