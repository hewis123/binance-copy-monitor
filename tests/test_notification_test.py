from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from yingcapital_monitor.app import send_test
from yingcapital_monitor.config import Settings


class NotificationTest(unittest.TestCase):
    def test_connectivity_test_is_labeled_and_preserves_state(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            state_path.write_text("unchanged", encoding="utf-8")
            settings = Settings("5075281354358777856", "熬鹰资本", "Asia/Shanghai", state_path, "test-token", "123")
            with patch("yingcapital_monitor.app.TelegramNotifier") as notifier:
                self.assertEqual(send_test(settings), 0)
                message = notifier.return_value.send_text.call_args.args[0]
                self.assertIn("不代表交易员发生了交易", message)
                self.assertIn("+08:00", message)
                notifier.return_value.send_telegram.assert_not_called()
            self.assertEqual(state_path.read_text(encoding="utf-8"), "unchanged")
