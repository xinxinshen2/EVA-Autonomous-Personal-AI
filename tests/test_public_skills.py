import unittest
import json
from skills import router
from skills.optional import GRASS_INSTALLED

class PublicSkillsTests(unittest.TestCase):
    def test_weather_available_without_private_skills(self):
        self.assertEqual(router.parse_decision(json.dumps({"action":"weather","city":"Klang, MY","days":3})), [("weather",{"city":"Klang, MY","days":3})])

    @unittest.skipIf(GRASS_INSTALLED, "Personal skill installed")
    def test_missing_grass_is_not_selectable(self):
        from core import eva, life_engine, interruptible_chat
        self.assertNotIn("grass", router.SKILLS)
        self.assertNotIn("grass", router.DECISION_SCHEMA["properties"]["action"]["enum"])
        self.assertIsNone(router.parse_decision('{"action":"grass","city":"","days":3}'))
        self.assertEqual(router._execute(("grass", {})), {"status":"not_installed"})
        self.assertFalse(life_engine.grass.available())
        self.assertFalse(interruptible_chat.grass.due())
