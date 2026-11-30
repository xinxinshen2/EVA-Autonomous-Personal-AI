import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from core import eva
from fastapi import HTTPException


class WebStreamingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data, self.old_pem = eva.DATA, eva.LOCAL_PEM
        eva.DATA = Path(self.tmp.name)
        eva.LOCAL_PEM = eva.DATA / "missing.pem"
        eva.save_settings(eva.settings() | {"embedding": ""})

    def tearDown(self):
        eva.DATA, eva.LOCAL_PEM = self.old_data, self.old_pem
        self.tmp.cleanup()

    def model(self, lines):
        response = MagicMock()
        response.iter_lines.return_value = iter(json.dumps(line) for line in lines)
        manager = MagicMock()
        manager.__enter__.return_value = response
        return manager

    def test_tokens_and_completion(self):
        events = []
        with patch("core.eva.httpx.stream", return_value=self.model([
            {"message": {"thinking": "not displayed"}, "done": False},
            {"message": {"content": "你好"}, "done": False},
            {"message": {"content": "！"}, "done": True},
        ])) as request:
            result = eva.llm_stream(eva.settings(), "system", "prompt", events.append)
        self.assertEqual(result, "你好！")
        self.assertEqual(events, [{"type": "delta", "text": "你好"}, {"type": "delta", "text": "！"}])
        self.assertTrue(request.call_args.kwargs["json"]["stream"])

    def test_truncated_stream_not_saved(self):
        events = []
        with patch("core.eva.httpx.stream", return_value=self.model([
            {"message": {"content": "partial"}, "done": False},
        ])):
            with self.assertRaises(HTTPException):
                eva.run_chat({"message": "hello"}, events.append)
        self.assertEqual(eva.rows("SELECT body FROM memories"), [])
        self.assertEqual(events, [])  # hidden selector output is never streamed

    def test_completed_stream_saved_once(self):
        events = []
        with patch("core.eva.httpx.stream", side_effect=[self.model([
            {"message": {"content": '{"action":"reply","city":"","days":3}'}, "done": True},
        ]), self.model([
            {"message": {"content": "完整回答"}, "done": True},
        ])]), patch("core.eva.llm", return_value={"note": ""}):
            result = eva.run_chat({"message": "hello"}, events.append)
        self.assertEqual(result["answer"], "完整回答")
        self.assertEqual(eva.rows("SELECT kind,body FROM memories ORDER BY id"), [
            {"kind": "user", "body": "hello"}, {"kind": "assistant", "body": "完整回答"}])
        self.assertEqual(events[-1], {"type": "saving"})

    def test_nonstreaming_endpoint_uses_same_selector(self):
        with patch("core.eva.stream_request", side_effect=['{"action":"reply","city":"","days":3}', "complete response"]), \
                patch("core.eva.llm", return_value={"note": ""}), \
                patch("core.eva.llm_stream") as streaming:
            result = eva.chat({"message": "hi"})
        streaming.assert_not_called()
        self.assertEqual(result["answer"], "complete response")


if __name__ == "__main__":
    unittest.main()
