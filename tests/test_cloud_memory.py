import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import rsa

from core import eva, task_memory as tm
from memory import cloud_memory as cm
from memory import private_memory as pm


class Remote:
    repo = "test/EVA-Private-Memory"

    def __init__(self):
        self.files = {}
        self.fail_index = False
        self.reads = []
        self.writes = []

    def check(self):
        pass

    def close(self):
        pass

    def get(self, path):
        self.reads.append(path)
        return self.files.get(path, (None, None))

    def put(self, path, raw, sha=None):
        if self.files.get(path, (None, None))[1] != sha:
            raise ValueError("conflict")
        if path == cm.INDEX and self.fail_index:
            raise OSError("offline")
        digest = pm.digest(raw)
        self.files[path] = (raw, digest)
        self.writes.append(path)
        return digest

    def read_snapshot(self, key):
        return None, None


class CloudMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, self.pem = eva.DATA, eva.LOCAL_PEM
        eva.LOCAL_PEM = Path(self.tmp.name) / "missing.pem"
        eva.DATA = Path(self.tmp.name) / "a"
        self.remote = Remote()

    def tearDown(self):
        eva.DATA, eva.LOCAL_PEM = self.old, self.pem
        self.tmp.cleanup()

    def add(self, text):
        eva.remember("user", text, eva.settings() | {"embedding": ""})

    def sync(self):
        return cm.sync(eva.db, eva.DATA, self.remote, self.key)

    def stats(self):
        with eva.db() as c:
            return cm.status(c)

    def test_incremental_and_lazy_restore(self):
        with patch.object(cm, "CACHE_ROWS", 2), patch.object(cm, "RECENT_PAGES", 1):
            self.add("old robotics motor calibration")
            self.assertEqual(self.sync(), "uploaded")
            before = set(self.remote.files)
            self.add("recent swimming")
            self.assertEqual(self.sync(), "uploaded")
            self.add("recent cooking")
            self.assertEqual(self.sync(), "uploaded")
            self.assertEqual(self.stats(), {"cloud_count": 3, "pending_count": 0, "cached_count": 2})
            self.assertTrue(before.issubset(self.remote.files))
            self.assertEqual(self.sync(), "unchanged")
            self.assertFalse(any(b"old robotics" in raw for raw, _ in self.remote.files.values()))
            eva.DATA = Path(self.tmp.name) / "b"
            self.assertEqual(self.sync(), "restored")
            self.assertEqual(self.stats(), {"cloud_count": 3, "pending_count": 0, "cached_count": 1})
            self.assertEqual(eva.rows("SELECT body FROM memories")[0]["body"], "recent cooking")
            found = cm.archive_candidates(eva.db, "robotics calibration", lambda: self.remote, lambda: self.key)
            self.assertEqual([m["body"] for m in found], ["old robotics motor calibration"])
            self.add("after restore")
            self.assertEqual(self.sync(), "uploaded")
            self.assertEqual(self.stats()["cloud_count"], 4)

    def test_offline_keeps_pending_and_no_eviction(self):
        with patch.object(cm, "CACHE_ROWS", 1):
            self.add("first message")
            self.sync()
            self.add("second message")
            self.remote.fail_index = True
            with self.assertRaises(OSError):
                self.sync()
            self.assertEqual(self.stats(), {"cloud_count": 1, "pending_count": 1, "cached_count": 2})
            self.remote.fail_index = False
            self.sync()
            self.assertEqual(self.stats(), {"cloud_count": 2, "pending_count": 0, "cached_count": 1})

    def test_remote_conflict_preserves_pending(self):
        self.add("original")
        self.sync()
        eva.DATA = Path(self.tmp.name) / "b"
        self.sync()
        self.add("device b")
        self.sync()
        eva.DATA = Path(self.tmp.name) / "a"
        self.add("device a unsynced")
        with self.assertRaises(ValueError):
            self.sync()
        self.assertIn("device a unsynced", [m["body"] for m in eva.rows("SELECT body FROM memories")])

    def test_unchanged_metadata_does_not_rewrite(self):
        self.add("first")
        self.sync()
        with eva.db() as c:
            before = c.execute("SELECT meta_ref FROM cloud_state").fetchone()[0]
        self.add("second")
        self.sync()
        with eva.db() as c:
            after = c.execute("SELECT meta_ref FROM cloud_state").fetchone()[0]
        self.assertEqual(before, after)

    def test_optional_encryption_mixed_archive(self):
        self.add("encrypted first message")
        self.sync()
        first_index = json.loads(self.remote.files[cm.INDEX][0])
        self.assertEqual(first_index["version"], 1)
        self.assertEqual(cm.sync(eva.db, eva.DATA, self.remote, self.key, encrypt=False), "unchanged")
        self.add("compressed second message")
        self.assertEqual(cm.sync(eva.db, eva.DATA, self.remote, self.key, encrypt=False), "uploaded")
        ref = json.loads(self.remote.files[cm.INDEX][0])
        self.assertEqual(ref["version"], 2)
        idx = json.loads(cm.read_object(self.remote, self.key, ref))
        self.assertEqual([p["ref"]["version"] for p in idx["pages"]], [1, 2])
        self.assertEqual(idx["meta_ref"]["version"], 1)
        self.assertEqual(cm.page_records(self.remote, self.key, idx["pages"][1])[0]["body"],
                         "compressed second message")
        self.add("encrypted third message")
        self.sync()
        ref = json.loads(self.remote.files[cm.INDEX][0])
        self.assertEqual(ref["version"], 1)
        idx = json.loads(cm.read_object(self.remote, self.key, ref))
        self.assertEqual([p["ref"]["version"] for p in idx["pages"]], [1, 2, 1])
        eva.DATA = Path(self.tmp.name) / "mixed-restore"
        self.assertEqual(self.sync(), "restored")
        self.assertEqual([r["body"] for r in eva.rows("SELECT body FROM memories ORDER BY id")],
                         ["encrypted first message", "compressed second message", "encrypted third message"])

    def test_unencrypted_object_integrity(self):
        ref = cm.write_object(self.remote, self.key, b"test data", encrypt=False)
        self.assertEqual(cm.read_object(self.remote, None, ref), b"test data")
        with self.assertRaises(ValueError):
            cm.read_object(self.remote, None, ref | {"size": ref["size"] + 1})

    def test_owner_task_restores_even_after_original_chat_leaves_cache(self):
        # Old cloud metadata without a task queue must remain readable.
        self.add("original conversation")
        self.assertEqual(self.sync(), "uploaded")
        task_id = eva.remember("user", "查《大奉打更人》的男主角", eva.settings() | {"embedding": ""})
        operation = json.dumps({"operation":"add","question":"《大奉打更人》的男主角叫什么？","cancel_id":0}, ensure_ascii=False)
        self.assertTrue(tm.apply_scan(eva, operation, 0, task_id))
        self.assertEqual(self.sync(), "uploaded")
        with patch.object(cm, "CACHE_ROWS", 1), patch.object(cm, "RECENT_PAGES", 1):
            self.add("later unrelated dialogue")
            self.assertEqual(self.sync(), "uploaded")
            eva.DATA = Path(self.tmp.name) / "task-restore"
            self.assertEqual(self.sync(), "restored")
            self.assertFalse(eva.rows("SELECT id FROM memories WHERE id=?", (task_id,)))
            self.assertEqual(tm.next_task(eva)["question"], "《大奉打更人》的男主角叫什么？")
            self.assertEqual(tm.read(eva)["cursor"], task_id)
            self.assertTrue(tm.update(eva, task_id, status="ready", report="已取得查询结果"))
            self.assertEqual(self.sync(), "uploaded")
            eva.DATA = Path(self.tmp.name) / "result-restore"
            self.assertEqual(self.sync(), "restored")
            self.assertEqual(tm.next_task(eva)["status"], "ready")
            self.assertEqual(tm.next_task(eva)["report"], "已取得查询结果")
            self.assertTrue(tm.finish(eva, task_id))
            self.assertEqual(self.sync(), "uploaded")
            eva.DATA = Path(self.tmp.name) / "completed-restore"
            self.assertEqual(self.sync(), "restored")
            self.assertFalse(tm.pending(eva))
            self.assertEqual(tm.read(eva)["cursor"], task_id)
            self.assertEqual(eva.rows("SELECT body FROM memories WHERE source=?", ("owner_task:result:"+str(task_id),))[0]["body"], "已取得查询结果")

    def test_chinese_keyword_matching(self):
        self.assertIn("机器人", "机器人的马达")
        self.assertTrue(cm.terms("机器人") & cm.terms("我喜欢机器人的马达"))


if __name__ == "__main__":
    unittest.main()
