import re
from pathlib import Path
import unittest


class WebPresenceTests(unittest.TestCase):
    def test_presence_orb_without_portrait(self):
        page = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="orb"', page)
        self.assertIn('$("orb").classList.toggle("busy"', page)
        self.assertNotIn('id="portrait"', page)
        self.assertNotIn('/api/character/avatar', page)
        self.assertNotIn('avatarSignature', page)
        self.assertIn('id="characterImport"', page)
        self.assertIn('name="identity"', page)
