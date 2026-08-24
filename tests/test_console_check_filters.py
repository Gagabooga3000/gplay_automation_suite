"""Console list shows last check status (Есть / Ошибка) and filters."""

from __future__ import annotations

import types
import unittest

from services.console_list import targets_to_rows
from ui.dashboard import (
    DashboardList,
    check_status_kind,
    is_check_error_row,
    is_check_exists_row,
)
from ui.theme import StyleManager


class CheckStatusHelpersTests(unittest.TestCase):
    def test_check_status_kind(self) -> None:
        self.assertEqual(check_status_kind("Есть"), "ok")
        self.assertEqual(check_status_kind("Ошибка"), "error")
        self.assertEqual(check_status_kind("Нет"), "unchecked")

    def test_row_helpers(self) -> None:
        self.assertTrue(is_check_exists_row({"check_status": "Есть"}))
        self.assertFalse(is_check_exists_row({"check_status": "Нет"}))
        self.assertTrue(is_check_error_row({"check_status": "Ошибка"}))
        self.assertTrue(is_check_error_row({"check_error": "HTTP 404"}))
        self.assertFalse(is_check_error_row({"check_status": "Есть", "check_error": "—"}))


class TargetsToRowsCheckFieldsTests(unittest.TestCase):
    def test_maps_check_fields(self) -> None:
        target = types.SimpleNamespace(
            console_id="1",
            profile="P1",
            uuid="u1",
            upload_status="В модерации",
            octo_status="",
            moderation_sent_at="",
            last_checked_at="17.08.2026 12:00",
            check_status="Есть",
            check_error="",
            url="https://play.google.com",
            browser_type="octo",
            password="",
            two_fa="",
            developer_id="",
            login_email="",
        )
        row = targets_to_rows([target])[0]
        self.assertEqual(row["check_status"], "Есть")
        self.assertEqual(row["check_error"], "")


class ConsoleCheckFiltersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import tkinter as tk

        cls.root = tk.Tk()
        cls.root.withdraw()
        StyleManager.apply(cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.root.destroy()

    def test_exists_and_error_filters(self) -> None:
        panel = DashboardList(self.root, mode="console", show_status_filters=True)
        self.assertIn("exists", panel._filter_chips)
        self.assertIn("error", panel._filter_chips)
        panel.set_data(
            [
                {
                    "id": "1",
                    "profile": "ok-app",
                    "upload_status": "В модерации",
                    "check_status": "Есть",
                    "check_error": "",
                    "last_checked_at": "17.08.2026 12:00",
                    "browser": "Octo",
                },
                {
                    "id": "2",
                    "profile": "broken",
                    "upload_status": "В публикацию",
                    "check_status": "Ошибка",
                    "check_error": "HTTP 500",
                    "last_checked_at": "17.08.2026 12:01",
                    "browser": "Octo",
                },
                {
                    "id": "3",
                    "profile": "empty",
                    "upload_status": "В модерации",
                    "check_status": "Нет",
                    "check_error": "",
                    "last_checked_at": "17.08.2026 12:02",
                    "browser": "Octo",
                },
            ]
        )
        self.assertIn("Есть 1", panel._filter_chips["exists"]._text)
        self.assertIn("Ошибка 1", panel._filter_chips["error"]._text)

        panel._status_filter = "exists"
        visible = [row["profile"] for _, row in panel._filtered()]
        self.assertEqual(visible, ["ok-app"])

        panel._status_filter = "error"
        visible = [row["profile"] for _, row in panel._filtered()]
        self.assertEqual(visible, ["broken"])

        panel.destroy()


if __name__ == "__main__":
    unittest.main()
