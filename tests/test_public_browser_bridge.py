import io
import unittest
from unittest.mock import patch
from skills.browser_bridge import bridge

class PublicBridgeTests(unittest.TestCase):
    def test_message_round_trip(self):
        stream = io.BytesIO()
        bridge.native_write(stream, {"type":"ready"})
        stream.seek(0)
        self.assertEqual(bridge.native_read(stream), {"type":"ready"})

    def test_allowlist_and_result_sanitization(self):
        with patch.object(bridge, "pairing_key") as key:
            self.assertEqual(bridge.request("arbitrary_url")["status"], "bridge_error")
            key.assert_not_called()
        self.assertEqual(bridge.validate_result("check_alas", {"status":"running","password":"secret"}), {"status":"running"})
        self.assertEqual(bridge.validate_result("check_alas", {"status":"partial"}), {"status":"unknown"})
        with self.assertRaises(ValueError):
            bridge.validate_result("start_alas", {})

    def test_missing_pairing_key(self):
        with patch.object(bridge, "pairing_key", return_value=None):
            self.assertEqual(bridge.request("check")["status"], "setup_required")
