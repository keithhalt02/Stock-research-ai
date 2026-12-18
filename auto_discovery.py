"""On-demand public source discovery. No paid credentials or background jobs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import json
import os
import re
from urllib.parse import urlencode, urlparse, quote_plus
from urllib.request import Request, urlopen
from social_intelligence import analyze
from demand_sources import apple_chart, rank_changes, youtube_chart
from rank_history import compare as compare_history
from research_quality import triage, report, timing_assessment
from demand_acceleration import assess_headlines, windows as acceleration_windows
from cross_source_demand import attach_cross_source, social_first_candidate
from stock_candidates import directory as parse_issuers, candidates as stock_candidates
from materiality import annual_baseline, default_scenarios, required_exposure
from discovery_v62 import (merge_groups, brand_matches, match_social_batch,
                           discover_social, apply_event_review, add_social_watch, consolidate_memory)
from social_reliability import youtube_sample, youtube_json
import scan_journal as journal
from reliability_v64 import RSS_LIMIT, NEWS_LIMIT, headline_identity, news_coverage, bluesky_authenticated, mastodon_sample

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

def keepa_chart(key, category, fetch=None):
    """One explicit US category request, no scraping, no retries."""
    if not key or not re.fullmatch(r'[1-9][0-9]{0,14}', str(category)):
        raise ValueError('Keepa requires a key and valid category ID.')
    url='https://api.keepa.com/bestsellers?'+urlencode({
        'key':key,'domain':1,'category':str(category),'range':0})
    if fetch is None:
        def fetch(url):
            req=Request(url,headers={'Accept':'application/json','User-Agent':'PersonalMarketIntelligence/5.2'})
            with urlopen(req,timeout=20) as response:
                raw=response.read(12_000_001)
            if len(raw)>12_000_000:
                raise ValueError('Response too large.')
            return json.loads(raw)
    payload=fetch(url)
    listing=payload.get('bestSellersList') or {}
    if str(listing.get('categoryId'))!=str(category) or listing.get('domainId')!=1:
        raise ValueError('No matching US category list returned.')
    rows=[]; seen=set()
    for position, asin in enumerate(listing.get('asinList',[])[:50],1):
        if isinstance(asin,str) and re.fullmatch(r'[A-Z0-9]{10}',asin) and asin not in seen:
            seen.add(asin)
            rows.append({'id':asin,'rank':position,'category_id':str(category),
                         'url':'https://www.amazon.com/dp/'+asin})
    if not rows:
        raise ValueError('No usable list entries.')
    return rows

def scan(rss, news_url, categories, now, keyword='', fetch_apps=apple_chart,
         fetch_youtube=None, fetch_amazon=None):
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
            # One bounded retry for transient feed failures; never treat a failure as zero demand.
            try:
                rows, stamp = rss(url)
                return name, rows, None
            except Exception:
                return name, [], 'Feed unavailable after retry; no conclusion can be drawn.'
    apps, app_error = [], None
    optional_rows, optional_errors = {}, []
    with ThreadPoolExecutor(max_workers=4) as pool:
        app_job = pool.submit(fetch_apps)
        optional_jobs={name:pool.submit(fn) for name,fn in
                       [('YouTube US popular videos',fetch_youtube),('Keepa US best sellers',fetch_amazon)]
                       if fn is not None}
        results = list(pool.map(fetch, jobs))
        try:
            apps = app_job.result()
            if not apps:
                app_error = 'No usable app chart entries; no conclusion can be drawn.'
        except Exception:
            app_error = 'App Store chart unavailable; no conclusion can be drawn.'
        for name, job in optional_jobs.items():
            try:
                rows=job.result()
                if not rows:
                    raise ValueError('No usable entries.')
                optional_rows[name]=rows
            except Exception:
                optional_errors.append({'source':name,'error':'Unavailable or quota/key invalid; no conclusion can be drawn.'})
    news_coverage_ok=all(not error and len(rows)<RSS_LIMIT for name,rows,error in results if name!='US trending searches')
    leads, trends, errors = {}, [], list(optional_errors)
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
            key = (headline_identity(title,row.get('source','')) or link, when.date().isoformat())
            if key in leads:
                if name not in leads[key]['categories']:
                    leads[key]['categories'].append(name)
                continue
            matches = sorted(set(x.lower() for x in re.findall(SIGNALS,title)))
            leads[key] = {'title':title,'url':link,'publisher':str(row.get('source','')),
                          'published_utc':when.isoformat(),'categories':[name],
                          'headline_keywords':matches,'status':'Unverified headline lead'}
    for name, rows, error in results:
        if name!='US trending searches' and not error and (len(rows)>=RSS_LIMIT or any(as_date(r.get('date','')) is None for r in rows)):
            errors.append({'source':name,'error':'Feed capped or undated; coverage incomplete.'})
    if len(leads)>NEWS_LIMIT:
        errors.append({'source':'Combined news','error':'Combined headline limit reached; coverage incomplete.'})
    return {'retrieved_utc':now.isoformat(),'news':sorted(leads.values(),key=lambda x:(bool(x['headline_keywords']),x['published_utc']),reverse=True)[:NEWS_LIMIT],
            'trends':trends[:35],'apps':apps,'optional_sources':optional_rows,'errors':errors,'queries':len(jobs)+1+len(optional_jobs),'news_coverage_ok':news_coverage_ok and news_coverage(results,len(leads)) and all(as_date(row.get('date','')) is not None for name,rows,error in results if name!='US trending searches' for row in rows)}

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

def private_setting(st, name, default=''):
    """Only server configuration; do not send credentials to AI or logs."""
    try:
        return st.secrets.get(name,os.environ.get(name,default))
    except (FileNotFoundError,KeyError):
        return os.environ.get(name,default)
    except Exception:
        return os.environ.get(name,default)

def identify_stocks(result, rss, news_url, load_directory):
    """One cached directory read and at most five targeted follow-up searches."""
    issuers=parse_issuers(load_directory())
    leads=result.get('trend_leads',[])
    now=datetime.fromisoformat(result['retrieved_utc'])
    def research(lead):
        term=re.sub(r'["\r\n]',' ',lead['topic'])[:100]
        q='"'+term+'" ("owned by" OR "parent company" OR manufacturer OR supplier OR retailer OR "maker of")'
        try:
            rows,_=rss(news_url(q))
            recent=[row for row in rows if web_url(row.get('link','')) and
                    (when:=as_date(row.get('date',''))) is not None and
                    now-timedelta(days=365)<=when<=now]
            return recent,False
        except Exception:
            return [],True
    with ThreadPoolExecutor(max_workers=3) as pool:
        followups=list(pool.map(research,leads[:5]))
    for i,lead in enumerate(leads):
        rows,failed=followups[i] if i<len(followups) else ([],False)
        found={}
        for alias in lead.get('aliases',[lead['topic']]):
            for candidate in stock_candidates(dict(lead,topic=alias),result.get('apps',[]),issuers,rows):
                previous=found.setdefault(candidate['ticker'],candidate)
                if previous is not candidate:
                    previous['evidence'].extend(e for e in candidate['evidence'] if e not in previous['evidence'])
        for candidate in brand_matches(lead,issuers):
            previous=found.setdefault(candidate['ticker'],candidate)
            if previous is not candidate:
                previous['evidence'].extend(e for e in candidate['evidence'] if e not in previous['evidence'])
        lead['stock_candidates']=list(found.values())[:8]
        lead['ownership_search']='failed' if failed else ('completed' if i<len(followups) else 'not requested')
    result['stock_directory_checked']=True


def attach_market_timing(result, rss, news_url):
    """Two bounded, credential-free RSS searches per lead, for up to five leads."""
    now = datetime.fromisoformat(result['retrieved_utc'])
    leads = result.get('trend_leads',[])[:5]
    def research(lead):
        term = re.sub(r'["\r\n]',' ',lead['topic'])[:100].strip()
        names = [c.get('name','') for c in lead.get('stock_candidates',[])[:3] if c.get('name')]
        queries = ['"'+term+'" when:365d',
                   '"'+term+'" (earnings OR analyst OR "quarterly results" OR guidance OR investor) when:365d']
        rows = list(result.get('news',[]))
        failed = False
        for query in queries:
            try:
                found,_ = rss(news_url(query))
                for row in found[:100]:
                    when = as_date(row.get('date',''))
                    if when and now-timedelta(days=365)<=when<=now and web_url(row.get('link','')):
                        rows.append(dict(title=str(row.get('title','')),url=row['link'],
                                         publisher=str(row.get('source','')),published_utc=when.isoformat()))
                # app.rss returns at most 100 items, so a full feed is not exhaustive.
                if len(found)>=RSS_LIMIT: failed = True
            except Exception:
                failed = True
        return timing_assessment(lead, rows, result['retrieved_utc'], names, failed)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assessments = list(pool.map(research,leads))
    for lead, assessment in zip(leads,assessments):
        lead['market_timing'] = assessment
        lead['market_awareness'] = assessment['status']+'. '+assessment['limitation']
        if assessment['search_incomplete']:
            result['errors'].append({'source':'Historical timing: '+lead['topic'],'error':'One or more historical feeds unavailable or capped; no early-signal conclusion.'})
    # Keep demand/supply/risk separate, but put already public leads behind unverified ones.
    # Unverified timing is not evidence of novelty and never earns a positive bonus.
    for items in result.get('research_groups',{}).values():
        for lead in items:
            if 'market_timing' not in lead:
                lead['market_timing']={'status':'Not checked; timing unknown'}
        items.sort(key=lambda lead:(lead['market_timing']['status']=='Investor coverage found',-lead['priority'],lead['topic'].casefold()))



def attach_demand_acceleration(result, rss, news_url):
    """Four identical searches with separate weekly dates, at most five leads."""
    now=datetime.fromisoformat(result['retrieved_utc'])
    leads=result.get('trend_leads',[])[:5]
    def research(lead):
        term=re.sub(r'["\r\n]',' ',lead['topic'])[:100].strip()
        batches=[]
        for start,end in acceleration_windows(now):
            # Query slightly wider at the lower edge; enforce exact UTC dates below.
            q='"'+term+'" after:'+(start-timedelta(days=1)).date().isoformat()+' before:'+end.date().isoformat()
            batch={'rows':[],'failed':False,'truncated':False}
            try:
                found,_=rss(news_url(q))
                # app.rss returns at most 100 rows. A full result is potentially capped.
                batch['truncated']=len(found)>=RSS_LIMIT
                for row in found[:RSS_LIMIT]:
                    when=as_date(row.get('date',''))
                    if when is None:
                        batch['failed']=True
                        continue
                    if start<=when<end and web_url(row.get('link','')):
                        batch['rows'].append(dict(title=str(row.get('title','')),
                            url=row['link'],publisher=str(row.get('source','')),published_utc=when.isoformat()))
            except Exception:
                batch['failed']=True
            batches.append(batch)
        return assess_headlines(lead['topic'],batches,now)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assessments=list(pool.map(research,leads))
    for lead, assessment in zip(leads,assessments):
        lead['demand_acceleration']=assessment
        if assessment['status']=='Incomplete or capped feed; acceleration unknown':
            result['errors'].append({'source':'Weekly demand evidence: '+lead['topic'],
                'error':'A weekly search was unavailable, undated or reached the result limit; no acceleration conclusion.'})
    for items in result.get('research_groups',{}).values():
        for lead in items:
            lead.setdefault('demand_acceleration',{'status':'Not checked; acceleration unknown'})
    # Keep the market-timing rank unchanged until the new metric is validated on live data.
    result['acceleration_queries']=4*len(leads)


def attach_materiality(result, load_financials):
    """Check at most five unique issuers per scan; preserve all other leads."""
    checked={}
    for lead in result.get('trend_leads',[]):
        for company in lead.get('stock_candidates',[]):
            cik=company.get('cik')
            if cik not in checked and len(checked)<5:
                try:
                    baseline=annual_baseline(load_financials(int(cik)))
                    checked[cik]={'baseline':baseline,'scenarios':default_scenarios(baseline)}
                except ValueError as exc:
                    checked[cik]={'error':str(exc)}
                except Exception:
                    checked[cik]={'error':'Annual filing retrieval or financial calculation unavailable.'}
            company['materiality']=checked.get(cik,{'error':'Not checked: five-issuer scan limit.'})

def render(st, rss, news_url, links, load_directory=None, load_financials=None):
    st.header('Automatic discovery')
    st.caption('One-click personal research. No scheduled jobs or paid API required. Optional sources use configured credentials only; rankings and attention are leads, not unit sales.')
    private = str(private_setting(st,'PRIVATE_APP_CONFIRMED',False)).lower()=='true'
    youtube_key = str(private_setting(st,'YOUTUBE_API_KEY','')).strip() if private else ''
    keepa_key = str(private_setting(st,'KEEPA_API_KEY','')).strip() if private else ''
    category = str(private_setting(st,'KEEPA_CATEGORY_ID','')).strip() if private else ''
    keepa_enabled = private and bool(keepa_key) and bool(re.fullmatch(r'[1-9][0-9]{0,14}',category)) and str(private_setting(st,'KEEPA_ENABLED',False)).lower()=='true'
    st.caption('YouTube: '+('configured' if youtube_key else 'not configured')+' · Amazon / Keepa: '+('enabled (one category request per scan)' if keepa_enabled else 'disabled; no paid calls'))
    st.caption('Set private server secrets once. Keepa needs a separate API plan and explicit KEEPA_ENABLED=true; one list costs 50 tokens. No keys are stored in the repository.')
    history_path=str(private_setting(st,'RANK_HISTORY_PATH','')).strip() if private else ''
    history_sources={s.strip() for s in str(private_setting(st,'RANK_HISTORY_ALLOWED','')).split(',')} if history_path else set()
    journal_today=datetime.now(timezone.utc).date()
    journal_enabled=st.checkbox('Keep a personal aggregate scan journal (90 days)',value=False,key='v63_journal_enabled')
    st.caption('Session history can be downloaded and restored; enable only when permitted to retain these aggregate observations. Private disk persistence additionally requires RANK_HISTORY_ALLOWED=scan-aggregate (or include it in the comma-separated list).')
    if journal_enabled:
        upload=st.file_uploader('Restore scan journal JSON',type=['json'],key='v63_journal_upload')
        if upload and st.button('Restore journal',key='v63_journal_restore'):
            try:
                restored=journal.load_backup(upload.getvalue(),journal_today)
                old=st.session_state.get('v63_journal',[])
                merged=old
                for item in restored: merged=journal.record(merged,item,journal_today)
                st.session_state['v63_journal']=merged
                st.success('Journal restored; no raw comments or source payloads imported.')
            except (ValueError,TypeError,KeyError,OverflowError):
                st.error('Invalid scan journal backup.')
        if st.session_state.get('v63_journal'):
            st.download_button('Download scan journal backup',journal.backup(st.session_state['v63_journal']),file_name='scan_journal.json',mime='application/json',key='v63_journal_backup')
    else:
        st.session_state.pop('v63_journal',None)
    st.caption('Daily rank history: '+('configured for '+', '.join(sorted(history_sources- {''})) if history_path and history_sources- {''} else 'not enabled'))
    st.caption('Enable only for sources whose terms permit 90-day storage, on a private persistent disk. YouTube data is not stored.')
    chosen=st.multiselect('Consumer categories',list(CATEGORIES),default=list(CATEGORIES))
    keyword=st.text_input('Optional product / brand keyword',max_chars=120,key='auto_keyword')
    social_batch=st.session_state.get('social_result')
    use_sample=st.checkbox('Include my latest analyzed comment subject in this scan',value=bool(social_batch),disabled=not bool(social_batch))
    bsky_id=str(private_setting(st,'BLUESKY_IDENTIFIER','')).strip() if private else ''
    bsky_password=str(private_setting(st,'BLUESKY_APP_PASSWORD','')).strip() if private else ''
    public_social=st.checkbox('Search Bluesky posts (experimental, personal research only)',value=False)
    st.caption('Bluesky account connection: '+('configured' if bsky_id and bsky_password else 'not configured; public search only'))
    mastodon_fallback=st.checkbox('If Bluesky is unavailable, sample public Mastodon hashtags (no key)',value=False,disabled=not public_social)
    st.caption('Hashtag samples are not equivalent to keyword searches and cannot establish US geography or demand growth.')
    st.caption('Optional: up to four rotating public search queries, one retry only on transient failures. No paid API; optional Bluesky-hosted account app password in private server secrets. Raw posts are not retained; English posts do not establish US geography or purchases.')
    youtube_fallback=st.checkbox('If Bluesky search is unavailable, sample YouTube comments using my configured key (up to 102 nominal quota units)',value=False,disabled=not bool(youtube_key) or not public_social)
    st.caption('YouTube fallback requires a private configured API key and explicit opt-in. No paid API required for the base scan; Google quota and terms apply.')
    if st.button('Scan for opportunities',type='primary'):
        st.session_state.pop('auto_scan',None)
        try:
            with st.spinner('Checking public news, search trends and App Store rankings…'):
                now=datetime.now(timezone.utc)
                sample_subject=str((social_batch or {}).get('subject','')).strip()[:120] if use_sample else ''
                effective_keyword=keyword.strip() or sample_subject
                social_fetch=public_json
                auth_error=None
                if public_social and bsky_id and bsky_password:
                    try:
                        social_fetch=bluesky_authenticated(bsky_id,bsky_password)
                    except Exception as exc:
                        from social_reliability import error_kind
                        auth_error=error_kind(exc)
                social_discovery=discover_social(social_fetch,chosen,now,effective_keyword) if public_social else []
                failed_queries=[x for x in social_discovery if x['status'].startswith('Unavailable')]
                if public_social and mastodon_fallback:
                    for failed in failed_queries[:4]:
                        fallback=mastodon_sample(failed['topic'],now)
                        if fallback is not None:
                            social_discovery.append(fallback)
                if public_social and youtube_fallback and youtube_key and failed_queries:
                    query=effective_keyword or failed_queries[0]['query']
                    social_discovery.append(youtube_sample(lambda method,params:youtube_json(youtube_key,method,params),query,now))
                result=scan(rss,news_url,chosen,now,effective_keyword,
                            fetch_youtube=(lambda:youtube_chart(youtube_key)) if youtube_key else None,
                            fetch_amazon=(lambda:keepa_chart(keepa_key,category)) if keepa_enabled else None)
                if result['apps']:
                    prior=st.session_state.get('auto_apps_latest')
                    result['app_prior_time']=prior['time'] if prior else None
                    result['app_changes']=rank_changes(prior['rows'] if prior else [],result['apps'])
                    st.session_state.auto_apps_latest={'rows':result['apps'],'time':result['retrieved_utc']}
                result['daily_history']={}
                history_inputs=[('apple-us-free',result.get('apps',[]))]
                if keepa_enabled:
                    history_inputs.append(('keepa-us-'+category,result.get('optional_sources',{}).get('Keepa US best sellers',[])))
                for source, rows in history_inputs:
                    if source in history_sources and rows:
                        try:
                            result['daily_history'][source]=compare_history(history_path,source,rows,result['retrieved_utc'])
                        except Exception:
                            result['errors'].append({'source':source+' history','error':'Private history storage unavailable or invalid; live results retained.'})
                if auth_error:
                    result['errors'].append({'source':'Bluesky authenticated session','error':auth_error+'; public search attempted.'})
                result['social_discovery']=social_discovery
                result['research_groups'],result['research_headlines']=triage(result)
                groups=apply_event_review(consolidate_memory(merge_groups(result['research_groups'])))
                add_social_watch(groups,social_discovery)
                result['include_social_sample']=bool(use_sample)
                result['linked_social_batch']=social_batch if use_sample else None
                # Unmatched analyzed subjects remain researchable without requiring news coverage.
                if sample_subject and not any(match_social_batch(social_batch,lead) for items in groups.values() for lead in items):
                    groups['watch'].insert(0,dict(topic=sample_subject,aliases=[sample_subject],status='Imported social subject; sales and market timing unverified.',evidence={},rank_gain_7d=None,source_types=1,priority=1))
                social_leads=[lead for items in groups.values() for lead in items if use_sample and match_social_batch(social_batch,lead)]
                # Quarantined historical claims must not consume deep research slots.
                social_leads=[lead for lead in social_leads if not lead.get('event_review',{}).get('historical_matches')]
                public_leads=[lead for lead in groups['watch'] if lead.get('evidence',{}).get('Public social search')][:2]
                # Give public-only phrases bounded follow-up slots without claiming actual demand.
                result['trend_leads']=list({id(lead):lead for lead in social_leads+public_leads+groups['demand']+groups['supply']+groups['risk']}.values())[:20]
                if load_directory is not None:
                    try:
                        identify_stocks(result,rss,news_url,load_directory)
                    except Exception:
                        result['errors'].append({'source':'Stock identification','error':'SEC directory or issuer matching unavailable; no listing inferred.'})
                attach_market_timing(result,rss,news_url)
                attach_demand_acceleration(result,rss,news_url)
                if load_financials is not None and result.get('stock_directory_checked'):
                    attach_materiality(result,load_financials)
                for source in social_discovery:
                    for error in source.get('errors',[]):
                        result['errors'].append({'source':source.get('provider','Social')+': '+source['topic'],'error':error})
                if journal_enabled:
                    try:
                        scope=journal.scope_key(chosen,'v64-rss100-dedup '+effective_keyword)
                        item=journal.snapshot(result,scope,result.get('news_coverage_ok',False))
                        day=now.date()
                        records=st.session_state.get('v63_journal',[])
                        if history_path and 'scan-aggregate' in history_sources:
                            try:
                                for saved in journal.disk_record(history_path,item,day):
                                    records=journal.record(records,saved,day)
                            except Exception:
                                result['errors'].append({'source':'Scan journal disk','error':'Private history unavailable; session and backup still work.'})
                        records=journal.record(records,item,day)
                        st.session_state['v63_journal']=records
                        result['scan_history']=journal.summary(records,item,day)
                    except (ValueError,TypeError,KeyError,OverflowError):
                        result['errors'].append({'source':'Scan journal','error':'Invalid aggregate snapshot; scan retained.'})
                st.session_state.auto_scan=result
        except ValueError as e:
            st.error(str(e))
    result=st.session_state.get('auto_scan')
    social_batch=(result or {}).get('linked_social_batch') if (result or {}).get('include_social_sample') else None
    social_candidate=social_first_candidate(social_batch,datetime.now(timezone.utc).date()-timedelta(days=1),
                                            (result or {}).get('research_groups',{}))
    if social_candidate:
        st.subheader('Social-first watchlist')
        st.write(social_candidate['topic']+' — '+social_candidate['status'])
        st.caption('Reported purchase trend: '+social_candidate['social_status'])
        st.caption('Matched scanner lead: '+('yes' if social_candidate['news_match'] else 'not found')+' · Market timing: '+social_candidate['market_timing'])
        if social_candidate['weekly']:
            st.dataframe(social_candidate['weekly'],hide_index=True)
        st.caption(social_candidate['limitation'])
    if result:
        if not journal_enabled: result.pop('scan_history',None)
        result['social_first_candidate']=social_candidate
        attach_cross_source(result,social_batch)
        from cross_source_demand import combine
        for items in result.get('research_groups',{}).values():
            for lead in items:
                linked=match_social_batch(social_batch,lead)
                if linked:
                    lead['cross_source_demand']=combine(lead,linked)
        if result.get('social_discovery'):
            st.subheader('Public social discovery — research leads only')
            for item in result['social_discovery']:
                st.write(item['topic']+' — '+item['status'])
                st.caption(item.get('provider','Bluesky')+' · '+str(item['matched_posts'])+' unique recent sample hits · '+str(item['signals']))
                for error in item.get('errors',[]): st.warning(error)
                if item['candidate_topics']:
                    st.write('Unverified product phrases: '+', '.join(item['candidate_topics']))
                st.link_button('Inspect public search',item['url'])
        st.caption('Last scan: '+result['retrieved_utc'])
        st.write(f"{len(result['news'])} dated headline leads · {len(result['trends'])} trending topics · {len(result.get('apps',[]))} ranked apps · {len(result['errors'])} failed feeds")
        for error in result['errors']:
            st.warning(error['source']+': '+error['error'])
        st.subheader('V6.4 research radar')
        if journal_enabled and result.get('scan_history'):
            history=result['scan_history']
            st.write(f"Scan journal: {history['days_observed']} observed days; {history['complete_days']} uncapped, available days in this query scope.")
            st.caption(history['limitation'])
            if history['matched_topic_changes']:
                st.dataframe(history['matched_topic_changes'],hide_index=True)
            if not history['prior_7d_available']:
                st.caption('Comparable uncapped seven-day baseline not available yet.')
        st.caption('Prioritizes reported demand clues and supply constraints, not popularity. Headline claims are unverified; earliest observed reporting is not first disclosure or evidence of market pricing.')
        groups=result.get('research_groups',{})
        st.caption('Cross-source rating links the latest Social Intelligence sample only when its exact product, US geography and four complete weeks match the scan. Analyze dated comments in Social Intelligence, then return here. No missing evidence is scored as zero.')
        st.download_button('Download entire research summary',report(result),file_name='research_v6_4.json',mime='application/json',key='v6_report')
        st.caption('Personal research summary with source links, issuer candidates, event-review flags, private rank-history summaries and available financial scenarios. Excludes raw optional API data and social replies.')
        st.write(f"{len(groups.get('demand',[]))} demand clues · {len(groups.get('supply',[]))} supply constraints · {len(groups.get('risk',[]))} risks · {len(groups.get('watch',[]))} attention-only leads")
        sections={'Demand clues':'demand','Supply constraints':'supply','Negative / mixed signals':'risk','Attention-only watchlist':'watch'}
        section=st.selectbox('Research category',list(sections),key='v6_category')
        if not result.get('stock_directory_checked'):
            st.caption('Stock identification requires a valid SEC contact and successful directory retrieval.')
        leads=groups.get(sections[section],[])
        if not leads:
            st.info('No usable leads in this category; inspect categorized headlines below.')
        for index, lead in enumerate(leads):
            with st.expander(lead['topic']+' — '+str(lead['source_types'])+' feed types',expanded=index==0 and section!='Attention-only watchlist'):
                st.caption(lead['status'])
                review=lead.get('event_review',{})
                st.caption('Event-date check: '+review.get('status','Event date unverified'))
                for event in review.get('historical_matches',[]):
                    st.warning('Possible recycled event: original launch '+event['original_event_date']+'. New activity is not established.')
                    st.markdown('[Original event evidence]('+event['source']+') · [Corroboration]('+event['corroboration']+')')
                if len(lead.get('aliases',[]))>1:
                    st.caption('Related labels from shared evidence: '+', '.join(lead['aliases']))
                if lead.get('first_observed_headline_utc'):
                    st.caption('Earliest headline in this scan: '+lead['first_observed_headline_utc'])
                st.caption(lead.get('market_awareness','Market awareness not assessed.'))
                timing=lead.get('market_timing',{})
                st.write('Market timing: '+timing.get('status','Not checked; timing unknown'))
                for label,key in [('Earliest public headline found','earliest_public_report_utc'),('Earliest commercial clue found','earliest_commercial_report_utc'),('Earliest investor-related headline found','earliest_investor_coverage_utc')]:
                    if timing.get(key):
                        st.caption(label+': '+timing[key][:10])
                if timing.get('investor_coverage_age_days') is not None:
                    st.caption(str(timing['investor_coverage_age_days'])+' days since earliest investor-related headline found')
                for ev in timing.get('evidence',[]):
                    st.markdown('[Historical evidence]('+ev['url']+') — '+ev['published_utc'][:10]+' · '+ev['title'])
                acceleration=lead.get('demand_acceleration',{})
                st.write('Weekly demand evidence: '+acceleration.get('status','Not checked; acceleration unknown'))
                if acceleration.get('weeks'):
                    st.dataframe(acceleration['weeks'],hide_index=True)
                    rates=acceleration.get('growth_pct',[])
                    if rates:
                        st.caption('Week-to-week headline count changes: '+', '.join(f'{x:+.1f}%' for x in rates))
                if acceleration.get('limitation'):
                    st.caption(acceleration['limitation'])
                combined=lead.get('cross_source_demand',{})
                st.write('Cross-source demand: '+combined.get('status','Not linked'))
                if combined.get('score') is not None:
                    st.write('Evidence rating: '+str(combined['score'])+'/4')
                    st.caption('Social purchase-share trend: '+combined['social_status'])
                    st.dataframe(combined['social_weekly'],hide_index=True)
                if combined.get('limitation'):
                    st.caption(combined['limitation'])
                if lead['rank_gain_7d'] is not None:
                    st.write('App chart places gained in 7 days: '+str(lead['rank_gain_7d']))
                if 'stock_candidates' in lead:
                    st.write('Potential related US-listed issuers — ownership and direction of impact not verified')
                    if not lead.get('stock_candidates'):
                        st.caption('No supported issuer match; keep the research lead.')
                    for company in lead.get('stock_candidates',[]):
                        st.write(chr(36)+company['ticker']+' — '+company['name']+' ('+company['exchange']+')')
                        st.markdown('[SEC issuer filings]('+company['sec_url']+')')
                        assessment=company.get('materiality')
                        if assessment:
                            if assessment.get('error'):
                                st.caption(assessment['error'])
                            else:
                                base=assessment['baseline']
                                currency=base.get('currency','USD')
                                st.caption('Reported annual financials through '+base['period_end']+' · '+currency)
                                st.write(f"Revenue: {base['revenue']:,.0f} {currency}")
                                for label, key in [('Operating income','operating_income'),('Consolidated net income','net_income')]:
                                    if base[key] is not None:
                                        st.write(f"{label}: {base[key]:,.0f} {currency}")
                                if base['revenue_yoy_pct'] is not None:
                                    st.write(f"Reported annual revenue growth: {base['revenue_yoy_pct']:.2f}%")
                                st.markdown('[Annual filing]('+base['source']+')')
                                st.caption('Illustrative sensitivity only: assume product contributes 1%, 5% or 10% of company sales; product revenue grows 10%, 25% or 50%; incremental operating margin 20%. None is inferred from search or social data. Assumes no cannibalization or other changes.')
                                st.dataframe(assessment['scenarios'],hide_index=True)
                                st.caption('At hypothetical 25% product revenue growth, a 4% existing revenue share is needed to lift total revenue by 1%; a 20% share is needed for a 5% lift. Actual product revenue share and incremental margin remain unknown.')
                        for ev in company['evidence'][:5]:
                            st.markdown('[Match evidence]('+ev['url']+') — '+ev['reason'])
                    st.caption('Additional ownership headline search: '+lead.get('ownership_search','not requested'))
                for kind, evidence in lead['evidence'].items():
                    st.markdown('**'+kind+'**')
                    for ev in evidence[:5]:
                        st.write(ev['title'])
                        st.markdown('[Open evidence]('+ev['url']+')')
        st.subheader('Categorized headline evidence')
        headline_groups=result.get('research_headlines',{})
        if headline_groups:
            headline_kind=st.selectbox('Headline category',list(headline_groups),key='v6_headline_kind')
            for row in headline_groups[headline_kind]:
                with st.expander(row['title']):
                    st.caption(row['publisher']+' · '+row['published_utc']+' · '+', '.join(row['categories']))
                    st.link_button('Read source',row['url'])
                    st.caption('Check event date, independent corroboration, actual sales, company ownership and financial exposure. No ticker inferred.')
        with st.expander('All original headlines (including duplicates)'):
            for row in result['news']:
                st.write(row['title'])
                st.link_button('Open original headline',row['url'])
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
        for name, rows in result.get('optional_sources',{}).items():
            with st.expander(name):
                st.dataframe(rows,hide_index=True)
                if name.startswith('Keepa'):
                    st.caption('Top 50 positions in the configured category list, not unit sales or actual Amazon Movers & Shakers. Product identity is ASIN only. Historical tracking requires separate permission and configuration.')
                else:
                    st.caption('YouTube chart coverage is limited; cumulative views are not growth or sales. No persistent history.')
        if result.get('daily_history'):
            st.subheader('Historical rank movement')
            st.caption('First successful scan per UTC day, compared with exactly 7, 30 and 90 days earlier. Positive change means places gained. Missing data is not zero; no implied sales.')
            for source, history in result['daily_history'].items():
                with st.expander(source+' — '+str(history['days_observed'])+' observed days'):
                    st.caption('Daily baseline recorded '+history['observed'])
                    names={str(row['id']):row.get('name','') for row in result.get('apps',[])} if source=='apple-us-free' else {}
                    st.dataframe([dict(row,name=names.get(row['id'],'')) for row in history['rows']],hide_index=True)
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
