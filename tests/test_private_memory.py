import json
import base64
import io
from PIL import Image
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric import rsa

from core import eva
from memory import private_memory as pm


class FakeRemote:
    repo = "example/EVA-Private-Memory"

    def __init__(self):
        self.raw = None
        self.sha = None
        self.writes = 0

    def read_snapshot(self, key):
        return self.raw, self.sha

    def write_snapshot(self, raw, key, expected):
        if expected != self.sha:
            raise ValueError("conflict")
        self.raw = raw
        self.writes += 1
        self.sha = str(self.writes)
        return self.sha


class PrivateMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = eva.DATA
        self.old_pem = eva.LOCAL_PEM
        eva.LOCAL_PEM = Path(self.temp.name) / 'test-key.pem'
        eva.DATA = Path(self.temp.name) / "a"
        self.remote = FakeRemote()

    def tearDown(self):
        eva.DATA = self.old
        eva.LOCAL_PEM = self.old_pem
        self.temp.cleanup()

    def switch(self, name):
        eva.DATA = Path(self.temp.name) / name

    def sync(self, mode="auto"):
        return pm.sync(eva.db, eva.DATA, self.remote, self.key, mode)

    def test_seal_integrity_and_wrong_key(self):
        raw = b"private conversations must stay encrypted"
        manifest, cipher = pm.seal(raw, self.key)
        self.assertNotIn(raw, cipher)
        self.assertEqual(pm.unseal(manifest, cipher, self.key), raw)
        with self.assertRaises(ValueError):
            pm.unseal(manifest, cipher[:-1]+bytes([cipher[-1]^1]), self.key)
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with self.assertRaises(ValueError):
            pm.unseal(manifest, cipher, other)

    def test_snapshot_excludes_credentials_and_vectors(self):
        s = eva.settings() | {"embedding": "", "profile": "likes robots",
                              "pem_path": "/do-not-export.pem", "app_id": "123456",
                              "private_sync": True, "identity": "brief"}
        eva.save_settings(s)
        eva.remember("user", "hello", s)
        with eva.db() as c:
            raw = pm.snapshot(c)
        value = pm.validate(raw)
        self.assertEqual(value["profile"], "likes robots")
        self.assertEqual(value["identity"], "brief")
        self.assertNotIn(b"do-not-export", raw)
        self.assertNotIn(b"123456", raw)
        self.assertNotIn(b"private_sync", raw)
        self.assertNotIn(b"vector", raw)

    def test_upload_noop_and_restore_on_new_device(self):
        s = eva.settings() | {"embedding": "", "profile": "likes robots"}
        eva.save_settings(s)
        eva.remember("knowledge", "robots and motors", s)
        self.assertEqual(self.sync(), "uploaded")
        self.assertEqual(self.sync(), "unchanged")
        self.assertEqual(self.remote.writes, 1)
        self.switch("b")
        eva.save_settings(eva.settings() | {"embedding": "", "app_id": "777"})
        self.assertEqual(self.sync(), "restored")
        self.assertEqual(eva.settings()["app_id"], "777")
        self.assertEqual(eva.settings()["profile"], "likes robots")
        self.assertIn("robots and motors", eva.retrieve("robots", eva.settings()))

    def test_conflict_and_explicit_recovery(self):
        s = eva.settings() | {"embedding": "", "profile": "first device"}
        eva.save_settings(s)
        self.sync()
        self.switch("b")
        eva.save_settings(eva.settings() | {"embedding": "", "profile": "second device"})
        with self.assertRaises(ValueError):
            self.sync()
        self.assertEqual(eva.settings()["profile"], "second device")
        self.assertEqual(self.remote.writes, 1)
        self.assertEqual(self.sync("restore"), "restored")
        self.assertEqual(eva.settings()["profile"], "first device")
        backups = list(eva.DATA.glob("pre-restore-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text())["profile"], "second device")

    def test_remote_change_pulls_only_if_local_unchanged(self):
        eva.save_settings(eva.settings() | {"embedding": "", "profile": "initial"})
        self.sync()
        self.switch("b")
        self.sync()
        eva.save_settings(eva.settings() | {"profile": "updated remotely"})
        self.sync()
        self.switch("a")
        self.assertEqual(self.sync(), "restored")
        self.assertEqual(eva.settings()["profile"], "updated remotely")

    def test_private_visibility_guard(self):
        client = Mock()
        response = Mock()
        response.json.return_value = {"private": False, "visibility": "public", "full_name": self.remote.repo}
        client.get.return_value = response
        remote = pm.Remote(self.remote.repo, {}, client)
        with self.assertRaises(ValueError):
            remote.put("memory/manifest.json", b"secret")
        client.put.assert_not_called()

    def test_public_publisher_rejects_private_target(self):
        with patch("core.eva.github_token") as auth:
            with self.assertRaises(ValueError):
                eva.publish_discovery({"id": "hn:123"}, eva.settings() | {"repo": self.remote.repo})
            auth.assert_not_called()

    def test_public_source_whitelist(self):
        self.assertEqual(eva.public_source("hn:123")[0], "https://news.ycombinator.com/item?id=123")
        with self.assertRaises(ValueError):
            eva.public_source("https://example.org/private")

    def test_character_import_and_encrypted_restore(self):
        image = io.BytesIO()
        Image.new("RGB", (24, 32), (120, 210, 230)).save(image, format="JPEG")
        raw = image.getvalue()
        avatar = base64.b64encode(raw).decode("ascii")
        eva.save_settings(eva.settings() | {"embedding": ""})
        eva.remember("user", "preserve this chat", eva.settings())
        eva.character_import({"version": 1, "type": "eva-character",
                              "identity": "private personality", "avatar": avatar})
        with eva.db() as db:
            snapshot = pm.snapshot(db)
        self.assertEqual(pm.validate(snapshot)["version"], 2)
        manifest, encrypted = pm.seal(snapshot, self.key)
        self.assertEqual(pm.unseal(manifest, encrypted, self.key), snapshot)
        self.assertEqual(self.sync(), "uploaded")
        self.switch("b")
        self.assertEqual(self.sync(), "restored")
        self.assertEqual(eva.settings()["identity"], "private personality")
        self.assertEqual(eva.character_avatar().body, raw)
        self.assertEqual(eva.rows("SELECT body FROM memories")[0]["body"], "preserve this chat")

    def test_avatar_validation(self):
        with self.assertRaises((ValueError, OSError)):
            pm.avatar_bytes(base64.b64encode(b"not an image").decode("ascii"))

    def test_remote_character_only_installs_when_missing(self):
        image = io.BytesIO()
        Image.new("RGB", (24, 32), (120, 210, 230)).save(image, format="JPEG")
        pack = {"version": 1, "type": "eva-character",
                "identity": "seed personality", "avatar": base64.b64encode(image.getvalue()).decode("ascii")}
        eva.save_settings(eva.settings() | {"identity": "existing custom personality"})
        remote = Mock()
        # The current restore path checks the optional revision before bootstrap.
        remote.get.side_effect = lambda name: (
            (json.dumps(pack).encode(), "seed-sha") if name == "character/bootstrap.json" else (None, None)
        )
        self.assertTrue(eva.install_remote_character(remote))
        self.assertEqual(eva.settings()["identity"], "existing custom personality")
        self.assertEqual(eva.character_avatar().body, image.getvalue())
        self.assertFalse(eva.install_remote_character(remote))
        self.assertEqual([entry.args[0] for entry in remote.get.call_args_list],
                         ["character/personality-update.json", "character/bootstrap.json",
                          "character/personality-update.json"])

    def test_defaults(self):
        s = eva.settings()
        self.assertFalse(s["private_sync"])
        self.assertFalse(s["publish"])
        self.assertIn("9b", s["model"])


if __name__ == "__main__":
    unittest.main()
