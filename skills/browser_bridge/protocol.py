"""Validate bounded declarative DOM read rules and responses.
Rules come from trusted local skill code, never from model messages or web text.
"""
import json
import re
from urllib.parse import urlsplit

FAILURES = {"unknown","browser_error","browser_timeout","bridge_error","extension_unavailable",
            "setup_required","busy","unsupported_platform","invalid_rule","permission_required",
            "unexpected_page","dashboard_unrecognized","access_blocked","login_required",
            "protocol_mismatch","extension_no_reply"}
NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")
def require(ok):
    if not ok:
        raise ValueError("Invalid read rule")

def origin(value):
    require(isinstance(value,str) and len(value)<=200)
    p=urlsplit(value)
    require(p.scheme in ("https","http") and p.hostname and not p.username and not p.password
            and not p.query and not p.fragment and p.path in ("","/"))
    require(p.scheme=="https" or p.hostname in ("127.0.0.1","localhost"))
    require(p.port is None or 1<=p.port<=65535)
    host=p.hostname
    require(re.fullmatch(r"[a-z0-9.-]+",host) is not None)
    return p.scheme+"://"+host+(":"+str(p.port) if p.port and p.port!=(443 if p.scheme=="https" else 80) else "")

def selector(s):
    require(isinstance(s,str) and 0<len(s)<=350 and not re.search(r"(?:^|[\s,>+~])(?:html|body|script|style|textarea|input|iframe|object|embed)(?:$|[\s.#[:>+~,])|\*|password|token|cookie|secret|credential|contenteditable",s,re.I))
    return s

def pattern(p):
    require(isinstance(p,str) and 0<len(p)<=240)
    # Regexes are authored by trusted local code, not user/model input.
    try:
        re.compile(p,re.I)
    except re.error as exc:
        raise ValueError("Invalid read pattern") from exc
    return p

def validate_spec(spec):
    require(isinstance(spec,dict) and set(spec)=={"url","origins","fields","required"})
    require(isinstance(spec["origins"],list) and 1<=len(spec["origins"])<=5)
    origins=[origin(v) for v in spec["origins"]]
    require(origins==spec["origins"] and len(set(origins))==len(origins))
    url=spec["url"]
    require(isinstance(url,str) and len(url)<=500)
    p=urlsplit(url)
    require(not p.username and not p.password and not p.query and not p.fragment and
            origin(p.scheme+"://"+p.netloc) in origins and p.path.startswith("/"))
    fields=spec["fields"]
    require(isinstance(fields,dict) and 1<=len(fields)<=12)
    require(isinstance(spec["required"],list) and all(isinstance(k,str) and k in fields for k in spec["required"]))
    for k,f in fields.items():
        require(isinstance(k,str) and NAME.fullmatch(k) and isinstance(f,dict))
        mode=f.get("mode")
        if mode=="match":
            require(set(f)=={"mode","selector","pattern"})
            selector(f["selector"]); pattern(f["pattern"])
        elif mode=="label":
            require(set(f)=={"mode","selector","label","pattern"})
            selector(f["selector"]); pattern(f["label"]); pattern(f["pattern"])
        elif mode=="column":
            require(set(f)=={"mode","headers","columns","fallback","pattern"})
            require(isinstance(f["headers"],list) and 1<=len(f["headers"])<=5 and
                    all(isinstance(g,list) and 1<=len(g)<=8 and all(isinstance(x,str) and 0<len(x)<=60 for x in g) for g in f["headers"]))
            require(isinstance(f["columns"],list) and 1<=len(f["columns"])<=8 and
                    all(isinstance(x,str) and 0<len(x)<=60 for x in f["columns"]))
            require(type(f["fallback"]) is int and 0<=f["fallback"]<=10)
            pattern(f["pattern"])
        else:
            raise ValueError("Unknown read mode")
    require(len(json.dumps(spec,ensure_ascii=False).encode("utf-8"))<=24000)
    return spec

def validate_response(spec,obj):
    if not isinstance(obj,dict):
        return {"status":"bridge_error"}
    status=obj.get("status")
    if isinstance(status,str) and status in FAILURES:
        return {"status":status}
    if status!="ok" or not isinstance(obj.get("fields"),dict):
        return {"status":"bridge_error"}
    out={}
    for name,f in spec["fields"].items():
        values=obj["fields"].get(name,[])
        if not isinstance(values,list) or len(values)>(500 if f["mode"]=="column" else 30):
            return {"status":"bridge_error"}
        matcher=re.compile(f["pattern"],re.I)
        if any(not isinstance(v,str) or len(v)>200 or (v!="" and not matcher.fullmatch(v)) for v in values):
            return {"status":"bridge_error"}
        out[name]=values
    return {"status":"ok","fields":out}
