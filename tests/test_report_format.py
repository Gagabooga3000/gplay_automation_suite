"""Tests for daily report formatting."""

from __future__ import annotations

import unittest

from services.telegram_report import DailyReport, format_daily_report, format_worked_duration


class ReportFormatTests(unittest.TestCase):
    def test_worked_exact_hours(self) -> None:
        self.assertEqual(format_worked_duration("11:00", "19:00"), "8 часов")
        self.assertEqual(format_worked_duration("10:00", "11:00"), "1 час")
        self.assertEqual(format_worked_duration("10:00", "12:00"), "2 часа")

    def test_worked_with_minutes(self) -> None:
        self.assertEqual(format_worked_duration("11:00", "19:30"), "8 часов 30 минут")
        self.assertEqual(format_worked_duration("09:00", "09:01"), "1 минута")
        self.assertEqual(format_worked_duration("09:00", "09:02"), "2 минуты")

    def test_report_body(self) -> None:
        text = format_daily_report(
            DailyReport(
                date="16.07.2026",
                employee="Павел",
                work_format="офис",
                start_time="11:00",
                end_time="19:00",
                tasks=["сделал 10 приложений", "залил 10 приложений"],
            )
        )
        self.assertEqual(
            text,
            "📅 ЕЖЕДНЕВНЫЙ ОТЧЁТ\n"
            "Дата: 16.07.2026\n"
            "\n"
            "👤 Сотрудник: Павел\n"
            "🏢 Формат работы: офис\n"
            "⏰ Период работы: 11:00-19:00\n"
            "⌛️ Фактически отработано: 8 часов\n"
            "\n"
            "✅ ДВИЖЕНИЕ ПО ЗАДАЧАМ:\n"
            "1. сделал 10 приложений\n"
            "2. залил 10 приложений",
        )


if __name__ == "__main__":
    unittest.main()
