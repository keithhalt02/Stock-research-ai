"""V6.2 conservative candidate normalization and opt-in public social discovery."""
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

from social_intelligence import classify as classify_comment, normalize
from headline_context import subjects
from social_reliability import error_kind, retry_transient

# Explicit portfolio source; candidate still requires current SEC directory match.
BRANDS = [
    (r"\bm\s*[.·]\s*a\s*[.·]\s*c\b|\bmac cosmetics\b|\bmake.up art cosmetics\b",
     "EL", "https://www.elcompanies.com/en/our-brands/mac", "M.A.C cosmetics", "lauder"),
    (r"\bplaystation\b|\bps5\b", "SONY",
     "https://www.sony.com/en/SonyInfo/News/Press/202501/25-007E/", "PlayStation", "sony"),
    (r"\buncrustables\b", "SJM",
     "https://www.smuckersuncrustables.com/articles/brand-history", "Uncrustables", "smucker"),
]
BAD_TOPIC = re.compile(r"^(?:it is time(?: to)?|is it time(?: to)?|what you need to know|here is why)$", re.I)
SOCIAL_TERMS = {
    "Toys / games": "toy", "Food / beverages": "snack",
    "Beauty / personal care": "makeup", "Household / retail": "household",
    "Technology": "electronics", "Clothing / footwear": "sneakers",
}

def key(value):
    value=unicodedata.normalize("NFKC",str(value)).casefold().replace("’","'")
    value=re.sub(r"\bm\s*[.·]\s*a\s*[.·]\s*c\b","mac cosmetics",value)
    value=re.sub(r"[^\w\s']", " ", value)
    value=re.sub(r"\s+"," ",value).strip()
    # Do not generically strip possessives: two named collections can be distinct.
    if re.fullmatch(r"vijay deverakonda's unhype",value):
        value="unhype"
    value=re.sub(r"\bmac cosmetics cosmetics\b","mac cosmetics",value)
    return re.sub(r"\bconsoles\b","console",value)

def event_links(lead):
    return {e.get("url") for kind,rows in lead.get("evidence",{}).items()
            if "headline" in kind.lower() for e in rows if e.get("url")}

def merge_groups(groups):
    """Merge exact normalized identities, or shared commercial story URLs within a group.
    Preserve aliases and all evidence. Never merge separate positive and negative groups."""
    for name,items in groups.items():
        out=[]
        for item in items:
            label=item["topic"]
            if BAD_TOPIC.fullmatch(label.strip()):
                continue  # Original classified headline remains accessible.
            aliases=[label]+item.get("aliases",[])
            match=next((x for x in out if key(label) in {key(a) for a in x["aliases"]}
                        or (name in {"demand","supply"} and event_links(x)&event_links(item)
                            and bool(event_links(x)) and event_links(x)==event_links(item))),None)
            if match is None:
                item["aliases"]=list(dict.fromkeys(aliases))
                out.append(item)
                continue
            match["aliases"]=list(dict.fromkeys(match["aliases"]+aliases))
            # Prefer the explicit product driving a sales headline over a retailer label.
            if any(re.search(r"\bas (?:viral\s+)?"+re.escape(label)+r"\s+(?:draw|drive|fuel|boost|lift|attract)", e.get("title",""),re.I) for e in item.get("evidence",{}).get("Demand-related headline",[])):
                match["topic"]=label
            for kind,rows in item.get("evidence",{}).items():
                bucket=match["evidence"].setdefault(kind,[])
                bucket.extend(e for e in rows if e.get("url") not in {v.get("url") for v in bucket})
            match["priority"]=max(match.get("priority",0),item.get("priority",0))
            # Preserve rank history when only one alias has an observed baseline.
            gains=[g for g in (match.get("rank_gain_7d"), item.get("rank_gain_7d")) if type(g) is int]
            if gains and len(set(gains))==1: match["rank_gain_7d"]=gains[0]
            elif len(set(gains))>1: match["rank_gain_7d"]=None
            dates=[d for d in (match.get("first_observed_headline_utc"),item.get("first_observed_headline_utc")) if d]
            if dates: match["first_observed_headline_utc"]=min(dates)
            match["source_types"]=len({"News" if "headline" in k.lower() or "news" in k.lower() else k for k,v in match["evidence"].items() if v})
        groups[name]=out
    return groups

