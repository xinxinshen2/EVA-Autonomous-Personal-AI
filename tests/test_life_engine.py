import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import eva
from interruptible_chat import Inbox
from life_engine import LifeEngine, context, parse_decision, save_discovery, record_message


class LifeEngineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = patch.object(eva, "DATA", Path(self.tmp.name))
        self.pem = patch.object(eva, "LOCAL_PEM", Path(self.tmp.name) / "missing.pem")
        self.state = patch.dict(eva.STATE, {"sync_status": "not synced", "activity": "idle",
                                           "life_next_wake": 0, "life_last_explore": 0})
        self.data.start()
        self.pem.start()
        self.state.start()
        self.inbox = Inbox()
        self.channel = AsyncMock()
        self.worker = LifeEngine(eva, self.inbox, self.channel, asyncio.Lock())
        self.inbox.on_input = self.worker.on_input
        self.worker.after_reply()

    def tearDown(self):
        self.state.stop()
        self.pem.stop()
        self.data.stop()
        self.tmp.cleanup()

    def test_decision_bounds(self):
        self.assertEqual(parse_decision('{"action":"rest","delay_seconds":600}')["delay_seconds"], 600)
        for raw in ('{"action":"shell","delay_seconds":5}',
                    '{"action":"rest","delay_seconds":0}',
                    '{"action":"rest","delay_seconds":86401}',
                    '{"action":"rest","delay_seconds":NaN}',
                    '{"action":"rest","delay_seconds":true}',
                    '{"action":"chat","delay_seconds":5,"message":17}'):
            self.assertIsNone(parse_decision(raw))

    def test_idle_context_and_unanswered_guard(self):
        with eva.db() as c:
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("user", "hello", "", "", time.time()-1800))
        _, _, data, _ = context(eva, self.worker.started)
        self.assertGreaterEqual(data["seconds_since_user_message"], 1800)
        self.assertIn("explore", data["allowed_actions"])
        record_message(eva, "first")
        record_message(eva, "second")
        _, _, data, _ = context(eva, self.worker.started)
        self.assertEqual(data["unanswered_proactive_messages"], 2)
        self.assertNotIn("chat", data["allowed_actions"])
        self.assertNotIn("share", data["allowed_actions"])
        self.assertIn("explore", data["allowed_actions"])

    def test_permission_and_cooldowns(self):
        eva.save_settings(eva.settings() | {"life_exploration": False,
                                           "autonomous_followup": False,
                                           "life_reflection": False})
        _, _, data, _ = context(eva, self.worker.started)
        self.assertEqual(data["allowed_actions"], ["rest"])
        eva.save_settings(eva.settings() | {"life_exploration": True})
        _, _, data, _ = context(eva, self.worker.started, time.time())
        self.assertNotIn("explore", data["allowed_actions"])

    async def test_new_input_invalidates_timer(self):
        task = asyncio.create_task(self.worker.wait_until(0, 600))
        await asyncio.sleep(0)
        self.inbox.add(100, "new message")
        self.assertFalse(await asyncio.wait_for(task, 1))
        self.assertEqual(eva.STATE["life_next_wake"], 0)

    async def test_cancellable_decision(self):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def fake_generate(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch("life_engine.generate", side_effect=fake_generate):
            task = asyncio.create_task(self.worker.infer(0, lambda e: {"test": True}))
            await asyncio.wait_for(entered.wait(), 1)
            self.inbox.add(100, "interrupt")
            self.assertIsNone(await asyncio.wait_for(task, 1))
            self.assertTrue(cancelled.is_set())
            self.assertFalse(eva.LOCK.locked())

    async def test_grass_offline_alert_only_on_known_zero(self):
        import grass
        from skills.grass import grass as impl
        zero = {"status":"partial","success":True,"visible_networks":1,
                "unknown":0,"connected":0,"points":{}}
        online = {**zero,"connected":1}
        unknown = {**zero,"unknown":1}
        with patch.object(impl,"DATA",Path(self.tmp.name)), \
                patch.object(impl,"CACHE",Path(self.tmp.name)/"grass.json"), \
                patch.object(impl,"NOTICE",Path(self.tmp.name)/"login_notice"), \
                patch.object(impl,"OFFLINE_NOTICE",Path(self.tmp.name)/"offline_notice"), \
                patch.object(grass,"available",return_value=True):
            self.assertFalse(grass.needs_offline_notice(unknown))
            self.assertFalse(grass.needs_offline_notice({"status":"dashboard_unrecognized"}))
            self.assertFalse(grass.needs_offline_notice(online))
            impl.save_local(zero)
            self.assertTrue(await self.worker.notify_grass_offline(0,zero))
            self.assertFalse(await self.worker.notify_grass_offline(0,zero))
            self.channel.send.assert_awaited_once()
            impl.save_local(unknown)
            self.assertFalse(grass.needs_offline_notice(zero))
            impl.save_local(online)
            self.assertTrue(grass.needs_offline_notice(zero))
            impl.save_local(zero)
            self.assertTrue(await self.worker.notify_grass_offline(0,zero))
            self.assertEqual(self.channel.send.await_count,2)

    async def test_discovery_saved_and_shared_only_once(self):
        d = {"id":"hn:123", "title":"A public topic", "summary":"Public metadata",
             "url":"https://news.ycombinator.com/item?id=123"}
        self.assertTrue(save_discovery(eva, "local AI", d, '{"score":95,"message":"Interesting"}'))
        self.assertFalse(save_discovery(eva, "local AI", d, '{"score":95,"message":"Interesting"}'))
        self.assertEqual(len(eva.rows("SELECT id FROM memories WHERE kind='knowledge'")), 1)
        self.assertEqual(len(eva.rows("SELECT id FROM memories WHERE kind='assistant'")), 0)
        decision = parse_decision(json.dumps({"action":"share","delay_seconds":60,
                                             "message":"Interesting public source.", "discovery_id":"hn:123"}))
        self.assertTrue(await self.worker.execute(0, decision))
        self.channel.send.assert_awaited_once_with("Interesting public source.\nSource: "+d["url"])
        self.assertFalse(await self.worker.execute(0, decision))
        self.assertEqual(len(eva.rows("SELECT id FROM memories WHERE topic='autonomous_discovery'")), 1)


if __name__ == "__main__":
    unittest.main()
