import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import eva, autonomous_memory as am
from core.interruptible_chat import Inbox
from core.life_engine import LifeEngine, context, parse_decision, save_discovery, record_message, prepare_decision, prepare_evaluation, prepare_gemini_analysis, prepare_gemini_followup, prepare_gemini_topic, parse_gemini_topic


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

    def test_owner_notes_have_independent_budget(self):
        now = time.time()
        with eva.db() as c:
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("profile_note", "Owner prefers quiet evenings", "", "test", now-100))
            for i in range(12):
                c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                          ("knowledge", "Local AI note "+str(i), "local AI", "gemini:conversation", now+i))
        _, _, data, _ = context(eva, self.worker.started)
        self.assertEqual(data["owner_memory"][0]["body"], "Owner prefers quiet evenings")
        self.assertEqual(len(data["learned_knowledge"]), am.KNOWLEDGE_RECENT)
        self.assertEqual(data["explored_topics"][0]["note_count"], 12)
        prompt = json.loads(prepare_decision(eva, self.worker.started, 0, "wake", "")["messages"][-1]["content"])
        self.assertIn("Owner prefers quiet evenings", json.dumps(prompt["owner_memory"]))

    def test_recall_prioritizes_owner_evidence_and_excludes_current_dialogue(self):
        with eva.db() as c:
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("user", "I prefer travel by train", "", "", time.time()-100))
            for i in range(10):
                c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                          ("assistant", "unrelated "+str(i), "", "", time.time()-50+i))
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("user", "train travel", "", "", time.time()))
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("knowledge", "train travel", "", "", time.time()))
        _, _, data, _ = context(eva, self.worker.started)
        self.assertTrue(any(x["text"] == "I prefer travel by train" for x in data["related_owner_memory"]))
        self.assertTrue(all(x["kind"] in ("user","profile_note") for x in data["related_owner_memory"]))
        self.assertFalse(any(x["text"] == "train travel" for x in data["related_owner_memory"]))

    def test_independent_exploration_has_no_private_owner_text(self):
        eva.remember("profile_note", "private owner preference", eva.settings() | {"embedding": ""})
        eva.remember("knowledge", "AI knowledge", eva.settings() | {"embedding": ""}, "local AI")
        am.record_attempt(eva, "local AI", "How does local inference work?")
        request = prepare_gemini_topic(eva)
        data = json.loads(request["messages"][-1]["content"])
        self.assertEqual(data["requested_public_theme"], "")
        self.assertEqual(data["recent_opening_attempts"][0]["topic"], "local AI")
        self.assertNotIn("private owner preference", request["messages"][-1]["content"])
        self.assertFalse(request.get("think", False))
        self.assertTrue(am.duplicate_question("How does local inference work!", am.exploration_history(eva)))
        self.assertFalse(am.duplicate_question("Why do octopuses change color?", am.exploration_history(eva)))
        self.assertIsNone(parse_gemini_topic({"topic":"AI","question":"The draft says to ask about AI."}))
        self.assertIsNotNone(parse_gemini_topic({"topic":"marine biology","question":"Why do octopuses change color?"}))

    async def test_duplicate_opening_is_reselected_before_external_call(self):
        am.record_attempt(eva, "local AI", "How does local inference work?")
        decision = parse_decision('{"action":"explore","delay_seconds":300}')
        cfg = {"api_key":"test", "max_turns":1}
        with patch.object(self.worker, "infer", new_callable=AsyncMock,
                    side_effect=['{"topic":"local AI","question":"How does local inference work?"}',
                                 '{"topic":"nature","question":"Why do octopuses change color?"}',
                                 {"content":"interesting", "thinking":"", "done_reason":"stop"},
                                 '{"next_question":"","knowledge":""}']), \
                patch("core.life_engine.gemini.ask", return_value={"text":"An answer"}) as ask:
            self.assertTrue(await self.worker.explore_gemini(0, decision, cfg))
        ask.assert_called_once()
        self.assertEqual(ask.call_args.args[2], "Why do octopuses change color?")
        self.assertEqual(am.exploration_history(eva)["recent_attempts"][0]["topic"], "nature")

    def test_startup_context_does_not_require_greeting(self):
        request = prepare_decision(eva, self.worker.started, 0, "startup", "")
        data = json.loads(request["messages"][-1]["content"])
        self.assertEqual(data["phase"], "startup")
        self.assertIn("not a user message", data["instruction"])
        self.assertIn("A greeting is optional", data["instruction"])
        self.assertIn("rest", data["allowed_actions"])

    async def test_startup_can_act_immediately_without_greeting(self):
        self.worker.start()
        decision = '{"action":"rest","delay_seconds":120,"hint":"quiet"}'
        with patch.object(self.worker, "infer", new_callable=AsyncMock, return_value=decision) as infer, \
                patch.object(self.worker, "execute", new_callable=AsyncMock, return_value=True) as execute, \
                patch.object(self.worker, "wait_until", new_callable=AsyncMock, return_value=False) as wait:
            await self.worker.session(0)
            self.assertEqual(infer.await_args.args[-2], "startup")
            self.assertEqual(execute.await_args.args[1]["action"], "rest")
            wait.assert_awaited_once_with(0, 120)
        self.channel.send.assert_not_awaited()
        self.assertFalse(self.worker.startup_pending)

    async def test_startup_chat_is_optional_model_action(self):
        self.worker.start()
        decision = '{"action":"chat","delay_seconds":120,"message":"hello"}'
        with patch.object(self.worker, "infer", new_callable=AsyncMock, return_value=decision), \
                patch.object(self.worker, "wait_until", new_callable=AsyncMock, return_value=False):
            await self.worker.session(0)
        self.channel.send.assert_awaited_once_with("hello")

    async def test_user_input_takes_priority_over_startup(self):
        self.worker.start()
        self.inbox.add(100, "new input")
        self.assertFalse(self.worker.startup_pending)
        self.assertFalse(self.worker.valid(0))

    async def test_manual_wake_interrupts_rest_and_acts_immediately(self):
        task = asyncio.create_task(self.worker.wait_until(0, 600))
        await asyncio.sleep(0)
        self.assertTrue(self.worker.wake_now())
        self.assertFalse(await asyncio.wait_for(task, 1))
        self.assertEqual(eva.STATE["life_next_wake"], 0)
        self.assertTrue(self.worker.wake_now())  # coalesce pending requests
        self.assertEqual(self.worker.epoch, 1)
        decision = '{"action":"rest","delay_seconds":120,"hint":"quiet"}'
        with patch.object(self.worker, "infer", new_callable=AsyncMock, return_value=decision) as infer, \
                patch.object(self.worker, "execute", new_callable=AsyncMock, return_value=True) as execute, \
                patch.object(self.worker, "wait_until", new_callable=AsyncMock, return_value=False) as wait:
            await self.worker.session(1)
            self.assertEqual(infer.await_args.args[-2], "manual_wake")
            self.assertEqual(execute.await_args.args[1]["action"], "rest")
            wait.assert_awaited_once_with(1, 120)
        self.channel.send.assert_not_awaited()
        self.assertFalse(self.worker.manual_wake_pending)
        self.assertEqual(eva.rows("SELECT id FROM memories"), [])

    def test_manual_wake_respects_disabled_engine_and_pending_chat(self):
        eva.save_settings(eva.settings() | {"life_engine": False})
        self.assertFalse(self.worker.wake_now())
        eva.save_settings(eva.settings() | {"life_engine": True})
        self.inbox.add(100, "message")
        self.assertFalse(self.worker.wake_now())
        self.assertFalse(self.worker.manual_wake_pending)

    def test_explore_cooldown_is_one_minute(self):
        with patch("core.life_engine.gemini.status", return_value={
            "mode": "gemini", "remaining_calls_today": None, "max_turns": 0
        }), patch("core.life_engine.time.time", return_value=10000):
            for elapsed, eligible in ((0, False), (59, False), (60, True), (61, True)):
                with self.subTest(elapsed=elapsed):
                    _, _, data, _ = context(eva, self.worker.started, 10000-elapsed)
                    self.assertEqual("explore" in data["allowed_actions"], eligible)

    def test_explicit_wake_replaces_pending_action_and_normal_input_clears_it(self):
        self.assertTrue(self.worker.wake_now("explore"))
        self.assertEqual(self.worker.manual_action, "explore")
        epoch = self.worker.epoch
        self.assertTrue(self.worker.wake_now("explore"))
        self.assertEqual(self.worker.epoch, epoch)
        self.assertTrue(self.worker.wake_now("chat"))
        self.assertGreater(self.worker.epoch, epoch)
        self.assertEqual(self.worker.manual_action, "chat")
        self.inbox.add(101, "new message")
        self.assertIsNone(self.worker.manual_action)
        self.assertFalse(self.worker.manual_wake_pending)

    def test_manual_action_schema_is_single_eligible_action(self):
        request = prepare_decision(eva, self.worker.started, 0, "manual_action", "", "rest")
        self.assertEqual(request["format"]["properties"]["action"]["enum"], ["rest"])
        data = json.loads(request["messages"][-1]["content"])
        self.assertEqual(data["owner_selected_action"], "rest")
        with patch("core.life_engine.gemini.status", return_value={"mode":"gemini","remaining_calls_today":None}):
            forced = prepare_decision(eva, self.worker.started, time.time(), "manual_action", "", "explore")
        self.assertEqual(forced["format"]["properties"]["action"]["enum"], ["explore"])

    async def test_manual_explore_bypasses_action_selection_and_cooldown(self):
        self.worker.last_explore_attempt = time.time()
        self.assertTrue(self.worker.wake_now("explore"))
        with patch("core.life_engine.gemini.status", return_value={
            "mode":"gemini","remaining_calls_today":None,"max_turns":0
        }), patch.object(self.worker, "infer", new_callable=AsyncMock) as infer, \
                patch.object(self.worker, "execute", new_callable=AsyncMock, return_value=True) as execute, \
                patch.object(self.worker, "wait_until", new_callable=AsyncMock, return_value=False) as wait:
            await self.worker.session(self.worker.epoch)
        infer.assert_not_awaited()
        self.assertEqual(execute.await_args.args[1]["action"], "explore")
        self.assertEqual(execute.await_args.args[2], "explore")
        wait.assert_awaited_once_with(self.worker.epoch, 60)
        self.assertIsNone(self.worker.manual_action)

    async def test_manual_explore_unavailable_never_substitutes_action(self):
        eva.save_settings(eva.settings() | {"life_exploration": False})
        self.assertTrue(self.worker.wake_now("explore"))
        with patch.object(self.worker, "infer", new_callable=AsyncMock) as infer, \
                patch.object(self.worker, "execute", new_callable=AsyncMock) as execute, \
                patch.object(self.worker, "wait_until", new_callable=AsyncMock, return_value=False):
            await self.worker.session(self.worker.epoch)
        infer.assert_not_awaited()
        execute.assert_not_awaited()

    async def test_explicit_explore_bypass_reaches_execution_and_preserves_quota(self):
        self.worker.last_explore_attempt = time.time()
        decision = parse_decision('{"action":"explore","delay_seconds":60}')
        with patch("core.life_engine.gemini.status", return_value={"mode":"gemini","remaining_calls_today":None}), \
                patch.object(self.worker, "explore", new_callable=AsyncMock, return_value=True) as explore:
            self.assertFalse(await self.worker.execute(0, decision))
            explore.assert_not_awaited()
            self.assertTrue(await self.worker.execute(0, decision, "explore"))
            explore.assert_awaited_once()
        with patch("core.life_engine.gemini.status", return_value={"mode":"gemini","remaining_calls_today":0}):
            self.assertFalse(await self.worker.execute(0, decision, "explore"))

    async def test_manual_weather_checks_configured_tool_even_during_cooldown(self):
        decision = parse_decision('{"action":"weather_check","delay_seconds":60}')
        with patch("core.life_engine.weather.available", return_value=True), \
                patch("core.life_engine.weather.due", return_value=False), \
                patch("core.life_engine.weather.check_default", return_value={"status":"ok"}) as check, \
                patch("core.life_engine.router.log_result"):
            self.assertFalse(await self.worker.execute(0, decision))
            self.assertTrue(await self.worker.execute(0, decision, "weather_check"))
            check.assert_called_once()
        with patch("core.life_engine.weather.available", return_value=False), \
                patch("core.life_engine.weather.due", return_value=False):
            self.assertFalse(await self.worker.execute(0, decision, "weather_check"))

    def test_manual_reflect_bypasses_time_only_with_new_evidence(self):
        stamp = time.time()
        with eva.db() as c:
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("reflection", "old reflection", "", "", stamp-10))
            c.execute("INSERT INTO memories(kind,body,topic,source,created) VALUES(?,?,?,?,?)",
                      ("knowledge", "new evidence", "", "", stamp-5))
        _, _, data, _ = context(eva, self.worker.started)
        self.assertNotIn("reflect", data["allowed_actions"])
        _, _, data, _ = context(eva, self.worker.started, 0, "reflect")
        self.assertIn("reflect", data["allowed_actions"])

    def test_manual_wake_context(self):
        request = prepare_decision(eva, self.worker.started, 0, "manual_wake", "")
        data = json.loads(request["messages"][-1]["content"])
        self.assertEqual(data["phase"], "manual_wake")
        self.assertIn("control event", data["instruction"])
        self.assertIn("Rest remains valid", data["instruction"])

    async def test_new_input_invalidates_timer(self):
        task = asyncio.create_task(self.worker.wait_until(0, 600))
        await asyncio.sleep(0)
        self.inbox.add(100, "new message")
        self.assertFalse(await asyncio.wait_for(task, 1))
        self.assertEqual(eva.STATE["life_next_wake"], 0)

    def test_decision_schema_matches_current_eligibility(self):
        with patch("core.life_engine.grass.due", return_value=False), \
                patch("core.life_engine.weather.due", return_value=False):
            request = prepare_decision(eva, self.worker.started, time.time(), "wake", "")
        data = json.loads(request["messages"][-1]["content"])
        allowed = request["format"]["properties"]["action"]["enum"]
        self.assertEqual(allowed, data["allowed_actions"])
        self.assertNotIn("grass_check", allowed)
        self.assertNotIn("weather_check", allowed)
        self.assertNotIn("explore", allowed)
        self.assertIn("rest", allowed)
        self.assertFalse(data["grass_tool"]["eligible_now"])
        self.assertEqual(data["grass_tool"]["cooldown_seconds"], 1800)
        self.assertIsNone(parse_decision('{"action":"grass_check","delay_seconds":120}', allowed))

    async def test_ineligible_action_retries_without_executing(self):
        request = {"format":{"properties":{"action":{"enum":["rest","chat"]}}},
                   "think":True,"options":{}}
        with patch("core.life_engine.generate", new_callable=AsyncMock,
                   side_effect=['{"action":"grass_check","delay_seconds":120}',
                                '{"action":"rest","delay_seconds":120}']) as generate:
            result = await self.worker.infer(0, lambda e: request)
        self.assertEqual(json.loads(result)["action"], "rest")
        self.assertEqual(generate.await_count, 2)
        self.assertFalse(generate.await_args.args[1]["think"])

    async def test_unavailable_action_rejected_before_execution(self):
        decision = parse_decision('{"action":"grass_check","delay_seconds":120}')
        with patch("core.life_engine.grass.due", return_value=False), \
                patch.object(self.worker, "check_grass", new_callable=AsyncMock) as check:
            self.assertFalse(await self.worker.execute(0, decision))
            check.assert_not_awaited()

    def test_evaluation_has_trusted_runtime_clock(self):
        request = prepare_evaluation(eva, "local AI", {"title": "Example 2026 paper"})
        system = request["messages"][0]["content"]
        self.assertIn("Current local date and time:", system)
        self.assertIn("Current calendar year:", system)
        self.assertIn("Evaluate this public source metadata", system)
        self.assertTrue(request["think"])

    def test_autonomous_decision_does_not_use_thinking(self):
        request = prepare_decision(eva, self.worker.started, 0, "startup", "")
        self.assertFalse(request.get("think", False))
        self.assertGreaterEqual(request["options"]["num_ctx"], 8192)
        self.assertEqual(request["options"]["num_predict"], 768)

    def test_gemini_quota_is_internal_and_only_controls_explore(self):
        for remaining, eligible in [(None, True), (3, True), (0, False)]:
            with self.subTest(remaining=remaining), patch("core.life_engine.gemini.status",
                    return_value={"mode":"gemini","daily_calls":0 if remaining is None else 30,
                                  "remaining_calls_today":remaining,"max_turns":0}):
                _, _, data, _ = context(eva, self.worker.started)
                self.assertEqual("explore" in data["allowed_actions"], eligible)
                self.assertEqual(data["knowledge_channel"], {"mode":"gemini" if eligible else "unavailable"})
                request = prepare_decision(eva, self.worker.started, 0, "startup", "")
                self.assertEqual("explore" in request["format"]["properties"]["action"]["enum"], eligible)
                prompt = request["messages"][-1]["content"]
                self.assertNotIn('"daily_calls"', prompt)
                self.assertNotIn('"remaining_calls_today"', prompt)
                self.assertNotIn('"max_turns"', prompt)


    def test_gemini_analysis_and_json_have_separate_thinking_settings(self):
        transcript = [{"role":"user","text":"What is light?"},{"role":"model","text":"Electromagnetic radiation."}]
        with patch.object(eva, "settings", return_value=eva.settings() | {"model":"qwen3.5:9b","thinking":False}):
            analysis = prepare_gemini_analysis(eva, transcript, {"sources":[]})
            decision = prepare_gemini_followup(eva, transcript, {"sources":[]},
                {"content":"","thinking":"Ask about photons; retain electromagnetic radiation.","done_reason":"length"})
        self.assertTrue(analysis["think"])
        self.assertIn("内部思考和最终分析都使用简洁中文", analysis["messages"][0]["content"])
        self.assertIn("knowledge 优先用简洁中文", decision["messages"][-1]["content"])
        self.assertNotIn("format", analysis)
        self.assertGreaterEqual(analysis["options"]["num_ctx"], 8192)
        self.assertEqual(analysis["options"]["num_predict"], 2048)
        self.assertFalse(decision["think"])
        self.assertEqual(decision["options"]["num_predict"], 1024)
        self.assertIn("Ask about photons", decision["messages"][-1]["content"])
        self.assertEqual(set(decision["format"]["required"]), {"next_question","knowledge"})

    async def test_gemini_token_limit_analysis_is_carried_to_decision(self):
        transcript = [{"role":"user","text":"What is light?"},{"role":"model","text":"Electromagnetic radiation."}]
        result = {"sources":[]}
        captured = {"content":"","thinking":"Ask how photons work; save the definition.","done_reason":"length"}
        with patch("core.life_engine.generate", new_callable=AsyncMock,
                   side_effect=[captured, '{"next_question":"How do photons work?","knowledge":"Light is electromagnetic radiation."}']) as generate:
            analysis = await self.worker.infer(0, prepare_gemini_analysis, transcript, result)
            raw = await self.worker.infer(0, prepare_gemini_followup, transcript, result, analysis)
        self.assertEqual(analysis, captured)
        self.assertEqual(generate.await_count, 2)
        self.assertTrue(generate.await_args_list[0].kwargs["capture_analysis"])
        self.assertIn("Ask how photons work", generate.await_args_list[1].args[1]["messages"][-1]["content"])
        self.assertFalse(generate.await_args_list[1].args[1].get("think", False))
        self.assertEqual(json.loads(raw)["next_question"], "How do photons work?")

    async def test_gemini_followup_missing_field_retries(self):
        transcript = [{"role":"user","text":"What is light?"},{"role":"model","text":"A form of electromagnetic radiation."}]
        result = {"sources":[]}
        with patch("core.life_engine.generate", new_callable=AsyncMock,
                   side_effect=['{"next_question":""}', '{"next_question":"","knowledge":"Light is electromagnetic radiation."}']) as generate:
            raw = await self.worker.infer(0, prepare_gemini_followup, transcript, result)
        self.assertEqual(generate.await_count, 2)
        self.assertEqual(json.loads(raw)["knowledge"], "Light is electromagnetic radiation.")
        self.assertFalse(generate.await_args.args[1].get("think", False))

    async def test_invalid_thinking_json_retries_once(self):
        with patch("core.life_engine.generate", new_callable=AsyncMock,
                   side_effect=["", '{"action":"rest","delay_seconds":120}']) as generate:
            result = await self.worker.infer(0, lambda e: {"format":"json","think":True,"options":{}})
            self.assertEqual(json.loads(result)["action"], "rest")
            self.assertEqual(generate.await_count, 2)
            self.assertFalse(generate.await_args.args[1]["think"])

    async def test_invalid_json_after_retry_is_rejected(self):
        with patch("core.life_engine.generate", new_callable=AsyncMock,
                   side_effect=["", "not JSON"]) as generate:
            result = await self.worker.infer(0, lambda e: {"format":"json","think":True,"options":{}})
            self.assertIsNone(result)
            self.assertEqual(generate.await_count, 2)

    async def test_cancellable_decision(self):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def fake_generate(*args):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch("core.life_engine.generate", side_effect=fake_generate):
            task = asyncio.create_task(self.worker.infer(0, lambda e: {"test": True}))
            await asyncio.wait_for(entered.wait(), 1)
            self.inbox.add(100, "interrupt")
            self.assertIsNone(await asyncio.wait_for(task, 1))
            self.assertTrue(cancelled.is_set())
            self.assertFalse(eva.LOCK.locked())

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
