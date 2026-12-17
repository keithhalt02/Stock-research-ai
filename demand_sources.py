"""Additional consumer-demand sources; no retail scraping or required paid key."""
import csv
import io
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus, urlencode, urlparse
from urllib.request import Request, urlopen

APPLE = 'https://rss.marketingtools.apple.com/api/v2/us/apps/top-free/50/apps.json'
LINKS = {
    'Amazon Movers & Shakers': 'https://www.amazon.com/gp/movers-and-shakers',
    'Amazon Best Sellers': 'https://www.amazon.com/Best-Sellers/zgbs',
    'Google Trends US': 'https://trends.google.com/trending?geo=US',
    'Apple US app charts': 'https://apps.apple.com/us/iphone/charts',
    'TikTok Creative Center': 'https://ads.tiktok.com/business/creativecenter/',
    'SEC EDGAR full-text search': 'https://www.sec.gov/edgar/search/',
}

def get_json(url):
    req = Request(url, headers={'User-Agent':'MarketIntelligence personal research preview/5.1','Accept':'application/json'})
    with urlopen(req, timeout=12) as response:
        raw = response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError('Response too large.')
    return json.loads(raw)

def apple_chart(fetch=get_json):
    feed=fetch(APPLE)['feed']
    rows=[]
    seen=set()
    for rank, item in enumerate(feed['results'][:50], 1):
        ident=str(item.get('id',''))
        if not ident.isdigit() or ident in seen:
            continue
        seen.add(ident)
        rows.append({'id':ident,'rank':rank,'name':str(item.get('name','')),
                     'developer':str(item.get('artistName','')),
                     'url':'https://apps.apple.com/us/app/id'+ident})
    if not rows:
        raise ValueError('No usable chart entries.')
    return rows

def rank_changes(previous, current):
    old={row['id']:row['rank'] for row in previous}
    return [dict(row,previous_rank=old.get(row['id']),
                 places_gained=old[row['id']]-row['rank'] if row['id'] in old else None)
            for row in current]

def youtube_chart(key, fetch=get_json):
    if not key.strip():
        raise ValueError('YouTube API key required.')
    url='https://www.googleapis.com/youtube/v3/videos?'+urlencode({
        'part':'snippet,statistics','chart':'mostPopular','regionCode':'US',
        'maxResults':25,'key':key.strip()})
    result=[]
    for item in fetch(url).get('items',[])[:25]:
        ident=str(item.get('id',''))
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}',ident):
            continue
        s=item.get('snippet',{})
        result.append({'title':s.get('title',''),'published':s.get('publishedAt',''),
                       'views':item.get('statistics',{}).get('viewCount'),
                       'url':'https://www.youtube.com/watch?v='+ident})
    return result

