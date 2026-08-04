"""Unit tests for CRM parsers and config helpers."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from services import atomic_write_json, mask_secrets, merge_site_fields, read_json
from services.parsers import (
    classify_upload_outcome,
    count_uploads_in_window,
    extract_crm_account_credentials,
    is_blocked_status,
    normalize_status,
    normalize_uuid,
    parse_crm_upload_date,
    parse_play_console_url,
    parse_play_developer_id,
)


class ParserTests(unittest.TestCase):
    def test_parse_crm_upload_date(self) -> None:
        self.assertEqual(parse_crm_upload_date("15.03.2026"), date(2026, 3, 15))
        self.assertEqual(parse_crm_upload_date("2026-03-15"), date(2026, 3, 15))
        self.assertIsNone(parse_crm_upload_date("15.03"))
        self.assertIsNone(parse_crm_upload_date(""))

    def test_classify_upload_outcome(self) -> None:
        self.assertEqual(classify_upload_outcome("В модерации"), "На модерации")
        self.assertEqual(classify_upload_outcome("В публикацию"), "В публикацию")
        self.assertEqual(classify_upload_outcome("Бан / blocked"), "Бан")
        self.assertEqual(classify_upload_outcome("Апелляция"), "Апелляция")
        self.assertEqual(classify_upload_outcome("Что-то ещё"), "Другое")

    def test_normalize_uuid(self) -> None:
        self.assertEqual(normalize_uuid("abcdABCD1234567890abcdefABCD1234"), "abcdabcd1234567890abcdefabcd1234")
        self.assertEqual(
            normalize_uuid("uuid=a1b2c3d4-e5f6-7890-abcd-ef1234567890"),
            "a1b2c3d4e5f67890abcdef1234567890",
        )
        self.assertEqual(normalize_uuid("нет uuid"), "")

    def test_parse_play_console_url(self) -> None:
        url = "https://play.google.com/console/u/0/developers/1234567890/app/9876543210/app-content"
        self.assertEqual(parse_play_console_url(url), ("1234567890", "9876543210"))
        self.assertIsNone(parse_play_console_url("https://play.google.com/store/apps/dev?id=1"))

    def test_parse_play_developer_id(self) -> None:
        self.assertEqual(
            parse_play_developer_id("https://play.google.com/store/apps/dev?id=7249903642616589849"),
            "7249903642616589849",
        )
        self.assertEqual(
            parse_play_developer_id(
                "https://play.google.com/console/u/0/developers/1234567890/app/9876543210/app-content"
            ),
            "1234567890",
        )
        self.assertEqual(parse_play_developer_id(""), "")

    def test_extract_crm_account_credentials(self) -> None:
        text = """
Почта
user@example.com
Пароль
SecretPass123
Номер
+447000000000
Ссылка
https://play.google.com/store/apps/dev?id=7321338056517676625
2FA
TOTP код (2fa.fb.tools)
306823
2FA QR
ATTS62VK7BBXJJ5QFEZ7DR3KBBN6K2KQ
Backup codes
developer_id
7321338056517676625
"""
        creds = extract_crm_account_credentials(text)
        self.assertEqual(creds["login_email"], "user@example.com")
        self.assertEqual(creds["password"], "SecretPass123")
        self.assertEqual(creds["two_fa"], "ATTS62VK7BBXJJ5QFEZ7DR3KBBN6K2KQ")
        self.assertEqual(creds["developer_id"], "7321338056517676625")

    def test_blocked_status(self) -> None:
        self.assertTrue(is_blocked_status("Бан", ["Бан", "Отлёт"]))
        self.assertFalse(is_blocked_status("В модерации", ["Бан"]))
        self.assertEqual(normalize_status("В.  Модерации"), "в модерации")

    def test_count_uploads_in_window(self) -> None:
        today = date(2026, 7, 15)
        records = [
            {"uploaded_on": date(2026, 7, 14)},
            {"uploaded_on": date(2026, 7, 1)},
            {"moderation_on": date(2026, 6, 20)},
            {"uploaded_on": "bad"},
        ]
        self.assertEqual(count_uploads_in_window(records, days=7, today=today), 1)
        self.assertEqual(count_uploads_in_window(records, days=30, today=today), 3)


class ConfigHelpersTests(unittest.TestCase):
    def test_mask_secrets(self) -> None:
        masked = mask_secrets({"email": "a@b.c", "password": "secret123", "nested": {"octo_api_token": "tok"}})
        self.assertEqual(masked["email"], "••@b.c")
        self.assertTrue(str(masked["password"]).startswith("•"))
        self.assertTrue(str(masked["nested"]["octo_api_token"]).startswith("•"))

    def test_merge_site_fields(self) -> None:
        merged = merge_site_fields(
            {"login_url": "old", "extra": 1},
            login_url="https://crm/login",
            consoles_url="https://crm/consoles",
            email="user@example.com",
            password="pw",
        )
        self.assertEqual(merged["login_url"], "https://crm/login")
        self.assertEqual(merged["consoles_url"], "https://crm/consoles")
        self.assertEqual(merged["email"], "user@example.com")
        self.assertEqual(merged["password"], "pw")
        self.assertEqual(merged["extra"], 1)

    def test_atomic_write_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cfg.json"
            atomic_write_json(path, {"ok": True, "n": 2})
            self.assertEqual(read_json(path), {"ok": True, "n": 2})


if __name__ == "__main__":
    unittest.main()
