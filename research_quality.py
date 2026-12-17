"""V6 research triage. Headline claims and chart changes are not verified sales."""
import re
import json
from datetime import datetime, timezone
from trend_leads import discover, phrase, valid_term, contains
from headline_context import clean_title, good_subject, subjects, NO_DEMAND, QUANTIFIED, DEMAND, POLITICAL_SPORT, FORECAST

NEG = re.compile(r'\b(recall(?:s|ed)?|recalled|sales (?:fall|fell|drop|decline|slump)|demand (?:falls|fell|drops|declines|slumps)|refunds|product returns|discontinued)\b', re.I)
POS = re.compile(r'\b(sold out|sells out|selling out|out of stock|stockouts?|surging demand|demand (?:surges?|soars?|jumps?|rises?|spikes?)|sales (?:surge[sd]?|soar[sd]?|jump[sed]*|rise[sn]?|spike[sd]?)|record sales|repeat purchases)\b', re.I)
SUPPLY = re.compile(r'\b(shortages?|supply crunch|supply constraints?|back in stock|restock(?:s|ed|ing)?)\b', re.I)
NONMARKET = re.compile(r'\b(donation(?:s)?|charity|food bank|toys for tots|blood drive|fundraiser|volunteers?|tickets? to donate)\b', re.I)
CONTEXT = re.compile(r'\b(election results|beauty pageant|celebrity photos|match score|match highlights|live score|soccer match|football match|delivery driver|political rally)\b', re.I)
UNCERTAIN = re.compile(r"\b(?:not|never|no longer|no evidence of|denies|false|rumou?r|could|might|may|forecast|expected to|fear of|fears of|risk of)\b", re.I)
# Only accept a short explicit phrase before a shortage/recall; do not invent brands.
SUBJECT = re.compile(r"([A-Za-z0-9][A-Za-z0-9&.'-]*(?:\s+[A-Za-z0-9][A-Za-z0-9&.'-]*){0,3})\s+(?:shortages?|recalls?|sold out|sells out|sales surge|demand surges?)\b", re.I)
STOP = {'a','an','the','of','for','in','on','as','and','after','amid','with','why','how','new','global','us','is','are','has','have','faces','facing','warns','about','over','to'}

def classify(title):
    title=clean_title(title)
    if NONMARKET.search(title) or CONTEXT.search(title):
        return 'non-market context'
    if NEG.search(title) and not re.search(r"\b(?:denies|no evidence of|not recalled|no recall)\b",title,re.I):
        return 'negative / risk'
    if NO_DEMAND.search(title):
        return 'attention / unconfirmed'
    if FORECAST.search(title) and not re.search(r"\bin high demand\b",title,re.I):
        # A forecast is not observed demand. Preserve independently reported sellouts.
        if not re.search(r"\bsold out so fast\b",title,re.I):
            return 'attention / unconfirmed'
    if DEMAND.search(title) or QUANTIFIED.search(title):
        return 'demand clue'
    if SUPPLY.search(title):
        return 'supply constraint'
    if POLITICAL_SPORT.search(title):
        return 'non-market context'
    return 'attention / unconfirmed'

def subject(title):
    return next(iter(subjects(title)), '')

def unique_news(rows):
    kept = []
    seen_urls = set()
    seen_words = []
    for row in rows:
        url = row.get('url','')
        title = clean_title(row.get('title',''),row.get('publisher',''))
        words = set(phrase(title).split())
        if not words or not url.startswith('https://') or url in seen_urls:
            continue
        kind = classify(title)
        if any(kind == old_kind and len(words & old) / len(words | old) >= .82 for old_kind, old in seen_words):
            continue
        seen_urls.add(url)
        seen_words.append((kind, words))
        kept.append(row)
    return kept

