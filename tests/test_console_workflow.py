"""Local console workflow status tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import console_workflow as workflow
from ui.components.widgets import status_kind_from_text


class ConsoleWorkflowTests(unittest.TestCase):
    def test_status_kind_test(self) -> None:
        self.assertEqual(status_kind_from_text("Отправлен в тестовый"), "test")
        self.assertEqual(status_kind_from_text("В публикацию"), "publication")

    def test_mark_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workflow.json"
            with patch.object(workflow, "WORKFLOW_PATH", path):
                changed = workflow.mark_sent_to_test(
                    ["1506", "1507"],
                    crm_statuses={"1506": "В публикацию", "1507": "В публикацию"},
                )
                self.assertEqual(changed, 2)
                self.assertEqual(workflow.get_workflow_status("1506"), workflow.STATUS_TEST)
                self.assertEqual(workflow.effective_status("1506", "В публикацию"), workflow.STATUS_TEST)
                self.assertEqual(workflow.mark_sent_to_test(["1506"]), 0)
                cleared = workflow.clear_workflow_status(["1506"])
                self.assertEqual(cleared, 1)
                self.assertEqual(workflow.effective_status("1506", "В публикацию"), "В публикацию")


if __name__ == "__main__":
    unittest.main()
