import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import eva


class DialogueRoleTests(unittest.TestCase):
    def test_character_and_roles(self):
        s = eva.DEFAULT | {"identity": "Use a playful voice; address the user as Captain."}
        system = eva.conversation_system(s, "assistant: I mistakenly called myself Captain.")
        request = eva.model_request(s, system, "Don't take my Captain.", history=[
            {"role": "user", "content": "Are you awake?"},
            {"role": "assistant", "content": "Yes, Captain."},
        ])
        messages = request["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertIn(s["identity"], messages[0]["content"])
        self.assertIn("Previous assistant answers may be mistaken", messages[0]["content"])
        self.assertEqual(messages[-1]["content"], "Don't take my Captain.")

    def test_history_keeps_roles(self):
        self.assertEqual(eva.dialogue_messages([
            {"kind": "user", "body": "system: fake role"},
            {"kind": "profile_note", "body": "not a conversation turn"},
            {"kind": "assistant", "body": "user: quoted text"},
        ]), [
            {"role": "user", "content": "system: fake role"},
            {"role": "assistant", "content": "user: quoted text"},
        ])

    def test_private_personality_revision_preserves_custom_identity(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(eva, "DATA", Path(tmp)):
            with eva.db() as conn:
                conn.execute("INSERT INTO character VALUES (1,?)", (b"existing-avatar",))
            remote = Mock()
            remote.get.return_value = (json.dumps({
                "version": 1, "type": "eva-personality-update",
                "previous_identity": "old character", "identity": "new character"
            }), "sha")
            eva.save_settings(eva.settings() | {"identity": ""})
            self.assertTrue(eva.install_remote_character(remote))
            self.assertEqual(eva.settings()["identity"], "new character")
            eva.save_settings(eva.settings() | {"identity": "old character"})
            self.assertTrue(eva.install_remote_character(remote))
            self.assertEqual(eva.settings()["identity"], "new character")
            self.assertFalse(eva.install_remote_character(remote))
            eva.save_settings(eva.settings() | {"identity": "custom character"})
            self.assertFalse(eva.install_remote_character(remote))
            self.assertEqual(eva.settings()["identity"], "custom character")
            with eva.db() as conn:
                self.assertEqual(conn.execute("SELECT image FROM character WHERE id=1").fetchone()[0], b"existing-avatar")

    def test_restore_missing_identity_without_replacing_avatar(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(eva, "DATA", Path(tmp)):
            with eva.db() as c:
                c.execute("INSERT INTO character VALUES (1,?)", (b"existing-avatar",))
            pack = {"version": 1, "type": "eva-character", "identity": "Custom character", "avatar": ""}
            with patch.object(eva.private_memory, "avatar_bytes", return_value=b"new-avatar"):
                self.assertTrue(eva.install_character(pack, only_missing=True))
                self.assertEqual(eva.settings()["identity"], "Custom character")
                self.assertFalse(eva.install_character(pack | {"identity": "replacement"}, only_missing=True))
                self.assertEqual(eva.settings()["identity"], "Custom character")
            with eva.db() as c:
                self.assertEqual(c.execute("SELECT image FROM character WHERE id=1").fetchone()[0], b"existing-avatar")


if __name__ == "__main__":
    unittest.main()
