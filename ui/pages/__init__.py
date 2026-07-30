"""UI page controllers."""

from .settings_page import SettingsController

try:
    from .report_page import ReportPage
except Exception:  # pragma: no cover - optional during partial loads
    ReportPage = None  # type: ignore

__all__ = ["SettingsController", "ReportPage"]
