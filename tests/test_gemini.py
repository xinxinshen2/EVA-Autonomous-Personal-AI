import tempfile
import itertools
import json
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from skills.gemini import gemini

class GeminiTests(unittest.TestCase):
    def test_absent_and_invalid_config(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini,"CONFIG",Path(tmp)/"gemini.json"):
            self.assertEqual(gemini.status(tmp)["mode"],"legacy")
            gemini.CONFIG.write_text("{invalid")
            self.assertEqual(gemini.status(tmp)["mode"],"invalid")

    def test_daily_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(gemini.reserve_call(tmp,1))
            self.assertFalse(gemini.reserve_call(tmp,1))
            self.assertEqual(gemini.remaining(tmp,1),0)

    def test_unlimited_daily_limit_still_tracks_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            for _ in range(35):
                self.assertTrue(gemini.reserve_call(tmp, 0))
            self.assertIsNone(gemini.remaining(tmp, 0))
            self.assertEqual(gemini.remaining(tmp, 40), 5)
            self.assertFalse(gemini.reserve_call(tmp, 30))

    def test_configurable_limits_and_legacy_defaults(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini, "CONFIG", Path(tmp)/"gemini.json"):
            config = {"api_key":"AQ.test_key"}
            gemini.CONFIG.write_text(json.dumps(config))
            self.assertEqual(gemini.config()["daily_calls"], 0)
            self.assertEqual(gemini.config()["max_turns"], 0)
            config.update(daily_calls=0, max_turns=0)
            gemini.CONFIG.write_text(json.dumps(config))
            self.assertIsNone(gemini.status(tmp)["remaining_calls_today"])
            self.assertEqual(gemini.config()["max_turns"], 0)
            config.update(daily_calls=500, max_turns=12)
            gemini.CONFIG.write_text(json.dumps(config))
            self.assertEqual(gemini.config()["daily_calls"], 500)
            self.assertEqual(gemini.config()["max_turns"], 12)
            config["max_turns"] = -1
            gemini.CONFIG.write_text(json.dumps(config))
            with self.assertRaises(gemini.GeminiError):
                gemini.config()

    def test_turn_limits(self):
        self.assertEqual(list(gemini.turns(3)), [0, 1, 2])
        self.assertEqual(list(itertools.islice(gemini.turns(0), 10)), list(range(10)))

    def test_prompt_limit(self):
        with patch("builtins.input", side_effect=["-1", "oops", "0"]):
            self.assertEqual(gemini.prompt_limit("Limit", 30), 0)
        with patch("builtins.input", return_value=""):
            self.assertEqual(gemini.prompt_limit("Limit", 3), 3)

    def test_request(self):
        cfg={"model":"gemini-3.8-flash","backend":"cloud","project_id":"","api_key":"fake_key","daily_calls":1,"google_search":True}
        response=Mock(status_code=200)
        response.json.return_value={"candidates":[{"content":{"parts":[{"text":"answer"}]}}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini.httpx,"post",return_value=response) as post:
            self.assertEqual(gemini.ask(cfg,tmp,"How does light work?")["text"],"answer")
            self.assertEqual(post.call_args.kwargs["headers"],{"x-goog-api-key":"fake_key"})
            self.assertEqual(post.call_args.kwargs["json"]["tools"],[{"googleSearch":{}}])
            self.assertNotIn("fake_key",post.call_args.args[0])
            with self.assertRaises(gemini.GeminiError):
                gemini.ask(cfg,tmp,"More?")
            self.assertEqual(post.call_count,1)

    def test_grounded_opening_uses_one_call_and_preserves_complete_reply(self):
        cfg={"model":"gemini-3.8-flash","backend":"cloud","project_id":"","api_key":"fake_key",
             "daily_calls":2,"google_search":True}
        answer="Complete paragraph. " * 180 + "FINAL SENTENCE."
        second=Mock(status_code=200)
        second.json.return_value={"candidates":[{"content":{"parts":[{"text":answer}]},
            "finishReason":"STOP","groundingMetadata":{"webSearchQueries":["example research"],
            "groundingChunks":[{"web":{"title":"Research","uri":"https://example.com/research"}}]}}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini.httpx,"post",return_value=second) as post:
            result=gemini.ask(cfg,tmp,"What is new in research?",require_search=True)
            self.assertEqual(post.call_count,1)
            self.assertEqual(gemini.remaining(tmp,2),1)
            self.assertTrue(result["grounded"])
            self.assertEqual(result["text"],answer)
            self.assertEqual(result["finish_reason"],"STOP")
            self.assertEqual(result["search_queries"],["example research"])
            self.assertIn("FINAL SENTENCE.",gemini.followup_prompt([{"role":"model","text":answer}],result))
            self.assertEqual(post.call_args.kwargs["json"]["generationConfig"]["maxOutputTokens"],3072)

    def test_ungrounded_answer_does_not_retry(self):
        cfg={"model":"gemini-3.8-flash","backend":"cloud","project_id":"","api_key":"fake_key",
             "daily_calls":1,"google_search":True}
        response=Mock(status_code=200)
        response.json.return_value={"candidates":[{"content":{"parts":[{"text":"No grounding"}]},"finishReason":"MAX_TOKENS"}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini.httpx,"post",return_value=response) as post:
            result=gemini.ask(cfg,tmp,"Tell me about research.",require_search=True)
            self.assertEqual(post.call_count,1)
            self.assertFalse(result["grounded"])
            self.assertEqual(result["finish_reason"],"MAX_TOKENS")
            self.assertIn("无需索要来源",gemini.followup_prompt([],result))
            self.assertIn("without a bibliography",post.call_args.kwargs["json"]["systemInstruction"]["parts"][0]["text"])

    def test_search_disabled_does_not_retry_or_add_tools(self):
        cfg={"model":"gemini-3.8-flash","backend":"cloud","project_id":"","api_key":"fake_key",
             "daily_calls":0,"google_search":False}
        response=Mock(status_code=200)
        response.json.return_value={"candidates":[{"content":{"parts":[{"text":"Answer"}]}}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(gemini.httpx,"post",return_value=response) as post:
            self.assertFalse(gemini.ask(cfg,tmp,"Tell me more.",require_search=True)["grounded"])
            self.assertEqual(post.call_count,1)
            self.assertNotIn("tools",post.call_args.kwargs["json"])

    def test_followup_requires_both_string_fields(self):
        self.assertIsNone(gemini.parse_followup({"next_question":""}))
        self.assertIsNone(gemini.parse_followup({"next_question":False,"knowledge":""}))
        self.assertEqual(gemini.parse_followup({"next_question":" ","knowledge":" note "}),
                         {"next_question":"","knowledge":"note"})
        self.assertEqual(set(gemini.followup_schema()["required"]), {"next_question","knowledge"})

    def test_memory_log_is_based_on_save_result(self):
        eva = Mock()
        eva.settings.return_value = {}
        eva.remember.return_value = 42
        with patch.object(gemini,"log") as log:
            self.assertTrue(gemini.save_note(eva,"topic","useful note",{"sources":[{"title":"Reference","url":"https://example.org/source"}]}))
            self.assertNotIn("https://example.org/source",eva.remember.call_args.args[1])
            self.assertIn("useful note",eva.remember.call_args.args[1])
            self.assertIn("id=42", log.call_args.args[1])
            self.assertFalse(gemini.save_note(eva,"topic","",{}))
            self.assertIn("nothing saved", log.call_args.args[1])
            eva.remember.assert_called_once()
            eva.remember.return_value = None
            self.assertFalse(gemini.save_note(eva,"topic","another note",{}))
            self.assertIn("not saved", log.call_args.args[1])

    def test_console_credential_redaction(self):
        key = "AQ.abcdefghijklmnop"
        self.assertNotIn(key, gemini.console_text("response: "+key))
        self.assertNotIn("customSecret", gemini.console_text("customSecret", "customSecret"))
        with self.assertRaises(gemini.GeminiError):
            gemini.safe_question(key)

    def test_external_recipient_validation(self):
        self.assertIsNone(gemini.parse_opening({"question":"主人，您让我去探索新资讯。"}))
        self.assertIsNone(gemini.parse_opening({"question":"Master, what would you like?"}))
        self.assertEqual(gemini.parse_opening({"question":"Gemini，你对本地 AI 有什么看法？"}),
                         "Gemini，你对本地 AI 有什么看法？")
        self.assertIsNone(gemini.parse_followup({"next_question":"主人，您喜欢吗？","knowledge":"note"}))

    def test_private_identifier(self):
        with self.assertRaises(gemini.GeminiError):
            gemini.safe_question("email person@example.com")

if __name__=="__main__":
    unittest.main()
