"""Standalone read-only weather skill, powered by Open-Meteo (non-commercial use).

Only a city name or its coordinates go to the fixed public weather APIs.
No browser, credentials, local HTTP server, or periodic background polling.
"""
import argparse
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("EVA_DATA_DIR", ROOT / "data")) / "weather"
CONFIG = DATA / "settings.json"
CACHE = DATA / "last_status.json"
COOLDOWN = 1800
SOURCE = "Open-Meteo"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
CURRENT = ("temperature_2m", "apparent_temperature", "relative_humidity_2m",
           "weather_code", "precipitation", "wind_speed_10m")
DAILY = ("weather_code", "temperature_2m_max", "temperature_2m_min",
         "precipitation_probability_max", "precipitation_sum")
HOURLY = ("precipitation_probability", "temperature_2m", "weather_code")
ALIASES = {"吉隆坡":"Kuala Lumpur, MY", "巴生":"Klang, MY",
           "莎阿南":"Shah Alam, MY", "沙亚南":"Shah Alam, MY",
           "八打灵再也":"Petaling Jaya, MY", "新加坡":"Singapore, SG",
           "槟城":"George Town, MY", "新山":"Johor Bahru, MY",
           "东京":"Tokyo, JP", "台北":"Taipei, TW", "香港":"Hong Kong, HK",
           "北京":"Beijing, CN", "上海":"Shanghai, CN"}
CODES = {0:"clear",1:"mostly clear",2:"partly cloudy",3:"overcast",
         45:"fog",48:"freezing fog",51:"light drizzle",53:"drizzle",55:"heavy drizzle",
         56:"freezing drizzle",57:"heavy freezing drizzle",61:"light rain",
         63:"rain",65:"heavy rain",66:"freezing rain",67:"heavy freezing rain",
         71:"light snow",73:"snow",75:"heavy snow",77:"snow grains",
         80:"light showers",81:"showers",82:"heavy showers",85:"snow showers",
         86:"heavy snow showers",95:"thunderstorm",96:"thunderstorm with hail",
         99:"severe thunderstorm with hail"}
ZH = {0:"晴天",1:"大致晴朗",2:"局部多云",3:"阴天",45:"雾",48:"冻雾",
      51:"小毛毛雨",53:"毛毛雨",55:"较强毛毛雨",56:"冻毛毛雨",57:"较强冻毛毛雨",
      61:"小雨",63:"中雨",65:"大雨",66:"冻雨",67:"较强冻雨",71:"小雪",
      73:"中雪",75:"大雪",77:"雪粒",80:"小阵雨",81:"阵雨",82:"强阵雨",
      85:"阵雪",86:"强阵雪",95:"雷雨",96:"雷雨伴冰雹",99:"强雷雨伴冰雹"}


