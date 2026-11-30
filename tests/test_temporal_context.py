import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core import eva


class TemporalContextTests(unittest.TestCase):
    def test_elapsed_times_and_clock_mismatch(self):
        now = 1796027820
        self.assertEqual(eva.elapsed_seconds(now - 120, now), 120)
        self.assertIn("2m 0s ago (120s)", eva.temporal_label(now - 120, now))
        self.assertIn("10h 0m ago (36000s)", eva.temporal_label(now - 36000, now))
        self.assertEqual(eva.temporal_label(None, now), "unknown")
        self.assertIn("clock mismatch", eva.temporal_label(now + 60, now))

    def test_message_metadata_is_bound_to_correct_role_and_body(self):
        now = 1796027820
        history = [
            {"kind":"user","body":"Earlier question","created":now-120},
            {"kind":"assistant","body":"Earlier answer","created":now-110},
        ]
        messages = eva.dialogue_messages(history, now=now)
        self.assertEqual([m["role"] for m in messages], ["user","assistant"])
        self.assertIn("2m 0s ago (120s)", messages[0]["content"])
        self.assertTrue(messages[0]["content"].endswith("Earlier question"))
        self.assertIn("1m 50s ago (110s)", messages[1]["content"])
        self.assertTrue(messages[1]["content"].endswith("Earlier answer"))
        self.assertEqual(history[0]["body"], "Earlier question")

    def test_clock_and_event_time_are_distinct(self):
        now = datetime.fromtimestamp(1796027820).astimezone()
        system = eva.conversation_system({"identity":"Character EVA"}, now=now)
        self.assertIn(now.isoformat(timespec="seconds"), system)
        self.assertIn("A message timestamp is NOT the time of the event", system)
        self.assertIn("Character EVA", system)

    def test_recall_includes_original_times_and_excludes_current_message(self):
        now = 1796027820
        settings = {"embedding":"test","private_sync":False}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(eva,"DATA",Path(directory)), \
                patch.object(eva,"embed",return_value=None):
            with eva.db() as db:
                db.execute("INSERT INTO memories(id,kind,body,created) VALUES(?,?,?,?)",
                           (1,"user","tea earlier",now-120))
                db.execute("INSERT INTO memories(id,kind,body,created) VALUES(?,?,?,?)",
                           (2,"user","tea current question",now))
                db.execute("INSERT INTO memories(id,kind,body,created) VALUES(?,?,?,?)",
                           (3,"profile_note","tea preference",now-3600))
            recalled = eva.retrieve("tea",settings,exclude_ids=[2],now=now)
            self.assertIn("message sent",recalled)
            self.assertIn("2m 0s ago (120s)",recalled)
            self.assertIn("memory recorded",recalled)
            self.assertIn("tea earlier",recalled)
            self.assertNotIn("tea current question",recalled)


if __name__ == "__main__":
    unittest.main()
