import json
import tempfile
import threading
import time
import io
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from skills.grass import grass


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

    def test_simple_grass_reply(self):
        answer = grass.format_result(grass.result("partial", visible_networks=4,
            connected=0, unknown=4, points={"epoch_network_points":12.506}))
        self.assertIn("可见网络：4", answer)
        self.assertIn("在线数量尚未确认", answer)
        self.assertIn("12.506", answer)
        self.assertNotIn("在线 0", answer)

    def test_compact_skill_output(self):
        raw = grass.validate_extension_result({"status":"partial",
            "networks":[{"status":"connected"},{"status":"disconnected"},
                        {"status":"disconnected"},{"status":"disconnected"}],
            "points":{"epoch_network_points":12.506,"epoch_uptime_points":73530.6}})
        self.assertNotIn("networks", raw)
        self.assertEqual(grass.compact_result(raw), {"status":"partial",
            "connected":1,"epoch_network_points":12.506,
            "epoch_uptime_points":73530.6})
        self.assertIsNone(grass.compact_result(grass.result("partial",
            visible_networks=4,connected=0,unknown=4,points={}))["connected"])
        self.assertEqual(grass.compact_result(grass.result("login_required")),
                         {"status":"login_required"})

    def test_extension_result_rebuilt_without_private_fields(self):
        obj = grass.validate_extension_result({"status":"partial", "points":{"today_points":25},
            "networks":[{"status":"connected","network_score":95,"uptime_points":30,
                         "ip":"192.0.2.1","name":"private device"}]})
        self.assertEqual(obj["connected"],1)
        self.assertEqual(obj["points"]["today_points"],25)
        self.assertNotIn("192.0.2", json.dumps(obj))
        self.assertNotIn("private device", json.dumps(obj))
        for payload in (
            {"status":"partial","points":{"today_points":float("nan")},"networks":None},
            {"status":"partial","points":{"token":1},"networks":None},
            {"status":"partial","points":{},"networks":[]},
            {"status":"partial","points":{},"networks":[{"status":"connected","network_score":101}]},
        ):
            with self.assertRaises(ValueError):
                grass.validate_extension_result(payload)

    def test_native_message_round_trip(self):
        stream = io.BytesIO()
        grass.native_write(stream, {"type":"check", "id":"a"*32})
        stream.seek(0)
        self.assertEqual(grass.native_read(stream), {"type":"check", "id":"a"*32})

    def test_native_message_rejects_bad_frame(self):
        for raw in (struct.pack("<I", 128001), struct.pack("<I", 2)+b"[]",
                    struct.pack("<I", 20)+b"{}"):
            with self.assertRaises((ValueError, EOFError)):
                grass.native_read(io.BytesIO(raw))

    def test_pipe_address_is_local_and_key_specific(self):
        self.assertTrue(grass.pipe_address("a"*64).startswith(r"\\.\pipe\EVA-Grass-"))
        self.assertNotEqual(grass.pipe_address("a"*64), grass.pipe_address("b"*64))
        self.assertNotIn("a"*64, grass.pipe_address("a"*64))

if __name__ == "__main__":
    unittest.main()