def read_local(path):
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def write_local(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def fetch(url, params):
    if url not in (GEOCODE, FORECAST):
        raise ValueError("Unapproved endpoint")
    req = Request(url+"?"+urlencode(params), headers={"User-Agent":"EVA-Weather/1.0",
                                                      "Accept":"application/json"})
    with urlopen(req, timeout=12) as resp:
        raw = resp.read(1048577)
    if len(raw)>1048576:
        raise ValueError("Oversized response")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("error"):
        raise ValueError("Invalid weather API response")
    return obj


def clean_city(city):
    if not isinstance(city, str):
        raise ValueError("Invalid city")
    city = city.strip()
    if not 2 <= len(city) <= 80 or not re.fullmatch(r"[\w\s,.'’\-]+", city):
        raise ValueError("Invalid city")
    return ALIASES.get(city, city)


def num(x, low=-1e6, high=1e6):
    return x if type(x) in (int,float) and math.isfinite(x) and low<=x<=high else None


def location(city):
    city = clean_city(city)
    params = {"name":city,"count":5,"language":"en","format":"json"}
    if re.search(r",\s*[A-Za-z]{2}$", city):
        params["name"], country = city.rsplit(",",1)
        params["countryCode"] = country.strip().upper()
    matches = fetch(GEOCODE,params).get("results",[])
    valid = []
    for r in matches[:5]:
        if not isinstance(r,dict):
            continue
        lat,lon = num(r.get("latitude"),-90,90),num(r.get("longitude"),-180,180)
        if lat is None or lon is None or not isinstance(r.get("name"),str):
            continue
        name = ", ".join(dict.fromkeys(str(r[k])[:80] for k in ("name","admin1","country") if r.get(k)))
        valid.append({"name":name,"latitude":lat,"longitude":lon})
    if not valid:
        return None
    # The provider's ranked first result is used; report the resolved city explicitly.
    return valid[0]


def default_city():
    val = read_local(CONFIG).get("city")
    try:
        return clean_city(val)
    except ValueError:
        return None


def available():
    return default_city() is not None


def last_status():
    return read_local(CACHE)


def due():
    stamp = last_status().get("checked_at",0)
    return available() and type(stamp) in (float,int) and time.time()-stamp >= COOLDOWN


def get_weather(city=None, days=3):
    city = city or default_city()
    if not city:
        return {"status":"location_required"}
    if type(days) is not int or not 1<=days<=7:
        return {"status":"invalid_days"}
    try:
        place = location(city)
        if not place:
            return {"status":"location_not_found"}
        raw = fetch(FORECAST,{"latitude":place["latitude"],"longitude":place["longitude"],
                "current":",".join(CURRENT),"daily":",".join(DAILY),"hourly":",".join(HOURLY),
                "timezone":"auto","forecast_days":days,"temperature_unit":"celsius",
                "wind_speed_unit":"kmh","precipitation_unit":"mm"})
        cur,daily,hourly = raw.get("current",{}),raw.get("daily",{}),raw.get("hourly",{})
        def field(data,k,i=None):
            v=data.get(k)
            if i is not None:
                v=v[i] if isinstance(v,list) and i<len(v) else None
            return num(v,0,100) if "probability" in k or "humidity" in k else num(v)
        def condition(code):
            return CODES.get(code,"unknown")
        code=field(cur,"weather_code")
        now=cur.get("time")
        if not isinstance(now,str):
            return {"status":"data_unavailable"}
        moment=datetime.fromisoformat(now)
        forecasts=[]
        for i,day in enumerate(daily.get("time",[])[:days]):
            if not isinstance(day,str):
                continue
            w=field(daily,"weather_code",i)
            forecasts.append({"date":day,"condition":condition(w),"code":w,
                "high_c":field(daily,"temperature_2m_max",i),"low_c":field(daily,"temperature_2m_min",i),
                "rain_probability_pct":field(daily,"precipitation_probability_max",i),
                "precipitation_mm":field(daily,"precipitation_sum",i)})
        upcoming=[]
        for i,t in enumerate(hourly.get("time",[])):
            if not isinstance(t,str):
                continue
            dt=datetime.fromisoformat(t)
            if moment<=dt<=moment+timedelta(hours=6):
                w=field(hourly,"weather_code",i)
                upcoming.append({"time":t,"temperature_c":field(hourly,"temperature_2m",i),
                                 "rain_probability_pct":field(hourly,"precipitation_probability",i),
                                 "condition":condition(w),"code":w})
        obj={"status":"ok","source":SOURCE,"location":place["name"],
             "timezone":str(raw.get("timezone",""))[:80],"as_of":now,
             "current":{"temperature_c":field(cur,"temperature_2m"),"feels_like_c":field(cur,"apparent_temperature"),
                        "humidity_pct":field(cur,"relative_humidity_2m"),"condition":condition(code),"code":code,
                        "precipitation_mm":field(cur,"precipitation"),"wind_kmh":field(cur,"wind_speed_10m")},
             "forecast":forecasts,"next_hours":upcoming[:7]}
        if obj["current"]["temperature_c"] is None and not forecasts:
            return {"status":"data_unavailable"}
        if obj["current"]["temperature_c"] is None or not forecasts:
            obj["status"]="partial"
        return obj
    except (OSError, ValueError, TypeError, OverflowError, AttributeError, KeyError):
        return {"status":"weather_unavailable"}


def check_default():
    obj=get_weather()
    try:
        write_local(CACHE,{**obj,"checked_at":int(time.time())})
    except OSError:
        pass
    return obj


def wants_check(message):
    if not isinstance(message,str):
        return False
    if re.search(r"天气API|天气功能|天气技能|weather API|weather skill|weather code", message, re.I):
        return False
    return bool(re.search(r"天气|氣溫|气温|降雨|下雨|雷雨|会不会雨|會不會雨|天氣|temperature|weather|forecast|will it rain|rain chance",message,re.I))


def city_from_message(message):
    """Extract only a short city phrase, never submit an entire conversation."""
    for alias in sorted(ALIASES,key=len,reverse=True):
        if alias in message:
            return ALIASES[alias]
    # Explicit English place before/after weather, or a Chinese city directly
    # adjacent to the weather keyword. Unknown constructions use the configured city.
    patterns = [
        r"(?:weather|forecast|temperature)\s+(?:in|at|for)\s+([A-Za-z][A-Za-z .,'\-]{1,65}?)(?=\s+(?:today|tomorrow|now|tonight|this week|please)\b|[?!。？]|$)",
        r"([A-Za-z][A-Za-z .,'\-]{1,50}?)\s+(?:weather|forecast)\b",
        r"([\u4e00-\u9fff]{2,12})(?:的)?(?:今天|明天|后天|現在|现在|今晚)?(?:的)?(?:天气|天氣)",
        r"([A-Za-z][A-Za-z .,'\-]{1,50}?)\s*(?:今天|明天|后天|现在|今晚)?(?:的)?(?:天气|天氣)",
    ]
    for pattern in patterns:
        m=re.search(pattern,message,re.I)
        if not m:
            continue
        city=m.group(1).strip(" ,")
        city=re.sub(r"^(?:EVA[, ]*|what(?:'s| is) the |check |tell me |how is |today in |帮我看看|帮我查一下|帮我查|查询|查看|看看|今天|明天|后天|现在|今晚)+","",city,flags=re.I).strip(" ,")
        city=re.sub(r"(?:今天|明天|后天|现在|今晚|的)$","",city).strip()
        if city and city.lower() not in {"the","today","tomorrow","local","current","my","what is the","what's the","how is the","what is","what's","how is","主人","我们","我这里","这里","什么","怎么样","当地","本地"}:
            try:
                return clean_city(city)
            except ValueError:
                pass
    return None


def query(message):
    city=city_from_message(message)
    days=7 if re.search(r"一周|七天|7天|7.day|week",message,re.I) else 3
    if city:
        return get_weather(city,days)
    if not default_city():
        return {"status":"location_required"}
    if days==3:
        return check_default()
    return get_weather(days=days)


def format_result(obj,message=""):
    english=not re.search(r"[\u4e00-\u9fff]",message)
    status=obj.get("status")
    if status not in {"ok","partial"}:
        if status=="location_required":
            return ("Which city should I check? Set a default with weather.py --set-default \"Klang, MY\"."
                    if english else "主人，想查哪个城市的天气呢？可以用 weather.py --set-default \"Klang, MY\" 设置常用城市。")
        if status=="location_not_found":
            return "I couldn't find that city. Try a city and country code." if english else "主人，找不到这个城市，请试试城市名加国家代码。"
        return "Weather data is unavailable right now. I won't guess." if english else "主人，暂时无法获取天气数据，我不会乱猜。"
    cur=obj["current"]
    def shown(v,unit):
        return str(v)+unit if v is not None else ("unavailable" if english else "未知")
    def cond(r):
        return r.get("condition","unknown") if english else ZH.get(r.get("code"),"未知")
    lines=[f'{obj["location"]} ({obj["as_of"]})',
           (f'Now: {cond(cur)}, {shown(cur["temperature_c"],"°C")}, feels like {shown(cur["feels_like_c"],"°C")}.'
            if english else f'目前{cond(cur)}，{shown(cur["temperature_c"],"°C")}，体感 {shown(cur["feels_like_c"],"°C")}。')]
    for day in obj["forecast"]:
        lines.append(f'{day["date"]}: {cond(day)}, {shown(day["low_c"],"°C")}–{shown(day["high_c"],"°C")}, '+("daily maximum precipitation probability " if english else "当日最高降水概率 ")+shown(day["rain_probability_pct"],"%"))
    if obj.get("next_hours"):
        hours=", ".join(h["time"][11:16]+" "+shown(h["rain_probability_pct"],"%") for h in obj["next_hours"])
        lines.append(("Upcoming hourly precipitation probability: " if english else "未来几小时降水概率：")+hours)
    lines.append("Source: Open-Meteo (forecast, not a guarantee)." if english else "数据来源：Open-Meteo，预报并非保证。")
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("city",nargs="?",help="City or city, country code")
    parser.add_argument("--set-default",metavar="CITY",help="Save your preferred city locally")
    parser.add_argument("--days",type=int,choices=range(1,8),default=3)
    parser.add_argument("--disable",action="store_true",help="Clear the default city")
    args=parser.parse_args()
    if args.disable:
        CONFIG.unlink(missing_ok=True)
        return 0
    if args.set_default:
        try:
            city=clean_city(args.set_default)
            place=location(city)
            if not place:
                raise ValueError("City not found")
            write_local(CONFIG,{"city":city})
            CACHE.unlink(missing_ok=True)
            print(json.dumps({"status":"ok","default_city":place["name"]},ensure_ascii=False))
            return 0
        except (OSError,ValueError,TypeError,AttributeError):
            print('{"status":"location_setup_failed"}')
            return 1
    obj=check_default() if not args.city and args.days==3 else get_weather(args.city,args.days)
    print(json.dumps(obj,ensure_ascii=False,allow_nan=False))
    return 0 if obj.get("status") in {"ok","partial"} else 1


if __name__=="__main__":
    raise SystemExit(main())
