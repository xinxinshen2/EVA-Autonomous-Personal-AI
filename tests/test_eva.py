import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import eva


class EvaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = eva.DATA
        self.old_pem = eva.LOCAL_PEM
        eva.LOCAL_PEM = Path(self.temp.name) / 'test-key.pem'
        eva.DATA = Path(self.temp.name)

    def tearDown(self):
        eva.DATA = self.old
        eva.LOCAL_PEM = self.old_pem
        self.temp.cleanup()

    def test_default_private(self):
        s = eva.settings()
        self.assertFalse(s["publish"])
        self.assertFalse(s["autonomous"])

    def test_owner_auto_configuration(self):
        s = eva.settings()
        self.assertEqual(s["app_id"], "5979598")
        self.assertEqual(s["private_repo"], "xinxinshen2/EVA-Private-Memory")
        self.assertFalse(s["private_sync"])
        eva.LOCAL_PEM.touch()
        s = eva.settings()
        self.assertTrue(s["private_sync"])
        self.assertTrue(s["publish"])
        self.assertFalse(s["autonomous"])
        eva.save_settings(s | {"private_sync": False, "publish": False})
        self.assertFalse(eva.settings()["private_sync"])
        self.assertFalse(eva.settings()["publish"])

    def test_other_app_does_not_inherit_auto_sync(self):
        eva.LOCAL_PEM.touch()
        eva.save_settings({"app_id": "123"})
        self.assertFalse(eva.settings()["private_sync"])
        self.assertFalse(eva.settings()["publish"])

    def test_persistence_and_retrieval(self):
        s = eva.settings()
        s["embedding"] = ""
        s["profile"] = "likes robotics"
        eva.save_settings(s)
        self.assertEqual(eva.settings()["profile"], "likes robotics")
        eva.remember("knowledge", "robotics motors", s)
        self.assertIn("robotics motors", eva.retrieve("robotics", s))

    def test_cosine(self):
        self.assertAlmostEqual(eva.cosine([1, 0], [1, 0]), 1)
        self.assertEqual(eva.cosine([1, 0], [0, 1]), 0)
        self.assertEqual(eva.cosine([1], [1, 2]), 0)

    def test_public_source_identifier(self):
        self.assertTrue(eva.ARXIV_ID.fullmatch("2611.12345v1"))
        self.assertFalse(eva.ARXIV_ID.fullmatch("../../private"))
        with patch("core.eva.github_token") as auth:
            with self.assertRaises(ValueError):
                eva.publish_discovery({"id": "../../private"}, eva.settings())
            auth.assert_not_called()

    def test_source_repo_refused(self):
        s = eva.settings() | {"repo": "owner/EVA-Autonomous-Personal-AI"}
        with self.assertRaises(ValueError):
            eva.github_token(s)


if __name__ == "__main__":
    unittest.main()