def triage(scan):
    news = unique_news(scan.get('news',[]))
    raw = dict(scan, news=news)
    leads = discover(raw, limit=None)
    by_key = {phrase(lead['topic']):lead for lead in leads if good_subject(lead['topic']) and not POLITICAL_SPORT.search(lead['topic'])}
    # Recover explicit unquoted subjects missing from the old attention-led radar.
    for row in news:
        kind = classify(row.get('title',''))
        if kind not in ('demand clue','supply constraint','negative / risk'):
            continue
        for label in subjects(clean_title(row['title'],row.get('publisher',''))):
            lead = by_key.setdefault(phrase(label), dict(topic=label,evidence={},rank_gain_7d=None,source_types=1))
            bucket = lead['evidence'].setdefault('Demand-related headline',[])
            if not any(e['url']==row['url'] for e in bucket):
                bucket.append(dict(url=row['url'],title=row['title'],publisher=row.get('publisher','')))
    groups = {'demand':[], 'supply':[], 'risk':[], 'watch':[]}
    for key, lead in by_key.items():
        # Newly recovered subjects also need contrary and uncertain headline evidence.
        for row in news:
            if not contains(row['title'], key):
                continue
            if any(e['url']==row['url'] for items in lead['evidence'].values() for e in items):
                continue
            lead['evidence'].setdefault('Other news',[]).append(
                dict(url=row['url'],title=row['title'],publisher=row.get('publisher','')))
        rows = unique_news([e for k, ev in lead['evidence'].items()
                            if 'headline' in k.lower() or 'news' in k.lower() for e in ev])
        kinds = {classify(row['title']) for row in rows}
        if kinds == {'non-market context'} and not any(k in lead['evidence'] for k in ('App ranking','Video attention')):
            continue
        source_types = len({'News' if 'news' in k.lower() or 'headline' in k.lower() else k for k,v in lead['evidence'].items() if v})
        lead['source_types'] = source_types
        gain = lead.get('rank_gain_7d')
        if 'negative / risk' in kinds:
            group, status = 'risk', 'Negative or mixed headline evidence; investigate separately.'
        elif any(classify(row['title']) == 'attention / unconfirmed' and
                 (NO_DEMAND.search(clean_title(row['title'])) or (UNCERTAIN.search(row['title']) and DEMAND.search(row['title'])))
                 for row in rows):
            group, status = 'watch', 'Uncertain or potentially conflicting headline evidence; verify before treating as demand.'
        elif 'demand clue' in kinds:
            group, status = 'demand', 'Reported commercial-demand clue; verify sales and event date.'
        elif 'supply constraint' in kinds:
            group, status = 'supply', 'Reported supply constraint; cause and beneficiaries unverified.'
        else:
            group = 'watch'
            status = ('App rank improvement; adoption clue only.' if isinstance(gain,int) and gain>=5
                      else 'Attention only; no supported demand acceleration.')
        # Rank by distinct evidence types and explicit clues, not popularity or headline count.
        dates=[]
        urls={row['url'] for row in rows}
        for item in news:
            if item['url'] not in urls:
                continue
            try:
                published=datetime.fromisoformat(item.get('published_utc','').replace('Z','+00:00'))
                if published.tzinfo is not None:
                    dates.append(published.astimezone(timezone.utc))
            except (ValueError, TypeError, AttributeError):
                pass
        earliest=min(dates).isoformat() if dates else None
        earnings=any(re.search(r'\b(earnings (?:call|release|report)|quarterly results|reported earnings|company guidance)\b',row['title'],re.I) for row in rows)
        awareness = ('Explicit earnings-related headline found; check original release date.' if earnings else
                     'Public reporting exists; earliest disclosure and market pricing not established.' if rows else
                     'Market awareness not assessed.')
        lead.update(group=group,status=status,market_awareness=awareness,first_observed_headline_utc=earliest,
                    priority=(4 if group=='demand' else 2 if group=='supply' else 0)
                    + min(lead.get('source_types',1),3)
                    + (2 if isinstance(gain,int) and gain>=5 else 0))
        groups[group].append(lead)
    for items in groups.values():
        items.sort(key=lambda lead:(-lead['priority'],lead['topic'].casefold()))
    # All original feed rows remain accessible, including unmatched and non-market items.
    headlines = {kind:[] for kind in ('demand clue','supply constraint','negative / risk','attention / unconfirmed','non-market context')}
    for row in news:
        headlines[classify(row['title'])].append(row)
    return groups, headlines


# Historical headlines are evidence of public reporting, not proof of market pricing.
INVESTOR_CONTEXT = re.compile(r'\b(?:earnings|quarterly results|investor day|investor presentation|analyst[s]?|company guidance|financial results|revenue (?:growth|surges?|jumps?|soars?|rises?|climbs?)|comparable sales)\b', re.I)

