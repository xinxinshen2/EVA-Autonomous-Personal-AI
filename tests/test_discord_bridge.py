import json
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock
from threading import Lock
from integrations.discord_bridge import load_config, allowed, split_reply, generate_greeting, send_startup_greeting


class DiscordBridgeTests(unittest.TestCase):
    def test_config_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "discord.json"
            with self.assertRaises(ValueError):
                load_config(p)
            p.write_text(json.dumps({"bot_token": "a" * 60,
                                     "owner_user_id": "123456789012345678"}))
            self.assertEqual(load_config(p), ("a" * 60, 123456789012345678))
            p.write_text(json.dumps({"bot_token": "a" * 60, "owner_user_id": "bad"}))
            with self.assertRaises(ValueError):
                load_config(p)

    def test_owner_and_dm_only(self):
        msg = SimpleNamespace(guild=None, author=SimpleNamespace(bot=False, id=42),
                              channel=SimpleNamespace(recipient=object()))
        self.assertTrue(allowed(msg, 42))
        self.assertFalse(allowed(msg, 43))
        # discord.py Gateway DMChannel may not populate recipient metadata.
        msg.channel.recipient = None
        self.assertTrue(allowed(msg, 42))
        self.assertFalse(allowed(msg, 43))
        msg.guild = object()
        self.assertFalse(allowed(msg, 42))
        msg.guild = None
        msg.author.bot = True
        self.assertFalse(allowed(msg, 42))

    def test_generated_greeting_uses_model_and_releases_lock(self):
        eva = Mock()
        eva.STATE = {"sync_status": "restored", "activity": "idle"}
        eva.LOCK = Lock()
        eva.settings.return_value = {"thinking": True}
        eva.rows.return_value = [{"kind": "user", "body": "你好"}]
        eva.profile_context.return_value = "Character: friendly maid"
        eva.llm.side_effect = ["主人，早呀，我醒来啦！", "主人，新的一天开始啦，我醒来咯。"]
        first = generate_greeting(eva)
        second = generate_greeting(eva)
        self.assertNotEqual(first, second)
        self.assertEqual(eva.llm.call_count, 2)
        self.assertFalse(eva.llm.call_args.args[0]["thinking"])
        self.assertIn("friendly maid", eva.llm.call_args.args[2])
        self.assertFalse(eva.LOCK.locked())
        eva.remember.assert_not_called()

    def test_greeting_defers_while_recovering_or_busy(self):
        eva = Mock()
        eva.STATE = {"sync_status": "waiting for initial sync"}
        eva.LOCK = Lock()
        self.assertIsNone(generate_greeting(eva))
        eva.STATE["sync_status"] = "restored"
        with eva.LOCK:
            self.assertIsNone(generate_greeting(eva))
        eva.llm.assert_not_called()

    def test_greeting_failure_releases_lock(self):
        eva = Mock()
        eva.STATE = {"sync_status": "restored"}
        eva.LOCK = Lock()
        eva.settings.return_value = {}
        eva.rows.return_value = []
        eva.profile_context.return_value = ""
        eva.llm.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            generate_greeting(eva)
        self.assertFalse(eva.LOCK.locked())
        self.assertEqual(eva.STATE["activity"], "idle")

    def test_greeting_saved_only_after_successful_delivery(self):
        eva = Mock()
        eva.LOCK = Lock()
        eva.settings.return_value = {"embedding": "model"}
        owner = Mock()
        owner.send = AsyncMock()
        asyncio.run(send_startup_greeting(eva, owner, "主人，我醒来啦！"))
        owner.send.assert_awaited_once_with("主人，我醒来啦！")
        eva.remember.assert_called_once_with("assistant", "主人，我醒来啦！",
                                             {"embedding": ""}, topic="startup_greeting",
                                             source="discord:startup")
        eva.remember.reset_mock()
        owner.send.side_effect = RuntimeError("DM blocked")
        with self.assertRaises(RuntimeError):
            asyncio.run(send_startup_greeting(eva, owner, "another greeting"))
        eva.remember.assert_not_called()

    def test_long_reply(self):
        body = "你好😀" * 1000
        parts = split_reply(body)
        self.assertEqual("".join(parts), body)
        self.assertTrue(all(len(p.encode("utf-16-le")) // 2 <= 1900 for p in parts))


if __name__ == "__main__":
    unittest.main()
