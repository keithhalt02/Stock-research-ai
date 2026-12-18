"""V6.4 bounded social and news reliability helpers. No paid API required."""
from datetime import timedelta
from html import unescape
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
import json
import re
from social_reliability import error_kind, recent
from social_intelligence import classify, normalize
from headline_context import subjects

RSS_LIMIT = 100
NEWS_LIMIT = 200
MASTODON_TAGS = {'toy':'toys','snack':'snacks','makeup':'makeup','household':'home','electronics':'technology','sneaker':'sneakers','sneakers':'sneakers','gaming':'gaming','tech':'technology','clothing':'fashion'}

def read_json(request, opener=urlopen):
    with opener(request, timeout=12) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError('Oversized response')
    return json.loads(raw)

def bluesky_authenticated(identifier, app_password, fetch=read_json):
    """Optional session for Bluesky-hosted accounts only. Never persist credentials/tokens."""
    payload=fetch(Request('https://bsky.social/xrpc/com.atproto.server.createSession',
        data=json.dumps({'identifier':identifier,'password':app_password}).encode(),
        headers={'Content-Type':'application/json','Accept':'application/json'},method='POST'))
    token=payload.get('accessJwt')
    if not isinstance(token,str) or not token or '\n' in token or '\r' in token:
        raise ValueError('Invalid session response')
    def search(method,params):
        if method!='app.bsky.feed.searchPosts':
            raise ValueError('Only read-only search is supported')
        return fetch(Request('https://bsky.social/xrpc/'+method+'?'+urlencode(params),
          headers={'Authorization':'Bearer '+token,'Accept':'application/json',
                   'atproto-proxy':'did:web:api.bsky.app#bsky_appview'}))
    return search

def mastodon_sample(label, now, fetch=read_json):
    """One public hashtag timeline, not full-text search or a representative sample."""
    tag=MASTODON_TAGS.get(label.casefold())
    if not tag:
        return None
    base='https://mastodon.social'
    url=base+'/api/v1/timelines/tag/'+quote(tag)+'?limit=40'
    out=dict(topic=label,query='#'+tag,url=base+'/tags/'+tag,provider='Mastodon',
             matched_posts=0,signals={},candidate_topics=[],status='Unavailable; no conclusion',
             errors=[],sample_posts=0)
    try:
        rows=fetch(Request(url,headers={'Accept':'application/json','User-Agent':'PersonalMarketResearch/6.4'}))
        if not isinstance(rows,list):
            raise ValueError('Invalid timeline')
        seen=set()
        candidates=set()
        for row in rows[:40]:
            if row.get('visibility')!='public' or row.get('reblog') or row.get('language')!='en' or not recent(row.get('created_at'),now):
                continue
            if (row.get('account') or {}).get('bot'):
                continue
            value=unescape(re.sub(r'<[^>]+>',' ',str(row.get('content',''))))
            identity=normalize(value)
            if not identity or identity in seen:
                continue
            seen.add(identity)
            signals=classify(value)
            if not any(s in signals for s in ('Purchase intent','Reported purchase','Reported repeat purchase','Reported shortage','Reported restock','Brand switching')):
                continue
            out['matched_posts']+=1
            for signal in signals:
                out['signals'][signal]=out['signals'].get(signal,0)+1
            if 'Reported shortage' in signals:
                for subject in subjects(value[:160]):
                    if 1<=len(subject.split())<=6:
                        candidates.add(subject)
        out['candidate_topics']=sorted(candidates)[:10]
        out['sample_posts']=len(seen)
        out['capped']=len(rows)>=40
        out['status']='Bounded hashtag sample; product identity, geography and growth unverified'
    except Exception as exc:
        out['errors'].append(error_kind(exc))
    return out

def headline_identity(title,publisher):
    """Conservative exact-title deduplication, not event-level equivalence."""
    title=' '.join(str(title).casefold().split())
    suffix=' - '+' '.join(str(publisher).casefold().split())
    if publisher and title.endswith(suffix):
        title=title[:-len(suffix)]
    return ' '.join(re.sub(r'[^\w\s]',' ',title).split())

def news_coverage(results, unique_count):
    """A capped feed, undated row or capped combined collection is not complete."""
    relevant=[(rows,error) for name,rows,error in results if name!='US trending searches']
    return bool(relevant) and unique_count<=NEWS_LIMIT and all(
        not error and len(rows)<RSS_LIMIT and all(r.get('date') for r in rows)
        for rows,error in relevant)
