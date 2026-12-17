"""V6.2 conservative candidate normalization and opt-in public social discovery."""
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

from social_intelligence import classify as classify_comment, normalize
from headline_context import subjects

# Explicit portfolio source; candidate still requires current SEC directory match.
BRANDS = [
    (r"\bm\s*[.·]\s*a\s*[.·]\s*c\b|\bmac cosmetics\b|\bmake.up art cosmetics\b",
     "EL", "https://www.elcompanies.com/en/our-brands/mac", "M.A.C cosmetics"),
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
    if "'" in value:
        # Only strip a possessive prefix if the residual term is a distinct name.
        parts=value.split("'s ",1)
        if len(parts)==2 and len(parts[0].split())>=2 and len(parts[1].split())==1:
            value=parts[1]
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
            dates=[d for d in (match.get("first_observed_headline_utc"),item.get("first_observed_headline_utc")) if d]
            if dates: match["first_observed_headline_utc"]=min(dates)
            match["source_types"]=len({"News" if "headline" in k.lower() or "news" in k.lower() else k for k,v in match["evidence"].items() if v})
        groups[name]=out
    return groups

def brand_matches(lead, issuers):
    """Small sourced registry, not an exhaustive or automatically refreshed ownership database."""
    topics=[lead.get("topic","")]+lead.get("aliases",[])
    out=[]
    for pattern,ticker,url,name in BRANDS:
        if not any(re.search(pattern,t,re.I) for t in topics):
            continue
        for issuer in issuers:
            if issuer["ticker"]==ticker and "lauder" in issuer["name"].casefold():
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
    queries.extend((SOCIAL_TERMS[c],SOCIAL_TERMS[c]+' "sold out"') for c in categories if c in SOCIAL_TERMS)
    def one(pair):
        label,query=pair
        link="https://bsky.app/search?q="+quote_plus(query)
        record=dict(topic=label,query=query,url=link,matched_posts=0,signals={},candidate_topics=[],status="Unavailable; no conclusion")
        try:
            payload=fetch("app.bsky.feed.searchPosts",{"q":query,"sort":"latest","limit":30,"lang":"en"})
            posts=payload.get("posts")
            if not isinstance(posts,list): return record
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
        except Exception:
            pass
        return record
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one,queries[:4]))
