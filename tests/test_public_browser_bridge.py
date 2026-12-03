import io
import unittest
from unittest.mock import patch
from skills.browser_bridge import bridge
from skills.browser_bridge.protocol import validate_spec, validate_response

SPEC={"url":"https://example.com/","origins":["https://example.com"],"fields":{"state":{"mode":"match","selector":"#status","pattern":"^running$"}},"required":["state"]}
class PublicBridgeTests(unittest.TestCase):
    def test_round_trip(self):
        stream=io.BytesIO()
        bridge.native_write(stream,{"type":"ready"})
        stream.seek(0)
        self.assertEqual(bridge.native_read(stream),{"type":"ready"})
    def test_bounded_rules(self):
        self.assertEqual(validate_spec(SPEC),SPEC)
        for invalid in ("arbitrary_url",{**SPEC,"url":"https://evil.test/"},{**SPEC,"url":"https://example.com/?secret=x"},{**SPEC,"fields":{"state":{"mode":"match","selector":"input[type=password]","pattern":".*"}}}):
            with self.assertRaises((ValueError,TypeError)):validate_spec(invalid)
        self.assertEqual(validate_response(SPEC,{"status":"ok","fields":{"state":["running"],"password":["secret"]}}),{"status":"ok","fields":{"state":["running"]}})
        self.assertEqual(validate_response(SPEC,{"status":"ok","fields":{"state":["secret"]}}),{"status":"bridge_error"})
    def test_missing_key(self):
        with patch.object(bridge,"pairing_key",return_value=None):
            self.assertEqual(bridge.request(SPEC)["status"],"setup_required")
            self.assertEqual(bridge.request("start")["status"],"invalid_rule")
