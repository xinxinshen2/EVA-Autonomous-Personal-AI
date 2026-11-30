import unittest
from unittest.mock import patch
from skills import router


def request():
    return {"messages":[{"role":"system","content":"Character EVA. Actual clock."},
                        {"role":"user","content":"Can I go outside without an umbrella?"}],
            "stream":True}


class SkillRouterTests(unittest.TestCase):
    def test_exact_commands(self):
        self.assertEqual(router.parse_call("skill:grass"),("grass",{}))
        self.assertEqual(router.parse_call('skill:weather {"city":"Tokyo, JP","days":7}'),
                         ("weather",{"city":"Tokyo, JP","days":7}))
        self.assertEqual(router.parse_call("skill:weather"),("weather",{}))
        for text in ("Tell me skill:grass", "skill:grass\nSome extra text",
                     "skill:unknown", 'skill:grass {"city":"Klang"}',
                     'skill:weather {"days":true}', 'skill:weather {"days":8}',
                     'skill:weather {"url":"https://example.com"}',
                     'skill:weather {"city":"https://example.com"}',
                     'skill:weather {"days":NaN}', 'skill:weather {} trailing'):
            self.assertIsNone(router.parse_call(text),text)

    def test_normal_reply_no_execution(self):
        turn=router.Turn(request())
        with patch.object(router,"execute") as execute:
            self.assertEqual(turn.accept("你好主人！"),(True,"你好主人！"))
            execute.assert_not_called()
        self.assertFalse(turn.records)

    def test_implicit_intent_model_selects_and_receives_real_fields(self):
        turn=router.Turn(request())
        self.assertIn("skill:weather",turn.request["messages"][0]["content"])
        self.assertEqual(turn.request["messages"][-1],request()["messages"][-1])
        finished,call=turn.accept('skill:weather {"days":1}')
        self.assertFalse(finished)
        data={"status":"ok","current":{"temperature_c":30},"forecast":[{"rain_probability_pct":80}]}
        with patch.object(router.weather,"get_weather",return_value=data) as f:
            result=router.execute(call)
            f.assert_called_once_with(None,1)
        turn.add(call,result)
        self.assertIn('"rain_probability_pct":80',turn.request["messages"][0]["content"])
        self.assertEqual(turn.request["messages"][-1],request()["messages"][-1])
        self.assertEqual(turn.accept("带把伞吧。"),(True,"带把伞吧。"))

    def test_grass_is_compact_and_calls_are_bounded(self):
        turn=router.Turn(request())
        _,call=turn.accept("skill:grass")
        obj={"status":"partial","success":True,"visible_networks":4,
             "unknown":0,"connected":1,"points":{"epoch_network_points":12.5,"epoch_uptime_points":100}}
        with patch.object(router.grass,"check_status",return_value=obj) as f:
            data=router.execute(call)
            f.assert_called_once_with()
        self.assertEqual(data["connected"],1)
        self.assertNotIn("visible_networks",data)
        turn.add(call,data)
        _,second=turn.accept("skill:weather")
        turn.add(second,{"status":"location_required"})
        self.assertTrue(turn.accept("skill:grass")[0])
        self.assertEqual(len(turn.records),2)

    def test_invalid_and_repeated_call_do_not_execute(self):
        turn=router.Turn(request())
        self.assertEqual(turn.accept("skill:shell"),(False,None))
        self.assertTrue(turn.accept("skill:grass")[0])
        self.assertEqual(len(turn.records),1)
        turn=router.Turn(request())
        _,call=turn.accept("skill:grass")
        turn.add(call,{"status":"login_required"})
        self.assertTrue(turn.grass_login_notice())
        self.assertEqual(turn.accept("skill:grass"),(False,None))
        self.assertTrue(turn.closed)
        done,reply=turn.accept("skill:grass")
        self.assertTrue(done)
        self.assertNotIn('"status"',reply)
        self.assertIn("sign in",reply)

    def test_dashboard_error_fallback_is_conversational(self):
        turn=router.Turn(request())
        _,call=turn.accept("skill:grass")
        turn.add(call,{"status":"dashboard_unrecognized"})
        self.assertNotIn("skill:grass",turn.request["messages"][0]["content"])
        self.assertEqual(turn.accept("skill:grass"),(False,None))
        done,reply=turn.accept("skill:grass")
        self.assertTrue(done)
        self.assertIn("dashboard",reply)
        self.assertNotIn("dashboard_unrecognized",reply)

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