def brand_matches(lead, issuers):
    """Small sourced registry, not an exhaustive or automatically refreshed ownership database."""
    topics=[lead.get("topic","")]+lead.get("aliases",[])
    out=[]
    for pattern,ticker,url,name,issuer_word in BRANDS:
        if not any(re.search(pattern,t,re.I) for t in topics):
            continue
        for issuer in issuers:
            if issuer["ticker"]==ticker and issuer_word in issuer["name"].casefold():
                item={k:v for k,v in issuer.items() if k!="alias"}
                item["evidence"]=[{"reason":name+" appears in issuer's official brand portfolio; recheck current ownership and financial exposure","url":url}]
                out.append(item)
    return out

def match_social_batch(batch, lead):
    if not batch or not key(batch.get("subject","")):
        return None
    # Do not use shared-story aliases to equate a retailer's whole business with a product.
    if key(batch["subject"])!=key(lead.get("topic","")):
        return None
    return dict(batch,subject=lead["topic"])

def discover_social(fetch, categories, now, keyword=""):
    """Bounded, opt-in, latest English public posts. No raw text/author data retained.
    Search hits are selected observations, NOT a representative US sample or growth metric."""
    queries=[]
    if keyword.strip(): queries.append((keyword.strip()[:120],keyword.strip()[:120]))
    terms=[SOCIAL_TERMS[c] for c in categories if c in SOCIAL_TERMS]
    if terms:
        offset=now.date().toordinal()%len(terms)
        terms=terms[offset:]+terms[:offset]
    intent=['"sold out"','"where can I buy"','"finally got"','"restock"']
    queries.extend((term,term+' '+intent[(i+now.date().toordinal())%len(intent)]) for i,term in enumerate(terms))
    def one(pair):
        label,query=pair
        link="https://bsky.app/search?q="+quote_plus(query)
        record=dict(topic=label,query=query,url=link,matched_posts=0,signals={},candidate_topics=[],status="Unavailable; no conclusion",provider="Bluesky",errors=[])
        try:
            payload=retry_transient(fetch,"app.bsky.feed.searchPosts",{"q":query,"sort":"latest","limit":30,"lang":"en"})
            posts=payload.get("posts")
            if not isinstance(posts,list): raise ValueError("Missing posts")
            seen=set(); candidates=set()
            for post in posts[:30]:
                data=post.get("record") or {}
                text=data.get("text")
                if not isinstance(text,str): continue
                try:
                    dt=datetime.fromisoformat(str(data.get("createdAt","")).replace("Z","+00:00"))
                    if dt.tzinfo is None or not now-timedelta(days=7)<=dt<=now: continue
                except (ValueError,TypeError): continue
                identity=normalize(text)
                if not identity or identity in seen: continue
                seen.add(identity)
                for signal in classify_comment(text):
                    record["signals"][signal]=record["signals"].get(signal,0)+1
                # Conservative explicit short subject from a sellout claim; never manufacture a brand.
                if "Reported shortage" in classify_comment(text):
                    for subject in subjects(text.splitlines()[0][:160]):
                        if not BAD_TOPIC.fullmatch(subject) and 1<=len(subject.split())<=6:
                            candidates.add(subject)
            record.update(matched_posts=len(seen),candidate_topics=sorted(candidates)[:10],
                          status="Bounded sample; geography and growth unverified",
                          capped=bool(payload.get("cursor")) or len(posts)>=30)
        except Exception as exc:
            record["errors"].append(error_kind(exc))
        return record
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one,queries[:4]))


# Explicit, independently sourced historical event, not a generic brand launch rule.
# A new restock or relaunch must be evaluated independently, never assumed stale.
HISTORICAL_EVENTS = [{
    "identity": r"\btaraji\b.*\b(?:m\s*[.·]\s*a\s*[.·]\s*c|mac cosmetics)\b",
    "claim": r"\bsold out so fast\b.*\b(?:mom|mother)\b",
    "original_event_date": "2016-09-06",
    "source": "https://www.allure.com/story/taraji-p-henson-mac-collection",
    "corroboration": "https://www.essence.com/beauty/taraji-p-henson-mac-collection-sold-out/",
}]

