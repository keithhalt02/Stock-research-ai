"""Bounded social source diagnostics and opt-in YouTube comment sampling."""
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote_plus
from urllib.request import Request, urlopen
import json
import re
from social_intelligence import classify, normalize
from headline_context import subjects

def error_kind(exc):
    if isinstance(exc, HTTPError):
        code=exc.code
        if code in (401,403): return "Access denied (HTTP %s)" % code
        if code==429: return "Rate limited (HTTP 429)"
        if 500<=code<=599: return "Provider unavailable (HTTP %s)" % code
        return "HTTP %s" % code
    if isinstance(exc,(TimeoutError,URLError)): return "Network or timeout error"
    if isinstance(exc,(ValueError,TypeError)): return "Invalid provider response"
    return "Request failed"

def retry_transient(fetch,method,params):
    try:
        return fetch(method,params)
    except (HTTPError,TimeoutError,URLError) as exc:
        if isinstance(exc,HTTPError) and not 500<=exc.code<=599:
            raise
        return fetch(method,params)

def recent(value,now):
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return dt.tzinfo is not None and now-timedelta(days=7)<=dt<=now
    except (TypeError,ValueError):
        return False

def youtube_json(api_key,method,params):
    if method not in ("search","commentThreads") or not api_key:
        raise ValueError("YouTube configuration invalid")
    url="https://www.googleapis.com/youtube/v3/"+method+"?"+urlencode(dict(params,key=api_key))
    req=Request(url,headers={"Accept":"application/json","User-Agent":"PersonalMarketIntelligence/6.3"})
    with urlopen(req,timeout=12) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000: raise ValueError("Response too large")
    return json.loads(raw)

def youtube_sample(fetch,query,now):
    """One search + at most two commentThreads requests (102 nominal quota units).
    Search selects videos; returned top-level comments are a nonrepresentative sample.
    No comment text, author data or video payload persisted or exported."""
    query=query.strip()[:120]
    record=dict(topic=query,query=query,url="https://www.youtube.com/results?search_query="+quote_plus(query),
                provider="YouTube",matched_posts=0,signals={},candidate_topics=[],
                status="Unavailable; no conclusion",errors=[],videos_checked=0,quota_units_requested=100)
    try:
        payload=fetch("search",dict(part="snippet",type="video",q=query,maxResults=2,order="date",
              publishedAfter=(now-timedelta(days=7)).isoformat().replace("+00:00","Z"),
              relevanceLanguage="en",regionCode="US"))
        items=payload.get("items")
        if not isinstance(items,list): raise ValueError("Missing items")
    except Exception as exc:
        record["errors"].append(error_kind(exc))
        return record
    seen=set()
    candidates=set()
    checked=set()
    for item in items[:2]:
        vid=(item.get("id") or {}).get("videoId","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",str(vid)) or vid in checked: continue
        checked.add(vid)
        record["quota_units_requested"]+=1
        try:
            rows=fetch("commentThreads",dict(part="snippet",videoId=vid,maxResults=50,order="time",textFormat="plainText")).get("items")
            if not isinstance(rows,list): raise ValueError("Missing comment items")
            record["videos_checked"]+=1
            for row in rows[:50]:
                s=(((row.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {})
                value=s.get("textOriginal") or s.get("textDisplay")
                if not isinstance(value,str) or not recent(s.get("publishedAt"),now): continue
                identity=normalize(value)
                if not identity or identity in seen: continue
                seen.add(identity)
                signals=classify(value)
                for signal in signals:
                    record["signals"][signal]=record["signals"].get(signal,0)+1
                if "Reported shortage" in signals:
                    for subject in subjects(value.splitlines()[0][:160]):
                        if 1<=len(subject.split())<=6: candidates.add(subject)
        except Exception as exc:
            record["errors"].append(error_kind(exc))
    record["matched_posts"]=len(seen)
    record["candidate_topics"]=sorted(candidates)[:10]
    if record["videos_checked"]:
        record["status"]="Partial sample; geography and growth unverified" if record["errors"] else "Bounded sample; geography and growth unverified"
    elif not items:
        record["status"]="No matching videos returned; demand unknown"
    return record
