import tempfile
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

    def test_private_identifier(self):
        with self.assertRaises(gemini.GeminiError):
            gemini.safe_question("email person@example.com")

if __name__=="__main__":
    unittest.main()
