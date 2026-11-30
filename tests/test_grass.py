import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import grass


class GrassTests(unittest.TestCase):
    def test_explicit_status_only(self):
        self.assertEqual(grass.state_of("Connected"), "connected")
        self.assertEqual(grass.state_of("Disconnected"), "disconnected")
        self.assertEqual(grass.state_of("Time Connected"), "unknown")
        self.assertEqual(grass.state_of("green"), "unknown")

    def test_network_table(self):
        headers = ["Status", "Name", "IP", "Time Connected", "Network Score", "Uptime Points Earned"]
        rows = [
            {"cells": ["Connected", "one", "192.0.2.1", "3h", "95%", "1,234.50"]},
            {"cells": ["Disconnected", "two", "192.0.2.2", "0h", "0%", "20"]},
            {"cells": ["", "three", "192.0.2.3", "0h", "—", "—"]},
        ]
        parsed = grass.parse_table(headers, rows)
        self.assertEqual([x["status"] for x in parsed], ["connected", "disconnected", "unknown"])
        self.assertEqual(parsed[0]["network_score"], 95)
        self.assertEqual(parsed[0]["uptime_points"], 1234.5)
        self.assertIsNone(parsed[2]["network_score"])
        self.assertNotIn("192.0.2", json.dumps(parsed))
        self.assertIsNone(grass.parse_table(headers, []))
        self.assertIsNone(grass.parse_table(["Name", "Score"], rows))

    def test_points_labels(self):
        values = grass.points_from_text("Epoch Network Earnings:\n1,234.56\nToday’s unrelated value\n999\nToday Uptime Points: 25\nEpoch 9 Earnings: 5000")
        self.assertEqual(values, {"epoch_network_points": 1234.56, "today_uptime_points": 25, "epoch_points": 5000})

    def test_login_reminder_dedup_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(grass, DATA=root, CACHE=root/"last_status.json",
                                NOTICE=root/"login_notice", READY=root/"enabled"):
                self.assertFalse(grass.due())
                self.assertEqual(grass.check_status()["status"], "setup_required")
                expired = grass.result("login_required")
                self.assertTrue(grass.needs_login_notice(expired))
                grass.mark_login_notified()
                self.assertFalse(grass.needs_login_notice(expired))
                grass.save_local(grass.result("partial", points={"today_points": 10}))
                self.assertTrue(grass.needs_login_notice(expired))
                (root/"enabled").touch()
                self.assertFalse(grass.due())

    def test_failure_not_reported_as_zero(self):
        self.assertNotIn("在线 0", grass.format_result(grass.result("login_required")))
        self.assertIn("重新登录", grass.format_result(grass.result("login_required")))
        self.assertTrue(grass.wants_check("EVA 帮我看看 Grass 设备"))
        self.assertFalse(grass.wants_check("hello"))

if __name__ == "__main__":
    unittest.main()
