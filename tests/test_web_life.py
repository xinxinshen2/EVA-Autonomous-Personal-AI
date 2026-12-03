import asyncio
import unittest
from unittest.mock import Mock, patch
from integrations.web_life import WebLife, WebChannel

class WebLifeTests(unittest.IsolatedAsyncioTestCase):
    async def test_foreground_chat_invalidates_autonomy(self):
        eva = Mock()
        eva.STATE = {}
        runtime = WebLife(eva)
        runtime.engine.ready = True
        old_epoch = runtime.engine.epoch
        self.assertTrue(await asyncio.to_thread(runtime.begin_chat))
        self.assertTrue(runtime.inbox.pending)
        self.assertFalse(runtime.engine.valid(old_epoch))
        self.assertFalse(await asyncio.to_thread(runtime.begin_chat))
        runtime.end_chat()
        await asyncio.sleep(0)
        self.assertFalse(runtime.inbox.pending)
        self.assertTrue(runtime.engine.ready)

    async def test_manual_wake_uses_shared_engine(self):
        eva = Mock()
        eva.STATE = {}
        eva.settings.return_value = {"life_engine":True}
        runtime = WebLife(eva)
        self.assertTrue(await asyncio.to_thread(runtime.wake,"explore"))
        self.assertEqual(runtime.engine.manual_action,"explore")
        self.assertFalse(await asyncio.to_thread(runtime.wake,"arbitrary"))

    async def test_only_operational_notices_written_by_channel(self):
        eva = Mock()
        eva.settings.return_value = {}
        channel = WebChannel(eva)
        await channel.send("normal reply")
        eva.remember.assert_not_called()
        await channel.send_notice("notice")
        eva.remember.assert_called_once()
        self.assertEqual(eva.remember.call_args.args[:2],("assistant","notice"))
