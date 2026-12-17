"""On-demand public source discovery. No paid credentials or background jobs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlencode, urlparse, quote_plus
from urllib.request import Request, urlopen
from social_intelligence import analyze
from demand_sources import apple_chart, rank_changes

CATEGORIES = {
    'Toys / games': 'toys OR collectibles OR gaming',
    'Food / beverages': 'snacks OR drinks OR grocery',
    'Beauty / personal care': 'makeup OR skincare OR cosmetics',
    'Household / retail': 'household OR appliance OR retailer',
    'Technology': 'electronics OR gadgets OR smartphone',
    'Clothing / footwear': 'sneakers OR clothing OR apparel',
}
SIGNALS = r'(?i)\b(sold out|stockout|out of stock|shortage|surging demand|sales surge|viral|recall|returns|discontinued|demand falls|back in stock)\b'
BLSKY = 'https://public.api.bsky.app/xrpc/'
TRENDS = 'https://trends.google.com/trending/rss?geo=US'

def as_date(value):
    try:
        result = parsedate_to_datetime(value)
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None

def web_url(value):
    try:
        p = urlparse(value)
        return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password
    except (TypeError, ValueError):
        return False

def scan(rss, news_url, categories, now, keyword='', fetch_apps=apple_chart):
    if not categories and not keyword:
        raise ValueError('Select a category or enter a keyword.')
    queries = [(c, '('+CATEGORIES[c]+') ("sold out" OR "viral" OR "surging demand" OR "shortage" OR "recall" OR "demand falls") when:7d') for c in categories]
    if keyword.strip():
        queries.append(('Custom keyword', keyword.strip()+' when:7d'))
    jobs = [('US trending searches', TRENDS)] + [(c, news_url(q)) for c,q in queries]
    def fetch(job):
        name, url = job
        try:
            rows, stamp = rss(url)
            return name, rows, None
        except Exception:
            return name, [], 'Feed unavailable; no conclusion can be drawn.'
    apps, app_error = [], None
    with ThreadPoolExecutor(max_workers=4) as pool:
        app_job = pool.submit(fetch_apps)
        results = list(pool.map(fetch, jobs))
        try:
            apps = app_job.result()
            if not apps:
                app_error = 'No usable app chart entries; no conclusion can be drawn.'
        except Exception:
            app_error = 'App Store chart unavailable; no conclusion can be drawn.'
    leads, trends, errors = {}, [], []
    if app_error:
        errors.append({'source':'US App Store top free apps','error':app_error})
    for name, rows, error in results:
        if error:
            errors.append({'source':name,'error':error})
            continue
        for row in rows:
            title, link = str(row.get('title','')).strip(), str(row.get('link',''))
            when = as_date(row.get('date',''))
            if not title or not web_url(link):
                continue
            if name == 'US trending searches':
                trends.append({'title':title,'url':link,'date':str(row.get('date',''))})
                continue
            if when is None or not now-timedelta(days=7) <= when <= now:
                continue
            key = link
            if key in leads:
                if name not in leads[key]['categories']:
                    leads[key]['categories'].append(name)
                continue
            matches = sorted(set(x.lower() for x in re.findall(SIGNALS,title)))
            leads[key] = {'title':title,'url':link,'publisher':str(row.get('source','')),
                          'published_utc':when.isoformat(),'categories':[name],
                          'headline_keywords':matches,'status':'Unverified headline lead'}
    return {'retrieved_utc':now.isoformat(),'news':sorted(leads.values(),key=lambda x:(bool(x['headline_keywords']),x['published_utc']),reverse=True)[:80],
            'trends':trends[:35],'apps':apps,'errors':errors,'queries':len(jobs)+1}

def public_json(method, params):
    url = BLSKY+method+'?'+urlencode(params)
    request = Request(url,headers={'User-Agent':'MarketIntelligence personal research preview/5.0','Accept':'application/json'})
    with urlopen(request,timeout=12) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError('Response too large.')
    return json.loads(raw)

def post_uri(url, fetch=public_json):
    p=urlparse(url.strip())
    parts=p.path.strip('/').split('/')
    if p.scheme!='https' or p.netloc!='bsky.app' or len(parts)!=4 or parts[0]!='profile' or parts[2]!='post':
        raise ValueError('Enter a public bsky.app/profile/.../post/... URL.')
    actor, key=parts[1],parts[3]
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,250}',actor) or not re.fullmatch(r'[A-Za-z0-9._~-]{1,120}',key):
        raise ValueError('Invalid post link.')
    if not actor.startswith('did:'):
        actor=fetch('com.atproto.identity.resolveHandle',{'handle':actor}).get('did','')
    if not re.fullmatch(r'did:[A-Za-z0-9._:%-]{1,250}',actor):
        raise ValueError('Could not resolve public post.')
    return 'at://'+actor+'/app.bsky.feed.post/'+key

def reply_rows(thread, max_rows=200):
    rows=[]; seen=set()
    # Only returned direct and nested replies; never the seed post or hidden/blocked nodes.
    stack=list(reversed(thread.get('replies') or []))
    while stack and len(rows)<max_rows:
        item=stack.pop()
        if not isinstance(item,dict) or item.get('$type')!='app.bsky.feed.defs#threadViewPost':
            continue
        post=item.get('post') or {}; record=post.get('record') or {}
        uri=post.get('uri'); text=record.get('text')
        if uri and uri not in seen and isinstance(text,str):
            seen.add(uri)
            rows.append({'text':text,'date':record.get('createdAt','')})
        stack.extend(reversed(item.get('replies') or []))
    return rows

def thread_sample(url, fetch=public_json):
    uri=post_uri(url,fetch)
    payload=fetch('app.bsky.feed.getPostThread',{'uri':uri,'depth':2,'parentHeight':0})
    thread=payload.get('thread') or {}
    if thread.get('$type')!='app.bsky.feed.defs#threadViewPost':
        raise ValueError('Public thread unavailable.')
    return reply_rows(thread)

def render(st, rss, news_url, links):
    st.header('Automatic discovery')
    st.caption('One-click, on-demand research. No scheduled jobs or paid API required. News headlines, trending searches and app rankings are leads, not evidence of sales.')
    chosen=st.multiselect('Consumer categories',list(CATEGORIES),default=list(CATEGORIES))
    keyword=st.text_input('Optional product / brand keyword',max_chars=120,key='auto_keyword')
    if st.button('Scan for opportunities',type='primary'):
        st.session_state.pop('auto_scan',None)
        try:
            with st.spinner('Checking public news, search trends and App Store rankings…'):
                result=scan(rss,news_url,chosen,datetime.now(timezone.utc),keyword)
                if result['apps']:
                    prior=st.session_state.get('auto_apps_latest')
                    result['app_prior_time']=prior['time'] if prior else None
                    result['app_changes']=rank_changes(prior['rows'] if prior else [],result['apps'])
                    st.session_state.auto_apps_latest={'rows':result['apps'],'time':result['retrieved_utc']}
                st.session_state.auto_scan=result
        except ValueError as e:
            st.error(str(e))
    result=st.session_state.get('auto_scan')
    if result:
        st.caption('Last scan: '+result['retrieved_utc'])
        st.write(f"{len(result['news'])} dated headline leads · {len(result['trends'])} trending topics · {len(result.get('apps',[]))} ranked apps · {len(result['errors'])} failed feeds")
        for error in result['errors']:
            st.warning(error['source']+': '+error['error'])
        st.subheader('Recent headline leads')
        for i,row in enumerate(result['news'][:25]):
            with st.expander(row['title']):
                st.caption(row['publisher']+' · '+row['published_utc']+' · '+', '.join(row['categories']))
                st.write('Headline keywords: '+(', '.join(row['headline_keywords']) or 'None'))
                st.link_button('Read source',row['url'])
                st.caption('Check event date, independent corroboration, actual sales, company ownership and financial exposure. No ticker inferred.')
        with st.expander('US trending topics (not necessarily consumer products)'):
            for row in result['trends']:
                st.write(row['title'])
                st.link_button('Open trend',row['url'])
        if result.get('apps'):
            with st.expander('US App Store top free apps — adoption leads'):
                st.dataframe(result.get('app_changes',result['apps']),hide_index=True)
                prior_time=result.get('app_prior_time')
                st.caption('Compared with '+prior_time if prior_time else 'First successful scan; no rank-change baseline yet.')
                st.caption('Rank changes compare successful scans in this browser session; not a fixed daily interval. Chart rank is not downloads, revenue or proof of demand acceleration.')
        st.caption('Feed publication time may differ from event time; results are incomplete, and syndication may repeat stories. Personal research preview; no commercial redistribution rights established.')
    st.subheader('Find social conversations')
    term=st.text_input('Search term for social sources',max_chars=120,key='auto_social_term')
    if term.strip():
        for label,url in links(term).items():
            st.link_button(label,url)
        st.link_button('Bluesky search','https://bsky.app/search?q='+quote_plus(term))
    st.divider()
    st.subheader('Experimental public replies — Bluesky')
    st.caption('Uses the official public thread API. Paste one public post URL to retrieve up to 200 returned replies, two levels deep. No login, author profiles, likes, private data, automatic export, or persistent storage. This is a selected thread, not a representative market sample.')
    url=st.text_input('Bluesky public post URL',max_chars=500)
    allowed=st.checkbox('I am using this for personal research and have permission or another valid basis to analyze this content.',key='bsky_permission')
    if st.button('Fetch and analyze public replies',disabled=not allowed):
        st.session_state.pop('bsky_summary',None)
        try:
            with st.spinner('Fetching public replies…'):
                rows=thread_sample(url)
                if not rows:
                    st.info('No accessible replies returned. This does not establish that there are no replies.')
                else:
                    summary=analyze(rows,datetime.now(timezone.utc).date()-timedelta(days=1))
                    st.session_state.bsky_summary={'url':url,'summary':summary}
        except Exception:
            st.warning('Public API request unavailable or invalid post URL. No data was inferred. Try another public post or use the permitted CSV workflow.')
    if not allowed:
        st.session_state.pop('bsky_summary',None)
    batch=st.session_state.get('bsky_summary')
    if batch:
        r=batch['summary']
        st.caption('Analyzed source: '+batch['url'])
        st.write(f"{r['unique_texts']} unique reply texts · {r['duplicates']} duplicate texts")
        st.dataframe([{'signal':k,'matching_texts':v} for k,v in r['all_counts'].items()],hide_index=True)
        st.caption(r['limitations'])
        st.warning('No commercial clearance established. Do not generalize a selected thread or treat reports as sales.')
        if st.button('Clear reply analysis'):
            st.session_state.pop('bsky_summary',None)
            st.rerun()
