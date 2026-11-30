import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from core.console_log import ThinkingLog, log, log_generation_end


class ConsoleLogTests(unittest.TestCase):
    def test_thinking_is_separate_from_answer_and_flushes_tail(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with ThinkingLog(True, "life") as thinking:
                thinking.feed({"thinking": "First thought\n"})
                thinking.feed({"content": "not thinking"})
                thinking.feed({"thinking": "Second thought"})
        self.assertIn("[THINKING] life: First thought", out.getvalue())
        self.assertIn("[THINKING] life: Second thought", out.getvalue())
        self.assertNotIn("not thinking", out.getvalue())

    def test_disabled_and_no_thinking(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with ThinkingLog(False) as thinking:
                thinking.feed({"thinking": "hidden"})
            with ThinkingLog(True) as thinking:
                thinking.feed({"content": "answer"})
        self.assertNotIn("hidden", out.getvalue())
        self.assertIn("no thinking text returned by model", out.getvalue())

    def test_color_reset_and_control_sanitization(self):
        out = io.StringIO()
        with redirect_stdout(out), patch("core.console_log.supports_color", return_value=True):
            log("THINKING", "text\x1b[2J")
        self.assertEqual(out.getvalue(), "\x1b[38;2;240;210;255m[THINKING] text[2J\x1b[0m\n")

    def test_generation_metadata_and_retry_color(self):
        out = io.StringIO()
        with redirect_stdout(out), patch("core.console_log.supports_color", return_value=True):
            log_generation_end({"done_reason":"length","eval_count":2048}, {"options":{"num_predict":2048}}, "evaluation")
            log("RETRY", "recover")
            log("ERROR", "failed")
        self.assertIn("done_reason=length; generated_tokens=2048; num_predict=2048", out.getvalue())
        self.assertIn("\x1b[38;2;255;181;85m[RETRY]", out.getvalue())
        self.assertIn("\x1b[91m[ERROR]", out.getvalue())

    def test_missing_completion_metadata_not_invented(self):
        out = io.StringIO()
        with redirect_stdout(out):
            log_generation_end({}, {}, "chat")
        self.assertIn("done_reason=unknown; generated_tokens=unknown; num_predict=unknown", out.getvalue())

    def test_cancellation_flushes_partial_thought(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaises(RuntimeError):
                with ThinkingLog(True, "life") as thinking:
                    thinking.feed({"thinking": "partial"})
                    raise RuntimeError("stop")
        self.assertIn("[THINKING] life: partial", out.getvalue())
        self.assertIn("interrupted (RuntimeError)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
