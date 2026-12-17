"""Conservative, explainable candidate discovery; not verified demand or investment advice."""
import re
import unicodedata

GENERIC = {'app','game','games','shopping','news','today','weather','music','video',
           'football','basketball','sports','amazon','apple','google','youtube',
           'new app','free app','top apps','best sellers','black friday'}

def tokens(text):
    return re.findall(r'[^\W_]+', unicodedata.normalize('NFKC',str(text)).casefold())

def phrase(text):
    return ' '.join(tokens(text))

def contains(text, term):
    return (' '+term+' ') in (' '+phrase(text)+' ')

def valid_term(term):
    parts=term.split()
    return 1<=len(parts)<=7 and len(term)>=5 and term not in GENERIC and any(c.isalpha() for c in term)

def discover(scan, limit=30):
    candidates={}
    news=scan.get('news',[])
    trends=scan.get('trends',[])
    apps=scan.get('apps',[])
    optional=scan.get('optional_sources',{})
    videos=optional.get('YouTube US popular videos',[])
    def add(label,kind,row):
        key=phrase(label)
        if not valid_term(key):
            return
        item=candidates.setdefault(key,{'topic':str(label).strip(),'evidence':{},'rank_gain_7d':None})
        evidence=item['evidence'].setdefault(kind,{})
        url=row.get('url','')
        if url.startswith('https://'):
            evidence.setdefault(url,{'url':url,'title':str(row.get('title') or row.get('name') or label),
                                     'publisher':str(row.get('publisher',''))})
    for row in trends:
        add(row.get('title',''),'Search attention',row)
    for row in apps:
        # App names often include a subtitle, which is not part of the brand.
        label=re.split(r'\s[:–—]\s|:\s',str(row.get('name','')),maxsplit=1)[0]
        add(label,'App ranking',row)
    # Only quoted phrases in news are candidate entities; unparsed headlines remain visible separately.
    for row in news:
        if not row.get('headline_keywords'):
            continue
        for label in re.findall(r'“([^”]{5,70})”|"([^"]{5,70})"',row.get('title','')):
            add(label[0] or label[1],'Demand-related headline',row)
    for key,item in candidates.items():
        for row in news:
            if contains(row.get('title',''),key):
                kind='Demand-related headline' if row.get('headline_keywords') else 'Other news'
                add(item['topic'],kind,row)
        for row in videos:
            if contains(row.get('title',''),key):
                add(item['topic'],'Video attention',row)
        for row in trends:
            if contains(row.get('title',''),key):
                add(item['topic'],'Search attention',row)
        for row in apps:
            label=re.split(r'\s[:–—]\s|:\s',str(row.get('name','')),maxsplit=1)[0]
            if phrase(label)==key:
                add(item['topic'],'App ranking',row)
                hist=scan.get('daily_history',{}).get('apple-us-free',{}).get('rows',[])
                match=next((h for h in hist if h.get('id')==row.get('id')),None)
                if match and type(match.get('gain_7d')) is int:
                    item['rank_gain_7d']=match['gain_7d']
    result=[]
    for item in candidates.values():
        evidence={k:list(v.values()) for k,v in item['evidence'].items() if v}
        groups=set('News' if 'news' in k.lower() or 'headline' in k.lower() else k for k in evidence)
        if not groups:
            continue
        gain=item['rank_gain_7d']
        # These are prioritization points, not a probability or investment score.
        score=3*len(groups)+(2 if 'Demand-related headline' in evidence else 0)+(2 if gain is not None and gain>=5 else 0)
        item.update(evidence=evidence,source_types=len(groups),priority=score,
                    status='Cross-feed lead; independence and identity unverified' if len(groups)>1 else 'Single-source lead')
        result.append(item)
    return sorted(result,key=lambda x:(-x['priority'],x['topic'].casefold()))[:limit]