def retail_observations(raw):
    """Parse permissioned observations. Never fetch supplied URLs."""
    if len(raw)>500_000:
        raise ValueError('CSV exceeds 500 KB.')
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    required={'observed_at','product','retailer','location','status','url'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('Required columns: '+', '.join(sorted(required)))
    rows={}
    for i,row in enumerate(reader):
        if i>=2000:
            raise ValueError('Maximum 2,000 observations.')
        try:
            when=datetime.fromisoformat(row['observed_at'].replace('Z','+00:00'))
            if when.tzinfo is None or when>datetime.now(timezone.utc):
                continue
            product,retailer,location=(row[k].strip() for k in ('product','retailer','location'))
            status=row['status'].strip().lower()
            url=row['url'].strip()
            p=urlparse(url)
            if not all((product,retailer,location)) or status not in ('in stock','out of stock','unknown') or p.scheme!='https' or not p.hostname or p.username or p.password:
                continue
            key=(product.casefold(),retailer.casefold(),location.casefold(),when.isoformat())
            record={'product':product,'retailer':retailer,'location':location,
                    'observed_at':when.astimezone(timezone.utc).isoformat(),'status':status,'url':url}
            if key in rows and rows[key]['status']!=status:
                record['status']='unknown'
            rows[key]=record
        except (ValueError,TypeError,AttributeError):
            continue
    return sorted(rows.values(),key=lambda x:x['observed_at'],reverse=True)

def render(st):
    st.divider()
    st.header('Additional demand sources')
    st.caption('Direct charts, research links, and permissioned inventory observations. No source is proof of unit sales. No new paid subscription required.')
    st.subheader('US App Store rankings — automatic')
    if st.button('Fetch US top free apps',key='demand_apple'):
        try:
            rows=apple_chart()
            now=datetime.now(timezone.utc).isoformat()
            prior=st.session_state.get('demand_apple_latest')
            st.session_state.demand_apple_previous=prior
            st.session_state.demand_apple_latest={'rows':rows,'time':now}
        except Exception:
            st.warning('Apple feed unavailable; previous successful snapshot, if any, is retained.')
    latest=st.session_state.get('demand_apple_latest')
    if latest:
        prior=st.session_state.get('demand_apple_previous')
        st.caption('Retrieved '+latest['time']+(' · comparison: '+prior['time'] if prior else ' · no earlier snapshot yet'))
        st.dataframe(rank_changes(prior['rows'] if prior else [],latest['rows']),hide_index=True)
        st.caption('Rank changes compare successful fetches in this browser session, not a fixed daily interval. Missing prior rank means not observed; rank is not downloads or revenue.')
    st.subheader('Sales rankings and retail availability')
    for label,url in LINKS.items():
        st.link_button(label,url)
    term=st.text_input('Optional product for retailer and social research',key='demand_term',max_chars=120)
    if term.strip():
        q=quote_plus(term.strip())
        for label,url in {
            'Amazon product search':'https://www.amazon.com/s?k='+q,
            'Walmart product search':'https://www.walmart.com/search?q='+q,
            'Target product search':'https://www.target.com/s?searchTerm='+q,
            'Google Shopping':'https://www.google.com/search?tbm=shop&q='+q,
            'TikTok search':'https://www.tiktok.com/search?q='+q,
            'YouTube search':'https://www.youtube.com/results?search_query='+q,
            'Recent shortage / restock news':'https://news.google.com/search?q='+quote_plus(term.strip()+' ("sold out" OR "back in stock" OR "shortage") when:7d'),
        }.items():
            st.link_button(label,url)
    st.caption('Amazon and retailer links are manual research only. Automated inventory and Amazon sales-rank feeds require authorized access.')
    st.subheader('Inventory observations — permitted CSV')
    st.download_button('Download empty CSV template', 'observed_at,product,retailer,location,status,url\n', 'inventory_template.csv', 'text/csv',key='demand_template')
    allowed=st.checkbox('I have permission or another valid basis to use this inventory data.',key='demand_inventory_permission')
    upload=st.file_uploader('Upload inventory observations',type=['csv'],key='demand_inventory')
    if allowed and upload is not None:
        try:
            rows=retail_observations(upload.getvalue())
            st.write(f'{len(rows)} valid, deduplicated observations')
            if rows:
                st.dataframe(rows,hide_index=True)
                counts={}
                for row in rows:
                    k=(row['product'].casefold(),row['status'])
                    counts[k]=counts.get(k,0)+1
                st.dataframe([{'product':p,'status':s,'observations':n} for (p,s),n in sorted(counts.items())],hide_index=True)
            st.caption('Counts are observations, not unique purchases or market-wide availability. Location and timestamp matter; a shortage may reflect supply rather than demand.')
        except ValueError as e:
            st.warning(str(e))
    st.subheader('YouTube popular videos — optional official API')
    st.caption('Requires your own YouTube Data API key and available quota. Popular videos are attention signals, not sales. No general TikTok or YouTube comment scraping.')
    key=st.text_input('YouTube API key (optional)',type='password',key='demand_youtube_key')
    if st.button('Fetch popular US videos',disabled=not key.strip(),key='demand_youtube'):
        try:
            rows=youtube_chart(key)
            st.session_state.demand_youtube_result={'rows':rows,'time':datetime.now(timezone.utc).isoformat()}
        except Exception:
            st.warning('YouTube API unavailable or quota/key invalid. No data inferred.')
            st.session_state.pop('demand_youtube_result',None)
    if st.session_state.get('demand_youtube_result'):
        result=st.session_state.demand_youtube_result
        st.caption('Retrieved '+result['time']+' · views are cumulative, not growth.')
        st.dataframe(result['rows'],hide_index=True)
        if st.button('Clear YouTube results',key='demand_youtube_clear'):
            st.session_state.pop('demand_youtube_result',None)
            st.rerun()
    st.warning('Personal research preview. Review each source’s terms, retention rules, commercial rights and attribution before a public or paid deployment.')