def timing_assessment(lead, rows, now, company_names=(), failed=False):
    """Separate discovery, publication and investor coverage; never infer an unseen event."""
    def day(value):
        try:
            dt = datetime.fromisoformat(str(value).replace('Z','+00:00'))
            return dt.astimezone(timezone.utc) if dt.tzinfo else None
        except (ValueError, TypeError):
            return None
    def matches(text, term):
        # Match whole words; tolerate a simple plural on the final word.
        tokens = re.findall(r'[a-z0-9]+', str(term).lower())
        if not tokens:
            return False
        last = tokens[-1]
        stem = last[:-1] if len(last)>3 and last.endswith('s') else last
        return bool(re.search(r'\b'+r'\W+'.join([re.escape(t) for t in tokens[:-1]]+[re.escape(stem)+'s?'])+r'\b', text.lower()))
    names = [re.sub(r'(?:[,\s]+(?:incorporated|inc|corporation|corp|limited|ltd|plc)\.?)+
    """Personal scan summary only. Exclude secrets, raw comments and optional API payloads."""
    groups = {}
    for name, leads in result.get('research_groups',{}).items():
        groups[name] = []
        for lead in leads:
            evidence = {k:[{f:e.get(f,'') for f in ('title','url','publisher')} for e in rows]
                        for k, rows in lead.get('evidence',{}).items()
                        if k in ('Demand-related headline','Other news','Search attention','App ranking')}
            groups[name].append(dict(topic=lead['topic'],status=lead['status'],
                 rank_gain_7d=lead.get('rank_gain_7d'),evidence=evidence,market_awareness=lead.get('market_awareness','Market awareness not assessed.'),first_observed_headline_utc=lead.get('first_observed_headline_utc'),
                 market_timing=lead.get('market_timing',{'status':'Not checked; timing unknown'}),
                 stock_candidates=lead.get('stock_candidates',[]),
                 ownership_search=lead.get('ownership_search','not requested')))
    return json.dumps(dict(version='V6.1 research triage',retrieved_utc=result.get('retrieved_utc'),
        limitations='Personal research only. Headline claims and ranks are not verified sales; company matches and financial exposure are unverified. Earliest observed headline is not first disclosure or price reaction. Market pricing and actual demand acceleration remain unverified. Commercial redistribution rights not established.',
        groups=groups,headline_counts={k:len(v) for k,v in result.get('research_headlines',{}).items()},
        headlines={k:[{f:row.get(f,'') for f in ('title','url','publisher','published_utc')} for row in rows] for k,rows in result.get('research_headlines',{}).items()},
        errors=result.get('errors',[])),ensure_ascii=False,indent=2,default=str)
, '', str(n), flags=re.I).strip() for n in company_names]
    names = [n for n in names if len(n)>2]
    observed = day(lead.get('first_observed_headline_utc'))
    cutoff = day(now)
    evidence = []
    seen=set()
    for row in rows:
        dt = day(row.get('published_utc'))
        title = clean_title(row.get('title',''),row.get('publisher',''))
        url = row.get('url','')
        if not dt or not cutoff or not 0 <= (cutoff-dt).total_seconds() <= 365*86400 or not url.startswith('https://') or url in seen or not matches(title,lead['topic']):
            continue
        seen.add(url)
        investor = bool(INVESTOR_CONTEXT.search(title) and any(matches(title,n) for n in names))
        commercial = classify(title) in ('demand clue','supply constraint')
        evidence.append((dt,dict(title=title,url=url,published_utc=dt.isoformat(),investor_coverage=investor,commercial_clue=commercial)))
    evidence.sort(key=lambda x:x[0])
    investor = next((x for x in evidence if x[1]['investor_coverage']),None)
    commercial = next((x for x in evidence if x[1]['commercial_clue']),None)
    if investor:
        status='Investor coverage found'
    elif commercial and observed and (observed-commercial[0]).days >= 30:
        status='Previously reported demand; investor awareness unknown'
    elif failed:
        status='Historical search incomplete; timing unknown'
    else:
        status='No investor coverage found in bounded search; timing unverified'
    return dict(status=status,scan_utc=now,earliest_public_report_utc=evidence[0][0].isoformat() if evidence else None,
                earliest_commercial_report_utc=commercial[0].isoformat() if commercial else None,
                earliest_investor_coverage_utc=investor[0].isoformat() if investor else None,
                investor_coverage_age_days=(cutoff.date()-investor[0].date()).days if investor and cutoff else None,
                search_incomplete=bool(failed), evidence=[x[1] for x in evidence[:5]]+
                ([investor[1]] if investor and investor not in evidence[:5] else []),
                limitation='Headline-level public coverage only; not first disclosure, verified sales, acceleration or proof of pricing. Search coverage is incomplete by nature.')


def report(result):
    """Personal scan summary only. Exclude secrets, raw comments and optional API payloads."""
    groups = {}
    for name, leads in result.get('research_groups',{}).items():
        groups[name] = []
        for lead in leads:
            evidence = {k:[{f:e.get(f,'') for f in ('title','url','publisher')} for e in rows]
                        for k, rows in lead.get('evidence',{}).items()
                        if k in ('Demand-related headline','Other news','Search attention','App ranking')}
            groups[name].append(dict(topic=lead['topic'],status=lead['status'],
                 rank_gain_7d=lead.get('rank_gain_7d'),evidence=evidence,market_awareness=lead.get('market_awareness','Market awareness not assessed.'),first_observed_headline_utc=lead.get('first_observed_headline_utc'),
                 stock_candidates=lead.get('stock_candidates',[]),
                 ownership_search=lead.get('ownership_search','not requested')))
    return json.dumps(dict(version='V6.1 research triage',retrieved_utc=result.get('retrieved_utc'),
        limitations='Personal research only. Headline claims and ranks are not verified sales; company matches and financial exposure are unverified. Earliest observed headline is not first disclosure or price reaction. Market pricing and actual demand acceleration remain unverified. Commercial redistribution rights not established.',
        groups=groups,headline_counts={k:len(v) for k,v in result.get('research_headlines',{}).items()},
        headlines={k:[{f:row.get(f,'') for f in ('title','url','publisher','published_utc')} for row in rows] for k,rows in result.get('research_headlines',{}).items()},
        errors=result.get('errors',[])),ensure_ascii=False,indent=2,default=str)