def assess_event(lead):
    """Publication time is never promoted to event time. Exact historical claim
    matches are flagged for review; unrelated current claims remain unknown."""
    rows=[e for kind,entries in lead.get("evidence",{}).items()
          if "headline" in kind.lower() for e in entries]
    hits=[]
    for row in rows:
        title=str(row.get("title",""))
        for event in HISTORICAL_EVENTS:
            if (re.search(event["identity"],title,re.I) and re.search(event["claim"],title,re.I)
                    and not re.search(r"\b(?:relaunch|reissue|new collection|again|restock)\b",title,re.I)):
                hits.append({k:v for k,v in event.items() if k not in ("identity","claim")}|{"headline_url":row.get("url","")})
    return {"status":"Known historical claim; verify whether new event exists" if hits else "Event date unverified",
            "historical_matches":hits,
            "limitation":"RSS publication date is not event date. A historical match is a review flag, not proof no new event occurred."}

def apply_event_review(groups):
    for group,items in list(groups.items()):
        for lead in items[:]:
            review=assess_event(lead)
            lead["event_review"]=review
            if review["historical_matches"] and group in ("demand","supply"):
                items.remove(lead)
                lead.update(group="watch",priority=0,status=review["status"])
                groups["watch"].append(lead)
    return groups

def add_social_watch(groups, discoveries):
    """Surface distinct public social phrases for manual research only.
    Never turn selected search hits into demand scores or verified purchases."""
    existing={key(label) for items in groups.values() for lead in items
              for label in [lead["topic"]]+lead.get("aliases",[])}
    for record in discoveries:
        for topic in record.get("candidate_topics",[])[:10]:
            identity=key(topic)
            if not identity or identity in existing or BAD_TOPIC.fullmatch(topic): continue
            if len(existing)>200: return
            existing.add(identity)
            groups["watch"].append(dict(topic=topic,aliases=[topic],group="watch",
                status="Public social phrase; verify product identity, geography and purchase evidence.",
                evidence={"Public social search":[{"title":record.get("query",""),"url":record.get("url",""),"publisher":record.get("provider","Bluesky")}]},
                rank_gain_7d=None,source_types=1,priority=1))


# Narrow research family, not an asserted causal or issuer relationship.
MEMORY_TITLE=re.compile(r"\b(?:memory(?:[- ]chip)?|ram|hbm|dram|nand)\s+(?:chip\s+)?(?:shortage|supply crunch|supply constraint|price hike)",re.I)
MEMORY_LABEL=re.compile(r"\b(?:memory|ram|hbm|dram|nand)\b",re.I)

def consolidate_memory(groups):
    """Combine supply-only fragments when an explicit memory constraint is
    present in a supporting headline. Keep all source links and aliases."""
    matches=[]
    for item in groups.get("supply",[]):
        if not MEMORY_LABEL.search(item.get("topic","")): continue
        if any(MEMORY_TITLE.search(e.get("title",""))
               for kind,rows in item.get("evidence",{}).items() if "headline" in kind.lower() or "news" in kind.lower()
               for e in rows):
            matches.append(item)
    if len(matches)<2: return groups
    target=matches[0]
    target["aliases"]=list(dict.fromkeys(["Memory chip shortage"]+
        [a for item in matches for a in [item["topic"]]+item.get("aliases",[])]))
    target["topic"]="Memory chip shortage"
    target["status"]="Related reported memory supply constraints; geography, causes and beneficiaries require separate verification."
    for item in matches[1:]:
        for kind,rows in item.get("evidence",{}).items():
            bucket=target["evidence"].setdefault(kind,[])
            for e in rows:
                if e.get("url") not in {v.get("url") for v in bucket}: bucket.append(e)
        target["priority"]=max(target.get("priority",0),item.get("priority",0))
        groups["supply"].remove(item)
    target["rank_gain_7d"]=None
    dates=[item.get("first_observed_headline_utc") for item in matches if item.get("first_observed_headline_utc")]
    if dates: target["first_observed_headline_utc"]=min(dates)
    target["source_types"]=len({"News" if "headline" in k.lower() or "news" in k.lower() else k
                                 for k,v in target["evidence"].items() if v})
    return groups
