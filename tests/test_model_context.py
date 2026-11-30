import unittest
from datetime import datetime, timezone, timedelta

from core.model_context import with_clock, refresh_request_clock
from skills import router


class ModelContextTests(unittest.TestCase):
    def test_clock_refresh_does_not_duplicate_header_or_change_original(self):
        zone = timezone(timedelta(hours=8))
        first = datetime(2025, 12, 31, 23, 59, tzinfo=zone)
        later = datetime(2026, 1, 1, 0, 1, tzinfo=zone)
        request = {"messages": [{"role":"system","content":with_clock("Task", first)},
                                {"role":"user","content":"question"}]}
        updated = refresh_request_clock(request, later)
        self.assertIn("2025-12-31", request["messages"][0]["content"])
        self.assertNotIn("2025-12-31", updated["messages"][0]["content"])
        self.assertIn("2026-01-01T00:01:00+08:00", updated["messages"][0]["content"])
        self.assertEqual(updated["messages"][0]["content"].count("Current local date and time:"), 1)
        self.assertTrue(updated["messages"][0]["content"].endswith("Task"))
        self.assertEqual(updated["messages"][1], request["messages"][1])

    def test_selector_and_answer_keep_clock_at_front(self):
        base = {"messages":[{"role":"system","content":with_clock("Character")},
                            {"role":"user","content":"hello"}]}
        decision = router.decision_request(base)
        answer = router.answer_request(base, [])
        for request in (decision, answer):
            system = request["messages"][0]["content"]
            self.assertTrue(system.startswith("[Runtime clock supplied by EVA]"))
            self.assertEqual(system.count("Current local date and time:"), 1)
        self.assertNotIn("Character", decision["messages"][0]["content"])
        self.assertIn("Character", answer["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
