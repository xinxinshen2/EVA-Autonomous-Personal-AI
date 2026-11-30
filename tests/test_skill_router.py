import json
import unittest
from unittest.mock import patch
from skills import router


def request(message="Can I go outside without an umbrella?", history=()):
    return {"messages":[{"role":"system","content":"Character EVA. Actual clock."},
                        *history,
                        {"role":"user","content":message}],
            "stream":True,"options":{"num_ctx":4096,"temperature":0.4},"think":True}


def decision(action,city="",days=3):
    return json.dumps({"action":action,"city":city,"days":days},ensure_ascii=False)


class SkillRouterTests(unittest.TestCase):
    def test_exact_commands(self):
        self.assertEqual(router.parse_call("skill:grass"),("grass",{}))
        self.assertEqual(router.parse_call('skill:weather {"city":"Tokyo, JP","days":7}'),
                         ("weather",{"city":"Tokyo, JP","days":7}))
        self.assertIsNone(router.parse_call("skill:grass\nextra"))
        self.assertIsNone(router.parse_call("skill:shell"))

    def test_structured_selection_validation(self):
        self.assertEqual(router.parse_decision(decision("reply")),[])
        self.assertEqual(router.parse_decision(decision("grass")),[("grass",{})])
        self.assertEqual(router.parse_decision(decision("weather","Klang, MY",7)),
                         [("weather",{"city":"Klang, MY","days":7})])
        self.assertEqual(router.parse_decision(decision("both")),
                         [("grass",{}),("weather",{"days":3})])
        for value in ("I am checking...", "skill:grass", "[]", "{}",
                      decision("shell"), decision("grass","Klang"),
                      decision("weather","https://example.com"),
                      decision("weather","Klang",True),decision("weather","Klang",8),
                      '{"action":"reply","city":"","days":3,"command":"shell"}'):
            self.assertIsNone(router.parse_decision(value),value)

    def test_selection_is_separate_from_character_and_uses_recent_context(self):
        original=request("巴生呢",[
            {"role":"user","content":"明天天气怎样"},
            {"role":"assistant","content":"你想查询哪个城市？"}])
        turn=router.Turn(original)
        self.assertEqual(turn.request["format"],router.DECISION_SCHEMA)
        self.assertTrue(turn.request["think"])
        self.assertEqual(turn.request["options"]["num_predict"],1536)
        self.assertEqual(turn.request["options"]["temperature"],0)
        self.assertNotIn("Character EVA",turn.request["messages"][0]["content"])
        payload=json.loads(turn.request["messages"][1]["content"])
        self.assertEqual(payload["latest_user"],"巴生呢")
        self.assertEqual(payload["recent_dialogue"][0]["text"],"明天天气怎样")
        self.assertTrue(turn.select(decision("weather","Klang, MY")))
        self.assertEqual(turn.calls,[("weather",{"city":"Klang, MY","days":3})])
        self.assertEqual(original["messages"][0]["content"],"Character EVA. Actual clock.")

    def test_normal_reply_no_execution(self):
        turn=router.Turn(request("你好"))
        with patch.object(router,"execute") as execute:
            self.assertTrue(turn.select(decision("reply")))
            self.assertFalse(turn.calls)
            answer=turn.prepare_answer()
            self.assertNotIn("format",answer)
            self.assertIn("Character EVA",answer["messages"][0]["content"])
            self.assertIn("empty means no calls",answer["messages"][0]["content"])
            self.assertEqual(turn.finish("你好主人！"),"你好主人！")
            execute.assert_not_called()

    def test_weather_actual_result_passed_to_answer(self):
        turn=router.Turn(request())
        self.assertTrue(turn.select(decision("weather","",1)))
        data={"status":"ok","current":{"temperature_c":30},"forecast":[{"rain_probability_pct":80}]}
        with patch.object(router.weather,"get_weather",return_value=data) as f:
            for call in turn.calls:
                turn.add(call,router.execute(call))
            f.assert_called_once_with(None,1)
        answer=turn.prepare_answer()
        self.assertNotIn("format",answer)
        self.assertIn('"rain_probability_pct":80',answer["messages"][0]["content"])
        self.assertIn("Character EVA",answer["messages"][0]["content"])
        self.assertEqual(answer["messages"][-1],request()["messages"][-1])
        self.assertEqual(turn.finish("带把伞吧。"),"带把伞吧。")

    def test_grass_is_compact_and_both_calls_bounded(self):
        turn=router.Turn(request("Check my Grass and weather"))
        turn.select(decision("both"))
        self.assertEqual(len(turn.calls),2)
        obj={"status":"partial","success":True,"visible_networks":4,
             "unknown":0,"connected":1,"points":{"epoch_network_points":12.5,"epoch_uptime_points":100}}
        with patch.object(router.grass,"check_status",return_value=obj) as f:
            data=router.execute(turn.calls[0])
            f.assert_called_once_with()
        self.assertEqual(data["connected"],1)
        self.assertNotIn("visible_networks",data)
        turn.add(turn.calls[0],data)
        turn.add(turn.calls[1],{"status":"location_required"})
        turn.prepare_answer()
        # A command in the answer phase must never run a third tool.
        self.assertIn("12.5",turn.finish("skill:grass"))
        self.assertEqual(len(turn.records),2)

    def test_invalid_decision_retried_once_then_no_tool(self):
        turn=router.Turn(request())
        self.assertFalse(turn.select("I am checking"))
        self.assertTrue(turn.retried)
        self.assertFalse(turn.request["think"])
        self.assertEqual(turn.request["options"]["num_predict"],256)
        self.assertTrue(turn.select("{}"))
        self.assertTrue(turn.ready)
        self.assertFalse(turn.calls)
        self.assertEqual(turn.records[0]["result"]["status"],"invalid_skill_command")
        self.assertNotIn("format",turn.prepare_answer())

    def test_dashboard_and_login_error_fallback(self):
        for status,phrase in (("dashboard_unrecognized","dashboard"),("login_required","sign in")):
            turn=router.Turn(request("Check Grass"))
            turn.select(decision("grass"))
            turn.add(turn.calls[0],{"status":status})
            turn.prepare_answer()
            reply=turn.finish("skill:grass")
            self.assertIn(phrase,reply)
            self.assertNotIn('"status"',reply)
            self.assertEqual(turn.grass_login_notice(),status=="login_required")

    def test_stream_hides_tool_commands(self):
        events=[]
        gate=router.StreamGate(events.append)
        for token in (" ", "sk", "ill",":","grass"):
            gate({"type":"delta","text":token})
        self.assertEqual(events,[])
        gate.finish("已完成")
        self.assertEqual(events,[{"type":"delta","text":"已完成"}])

    def test_stream_preserves_normal_reply(self):
        events=[]
        gate=router.StreamGate(events.append)
        for token in ("s","u","re","!"):
            gate({"type":"delta","text":token})
        gate.finish("sure!")
        self.assertEqual("".join(e["text"] for e in events),"sure!")


if __name__=="__main__":
    unittest.main()
