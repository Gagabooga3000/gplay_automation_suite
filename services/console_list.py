"""Shared console-row mapping for dashboard and consoles pages."""

from __future__ import annotations

from typing import Any, Protocol

from services.console_workflow import effective_status


class ConsoleLike(Protocol):
    console_id: str
    profile: str
    uuid: str
    upload_status: str
    octo_status: str
    moderation_sent_at: str
    last_checked_at: str
    check_status: str
    check_error: str
    url: str
    browser_type: str
    password: str
    two_fa: str
    developer_id: str
    login_email: str


def targets_to_rows(targets: list[Any]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for target in targets:
        browser = str(getattr(target, "browser_type", "") or "octo").strip().lower()
        if browser.startswith("dolf") or "dolphin" in browser:
            browser_label = "Dolphin"
        else:
            browser_label = "Octo"
        crm_status = str(getattr(target, "upload_status", "") or "")
        display_status = effective_status(str(getattr(target, "console_id", "") or ""), crm_status)
        rows.append(
            {
                "id": target.console_id,
                "profile": target.profile,
                "uuid": target.uuid,
                "browser": browser_label,
                "upload_status": display_status,
                "crm_status": crm_status,
                "octo": getattr(target, "octo_status", "") or "",
                "moderation_sent_at": target.moderation_sent_at or "—",
                "last_checked_at": target.last_checked_at or "—",
                "check_status": getattr(target, "check_status", "") or "",
                "check_error": getattr(target, "check_error", "") or "",
                "url": target.url,
                "password": getattr(target, "password", "") or "",
                "two_fa": getattr(target, "two_fa", "") or "",
                "developer_id": getattr(target, "developer_id", "") or "",
                "login_email": getattr(target, "login_email", "") or "",
            }
        )
    return rows


def sync_console_panels(dashboard_panel: Any, page_panel: Any | None, rows: list[dict[str, object]]) -> None:
    """Update both console Treeviews from one row list."""
    dashboard_panel.set_data(rows)
    if page_panel is not None:
        page_panel.set_data(rows)
