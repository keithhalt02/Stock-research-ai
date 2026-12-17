"""US exchange issuer candidates, not verified brand ownership or recommendations."""
import re
from trend_leads import phrase, contains
from headline_context import good_subject, clean_title

EXCHANGES={'nasdaq','nyse','nyse american','nyse arca','cboe','cboe bzx','iex'}
SUFFIXES={'inc','incorporated','corp','corporation','limited','ltd','llc','plc','co','company'}

def issuer_name(value):
    parts=phrase(value).split()
    while parts and parts[-1] in SUFFIXES:
        parts.pop()
    return ' '.join(parts)

def directory(payload):
    fields=payload.get('fields',[])
    required={'cik','name','ticker','exchange'}
    if not required.issubset(fields):
        raise ValueError('SEC exchange directory schema changed.')
    out=[]
    for values in payload.get('data',[]):
        if not isinstance(values,list) or len(values)!=len(fields):
            continue
        row=dict(zip(fields,values))
        ticker=str(row['ticker']).upper()
        cik=str(row['cik'])
        if (str(row['exchange']).casefold() not in EXCHANGES or
                not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,14}',ticker) or not cik.isdigit()):
            continue
        name=str(row['name']).strip()
        alias=issuer_name(name)
        if alias:
            out.append({'ticker':ticker,'name':name,'alias':alias,'exchange':row['exchange'],
                        'cik':cik,'sec_url':'https://www.sec.gov/edgar/browse/?CIK='+cik})
    if not out:
        raise ValueError('No usable exchange-listed issuers.')
    return out

def candidates(lead, apps, issuers, extra_news=()):
    topic=phrase(lead.get('topic',''))
    if not good_subject(lead.get('topic','')):
        return []
    by_name={}
    by_ticker={}
    for issuer in issuers:
        by_name.setdefault(issuer['alias'],[]).append(issuer)
        by_ticker.setdefault(issuer['ticker'],[]).append(issuer)
    found={}
    def add(issuer,reason,url):
        if not isinstance(url,str) or not url.startswith('https://'):
            return
        item=found.setdefault(issuer['ticker'],{k:v for k,v in issuer.items() if k!='alias'})
        item.setdefault('evidence',[])
        ev={'reason':reason,'url':url}
        if ev not in item['evidence']:
            item['evidence'].append(ev)
    for app in apps:
        name=re.split(r'\s[:–—]\s|:\s',str(app.get('name','')),maxsplit=1)[0]
        if phrase(name)!=topic:
            continue
        for issuer in by_name.get(issuer_name(app.get('developer','')),[]):
            add(issuer,'App developer name matches SEC issuer name; ownership not verified',app.get('url',''))
        # A distinctive multiword developer prefix can surface a candidate whose
        # legal issuer has an extra suffix (e.g. a holding-company name).
        developer=issuer_name(app.get('developer',''))
        if len(developer.split())>=2 and len(developer)>=9 and contains(topic,developer):
            matches=[issuer for issuer in issuers if issuer['alias'].startswith(developer+' ')]
            if len({issuer['cik'] for issuer in matches})==1:
                for issuer in matches:
                    add(issuer,'App name and developer share a distinctive prefix with one SEC issuer; parent relationship not verified',app.get('url',''))
    news=[]
    for kind, evidence in lead.get('evidence',{}).items():
        if 'news' in kind.lower() or 'headline' in kind.lower():
            news.extend(evidence)
    news.extend(extra_news)
    for row in news:
        title=clean_title(row.get('title',''),row.get('publisher',''))
        if not contains(title,topic):
            continue
        url=row.get('url',row.get('link',''))
        for ticker in set(re.findall(r'\$([A-Z][A-Z0-9.-]{0,14})\b|(?:NYSE|NASDAQ|AMEX)\s*:\s*([A-Z][A-Z0-9.-]{0,14})\b',title)):
            symbol=next((s for s in ticker if s),'')
            for issuer in by_ticker.get(symbol,[]):
                if issuer['alias']==topic or contains(title,issuer['alias']) and re.search(r'\b(?:owned by|made by|manufacturer|maker of|sells|sales)\b',title,re.I):
                    add(issuer,'Explicit ticker and named commercial context; relationship unverified',url)
        # Require an explicit connection, not two words co-occurring in a headline.
        normalized=phrase(title)
        for alias, records in by_name.items():
            if alias==topic or not contains(title,alias):
                continue
            t=re.escape(topic)
            n=re.escape(alias)
            direct = (
                rf"\b{t} (?:is |are )?(?:owned|manufactured|made|sold|distributed) by {n}\b",
                rf"\b{n} (?:owns|manufactures|makes|sells|distributes|acquired) (?:the )?{t}\b",
                rf"\b{n} sales (?:jump\w*|surge\w*|rise\w*|rose|soar\w*) (?:\d+ )?(?:as|because of|driven by) (?:viral )?{t}\b",
            )
            if any(re.search(p,normalized) for p in direct):
                for issuer in records:
                    add(issuer,'Explicit commercial relationship or sales attribution in headline; independent verification required',url)
    for issuer in by_name.get(issuer_name(topic),[]):
        for kind, evidence in lead.get('evidence',{}).items():
            if evidence:
                add(issuer,'Topic matches issuer name; financial exposure unverified',evidence[0].get('url',''))
    return sorted(found.values(),key=lambda x:(-len(x['evidence']),x['ticker']))[:8]
