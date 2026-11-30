import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import eva, task_memory as tm
from core.interruptible_chat import Inbox
from core.life_engine import LifeEngine, parse_decision
import asyncio


class TaskMemoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.data=patch.object(eva,"DATA",Path(self.tmp.name))
        self.pem=patch.object(eva,"LOCAL_PEM",Path(self.tmp.name)/"missing.pem")
        self.state=patch.dict(eva.STATE,{"sync_status":"not synced","activity":"idle"})
        self.data.start()
        self.pem.start()
        self.state.start()
        self.inbox=Inbox()
        self.channel=AsyncMock()
        self.worker=LifeEngine(eva,self.inbox,self.channel,asyncio.Lock())
        self.worker.after_reply()

    def tearDown(self):
        self.state.stop()
        self.pem.stop()
        self.data.stop()
        self.tmp.cleanup()

    def add(self):
        ident=eva.remember("user","去查《大奉打更人》男主的名字",eva.settings()|{"embedding":""})
        self.assertTrue(tm.apply_scan(eva,json.dumps({"operation":"add","question":"《大奉打更人》的男主角叫什么？","cancel_id":0}),0,ident))
        return tm.next_task(eva)

    def grounded(self):
        return {"text":"男主角是许七安。","grounded":True,"finish_reason":"STOP","sources":[{"title":"作品介绍","url":"https://example.org/novel"}]}

    def test_task_uses_new_owner_message_and_retains_cursor(self):
        task=self.add()
        self.assertEqual(tm.read(eva)["cursor"],task["id"])
        self.assertFalse(tm.scan_input(eva)[2])
        self.assertFalse(tm.apply_scan(eva,'{"operation":"add","question":"Repeated?","cancel_id":0}',0,task["id"]))
        self.assertEqual(len(tm.read(eva)["tasks"]),1)

    async def test_task_overrides_independent_topic_and_delivers(self):
        task=self.add()
        decision=parse_decision('{"action":"explore","delay_seconds":60}')
        result=self.grounded()
        cfg={"api_key":"test","google_search":True,"max_turns":1}
        with patch("core.life_engine.gemini.config",return_value=cfg), \
                patch("core.life_engine.gemini.ask",return_value=result) as ask, \
                patch.object(self.worker,"infer",new_callable=AsyncMock,return_value='{"answered":true,"answer":"许七安"}') as infer, \
                patch.object(self.worker,"explore_gemini",new_callable=AsyncMock) as free:
            self.assertTrue(await self.worker.explore(0,decision,manual=True))
        ask.assert_called_once()
        self.assertEqual(ask.call_args.args[2],task["question"])
        self.assertEqual(ask.call_args.args[3],())
        self.assertTrue(ask.call_args.kwargs["require_search"])
        free.assert_not_awaited()
        self.assertIs(infer.await_args.args[1],tm.prepare_result)
        self.assertIn("许七安",self.channel.send.await_args.args[0])
        self.assertNotIn("https://example.org/novel",self.channel.send.await_args.args[0])
        self.assertFalse(tm.pending(eva))
        self.assertEqual(len(eva.rows("SELECT id FROM memories WHERE source=?",("owner_task:result:"+str(task["id"]),))),1)

    async def test_answer_without_grounding_completes(self):
        task=self.add()
        result=self.grounded()|{"grounded":False,"sources":[]}
        with patch("core.life_engine.gemini.ask",return_value=result), \
                patch.object(self.worker,"infer",new_callable=AsyncMock,return_value='{"answered":true,"answer":"许七安"}'):
            self.assertTrue(await self.worker.research_task(0,task,{"google_search":False}))
        self.channel.send.assert_awaited_once()
        self.assertIn("许七安",self.channel.send.await_args.args[0])
        self.assertFalse(tm.pending(eva))

    def test_incomplete_or_irrelevant_answer_does_not_complete(self):
        raw='{"answered":true,"answer":"许七安"}'
        self.assertIsNone(tm.result_report(raw,self.grounded()|{"finish_reason":"MAX_TOKENS"}))
        self.assertIsNone(tm.result_report(raw,self.grounded()|{"text":""}))
        self.assertIsNone(tm.result_report('{"answered":false,"answer":""}',self.grounded()))

    async def test_ready_result_survives_failed_delivery(self):
        task=self.add()
        self.assertTrue(tm.update(eva,task["id"],status="ready",report="真实查询结果"))
        self.channel.send.side_effect=RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            await self.worker.deliver_task_result(0,tm.next_task(eva))
        self.assertEqual(tm.next_task(eva)["status"],"ready")
        self.channel.send.side_effect=None
        self.assertTrue(await self.worker.deliver_task_result(0,tm.next_task(eva)))
        self.assertFalse(tm.pending(eva))

    def test_explicit_cancel_and_retry_limit(self):
        task=self.add()
        for i in range(tm.MAX_ATTEMPTS):
            tm.failure(eva,tm.next_task(eva,True))
        self.assertIsNone(tm.next_task(eva))
        self.assertEqual(tm.next_task(eva,True)["status"],"failed")
        ident=eva.remember("user","取消之前的任务",eva.settings()|{"embedding":""})
        self.assertTrue(tm.apply_scan(eva,'{"operation":"cancel","question":"","cancel_id":0}',task["id"],ident))
        self.assertFalse(tm.pending(eva))

    async def test_pending_task_caps_sleep_and_has_priority_on_wake(self):
        self.add()
        self.worker.start()
        with patch("core.life_engine.gemini.status",return_value={"mode":"gemini","remaining_calls_today":None}), \
                patch.object(self.worker,"infer",new_callable=AsyncMock) as infer, \
                patch.object(self.worker,"execute",new_callable=AsyncMock,return_value=True) as execute, \
                patch.object(self.worker,"wait_until",new_callable=AsyncMock,return_value=False) as wait:
            await self.worker.session(0)
        infer.assert_not_awaited()
        self.assertEqual(execute.await_args.args[1]["action"],"explore")
        wait.assert_awaited_once_with(0,60)

if __name__=="__main__":
    unittest.main()
