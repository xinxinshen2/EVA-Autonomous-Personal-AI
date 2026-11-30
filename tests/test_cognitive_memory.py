import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import eva


class CognitiveMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data, self.old_pem = eva.DATA, eva.LOCAL_PEM
        eva.DATA = Path(self.tmp.name)
        eva.LOCAL_PEM = eva.DATA / "missing.pem"
        self.s = eva.settings() | {"embedding": "", "private_sync": False}

    def tearDown(self):
        eva.DATA, eva.LOCAL_PEM = self.old_data, self.old_pem
        self.tmp.cleanup()

    def test_cognitive_priority_and_raw_evidence(self):
        eva.remember("user", "robotics project detail", self.s)
        eva.remember("assistant", "robotics project discussion", self.s)
        eva.remember("profile_note", "robotics project is ongoing", self.s)
        result = eva.retrieve("robotics project", self.s)
        self.assertTrue(result.startswith("profile_note (memory recorded:"))
        self.assertIn("robotics project detail", result)
        self.assertIn("user (message sent:", result)

    def test_empty_note_and_deduplication(self):
        with patch("core.eva.llm", return_value={"note": ""}):
            eva.extract_cognitive_memory(self.s, "hi", "hello")
        self.assertEqual(eva.rows("SELECT body FROM memories"), [])
        with patch("core.eva.llm", return_value={"note": "User is working on robotics"}):
            for _ in range(2):
                eva.extract_cognitive_memory(self.s, "I am working on robotics", "Good",
                                             source="chat:1:2")
        self.assertEqual(eva.rows("SELECT kind,body,source FROM memories"), [{
            "kind": "profile_note", "body": "User is working on robotics", "source": "chat:1:2"}])

    def test_extraction_failure_does_not_erase_raw_chat(self):
        eva.save_settings(self.s)
        with patch("core.eva.stream_request", side_effect=['{"action":"reply","city":"","days":3}', "Hello"]), \
                patch("core.eva.llm", side_effect=RuntimeError("extract failed")):
            self.assertEqual(eva.chat({"message": "Hi"})["answer"], "Hello")
        self.assertEqual(eva.rows("SELECT kind,body FROM memories ORDER BY id"),
                         [{"kind": "user", "body": "Hi"},
                          {"kind": "assistant", "body": "Hello"}])


if __name__ == "__main__":
    unittest.main()
