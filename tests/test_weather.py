import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from skills.weather import weather


class WeatherTests(unittest.TestCase):
    def test_missing_default_does_not_request_network(self):
        with patch.object(weather,"default_city",return_value=None), patch.object(weather,"fetch") as f:
            self.assertEqual(weather.get_weather(),{"status":"location_required"})
            f.assert_not_called()

    def test_city_query_and_country_filter(self):
        self.assertEqual(weather.city_from_message("巴生明天天气"),"Klang, MY")
        self.assertEqual(weather.city_from_message("weather in Klang tomorrow"),"Klang")
        self.assertIsNone(weather.city_from_message("明天会下雨吗"))
        self.assertTrue(weather.wants_check("明天会下雨吗"))
        self.assertFalse(weather.wants_check("天气功能怎么做"))
        with patch.object(weather,"fetch",return_value={"results":[{"name":"Klang","country":"Malaysia","latitude":3.0,"longitude":101.4}]}) as f:
            place=weather.location("Klang, MY")
            self.assertEqual(place["name"],"Klang, Malaysia")
            self.assertEqual(f.call_args.args[1]["countryCode"],"MY")

    def test_mock_forecast_and_missing_probability(self):
        geo={"results":[{"name":"Klang","country":"Malaysia","latitude":3.0,"longitude":101.4}]}
        forecast={"timezone":"Asia/Kuala_Lumpur",
            "current":{"time":"2026-11-30T12:00","temperature_2m":30.1,"apparent_temperature":34,"weather_code":80},
            "daily":{"time":["2026-11-30","2026-12-01"],"weather_code":[80,95],
                     "temperature_2m_max":[32,31],"temperature_2m_min":[24,25],
                     "precipitation_probability_max":[80,None]},
            "hourly":{"time":["2026-11-30T12:00","2026-11-30T13:00"],"precipitation_probability":[0,70]}}
        with patch.object(weather,"fetch",side_effect=[geo,forecast]):
            obj=weather.get_weather("Klang, MY")
        self.assertEqual(obj["status"],"ok")
        self.assertEqual(obj["current"]["temperature_c"],30.1)
        self.assertEqual(obj["forecast"][0]["rain_probability_pct"],80)
        self.assertIsNone(obj["forecast"][1]["rain_probability_pct"])
        self.assertEqual(obj["next_hours"][0]["rain_probability_pct"],0)
        answer=weather.format_result(obj,"天气")
        self.assertIn("Open-Meteo",answer)
        self.assertIn("未知",answer)

    def test_default_cache_cooldown(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with patch.multiple(weather,CONFIG=root/"settings.json",CACHE=root/"last.json"):
                weather.write_local(weather.CONFIG,{"city":"Klang, MY"})
                self.assertTrue(weather.due())
                with patch.object(weather,"get_weather",return_value={"status":"weather_unavailable"}):
                    weather.check_default()
                self.assertFalse(weather.due())

if __name__=="__main__":
    unittest.main()
