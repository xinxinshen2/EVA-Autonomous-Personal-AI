import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from integrations.discord_bridge import load_config, allowed, split_reply, handle_control_message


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

    def test_wake_commands_are_consumed_not_added_to_chat(self):
        life = Mock()
        self.assertFalse(handle_control_message("please !wake", life))
        self.assertTrue(handle_control_message("!wake now", life))
        self.assertTrue(handle_control_message("!wake explore extra", life))
        life.wake_now.assert_not_called()
        self.assertTrue(handle_control_message(" !wake ", life))
        life.wake_now.assert_called_once_with()
        self.assertTrue(handle_control_message("!wake", None))

    def test_wake_action_aliases(self):
        for command, action in (("!wake explore", "explore"), ("!wake CHAT", "chat"),
                                ("!wake rest", "rest"), ("!wake reflect", "reflect"),
                                ("!wake share", "share"), ("!wake grass", "grass_check"),
                                ("!wake grass_check", "grass_check"), ("!wake weather", "weather_check"),
                                ("!wake weather_check", "weather_check")):
            with self.subTest(command=command):
                life = Mock()
                self.assertTrue(handle_control_message(command, life))
                life.wake_now.assert_called_once_with(action)

    def test_long_reply(self):
        body = "你好😀" * 1000
        parts = split_reply(body)
        self.assertEqual("".join(parts), body)
        self.assertTrue(all(len(p.encode("utf-16-le")) // 2 <= 1900 for p in parts))


if __name__ == "__main__":
    unittest.main()
