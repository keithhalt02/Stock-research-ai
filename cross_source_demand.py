"""Cross-source research priority, not a probability, sales estimate or investment score."""
from datetime import date,timedelta
from urllib.parse import urlparse
from trend_leads import phrase

LIMITATION = ('Experimental evidence rating: 0–4 measures agreement of observed signals, not probability '
              'of sales growth or investment returns. News and comments may reflect the same viral event; '
              'source independence, product identity, sampling and actual purchases are not verified.')

def combine(lead, batch=None):
    news=lead.get('demand_acceleration') or {}
    ns=news.get('status','Not checked')
    result=dict(status='Social evidence not linked',score=None,max_score=4,
                headline_status=ns,social_status='Not linked',
                market_timing=(lead.get('market_timing') or {}).get('status','Unknown'),
                limitation=LIMITATION)
    if not batch or not phrase(batch.get('subject','')) or phrase(batch.get('subject',''))!=phrase(lead.get('topic','')):
        return result
    social=(batch.get('summary') or {}).get('weekly_purchase_signals') or {}
    purchase=(social.get('purchase') or {}).get('status','Not checked')
    result['social_status']=purchase
    # Current automatic discovery is US-targeted; require explicit US sample metadata.
    if phrase(batch.get('geography','')) not in {'us','usa','u s','u s a','united states','united states of america'}:
        result['status']='Geography not aligned: US sample required'
        return result
    try:
        source=urlparse(batch.get('url',''))
        if source.scheme not in ('http','https') or not source.hostname or source.username or source.password or not str(batch.get('sampling','')).strip():
            raise ValueError()
    except (ValueError,TypeError,AttributeError):
        result['status']='Social source or sampling notes missing'
        return result
    nw=news.get('weeks') or []
    sw=social.get('weeks') or []
    try:
        if len(nw)!=4 or len(sw)!=4 or any(
            date.fromisoformat(n['start'])!=date.fromisoformat(s['start']) or
            date.fromisoformat(n['end_exclusive'])!=date.fromisoformat(s['end'])+timedelta(days=1)
            for n,s in zip(nw,sw)):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        result['status']='Four-week windows not aligned or incomplete'
        return result
    if not social.get('comparable_sampling') or any(w.get('sample_size',0)<30 for w in sw):
        result['status']='Social sample insufficient or not comparable'
        return result
    if ns not in {'Accelerating headline evidence','Acceleration clue; limited publisher diversity',
                  'Acceleration clue; conflicting risk evidence','Declining','Growing but slowing',
                  'Growing; acceleration not established','Flat or mixed'}:
        result['status']='Headline baseline insufficient or incomplete'
        return result
    if purchase not in {'Accelerating sample share','Declining sample share','Growing but slowing sample share',
                        'Growing sample share; acceleration not established','Flat or mixed sample share'}:
        result['status']='Social trend unverified'
        return result
    news_up=ns=='Accelerating headline evidence'
    social_up=purchase=='Accelerating sample share'
    news_down=ns=='Declining'
    social_down=purchase=='Declining sample share'
    # No positive corroboration when the latest week has explicit headline risks,
    # or when the negative-comment share is rising meaningfully.
    negative_rise=(sw[-1].get('negative_pct') or 0)-(sw[-2].get('negative_pct') or 0)
    risk=bool(nw[-1].get('risk')) or negative_rise>=2 or ns=='Acceleration clue; conflicting risk evidence'
    if risk or news_down and social_up or social_down and (news_up or ns.startswith('Acceleration clue')):
        status,score='Conflicting or adverse evidence; review',0
    elif news_up and social_up:
        status,score='Both sources show acceleration',4
    elif social_up:
        status,score='Social acceleration; news not corroborating',3
    elif news_up:
        status,score='Headline acceleration; social not corroborating',2
    elif news_down and social_down:
        status,score='Both sources show decline',0
    else:
        status,score='Acceleration not established',1
    result.update(status=status,score=score,period_start=nw[0]['start'],
                  period_end_exclusive=nw[-1]['end_exclusive'],
                  social_weekly=[{k:w.get(k) for k in ('start','end','sample_size','purchase_pct','repeat_pct','intent_pct','negative_pct')} for w in sw],
                  negative_share_change_pp=round(negative_rise,2))
    return result

def attach_cross_source(result, batch=None):
    for items in result.get('research_groups',{}).values():
        for lead in items:
            lead['cross_source_demand']=combine(lead,batch)


def social_first_candidate(batch, as_of, groups=None):
    """Surface the latest social sample even when it has no matching news lead."""
    if not batch or not phrase(batch.get('subject','')):
        return None
    weekly=(batch.get('summary') or {}).get('weekly_purchase_signals') or {}
    weeks=weekly.get('weeks') or []
    trend=(weekly.get('purchase') or {}).get('status','Not checked')
    subject=str(batch['subject']).strip()
    matched=next((lead for items in (groups or {}).values() for lead in items
                  if phrase(lead.get('topic',''))==phrase(subject)),None)
    out=dict(topic=subject,status='Needs validation',social_status=trend,
             news_match=matched is not None,headline_status=(matched or {}).get('demand_acceleration',{}).get('status','Not checked'),
             market_timing=(matched or {}).get('market_timing',{}).get('status','Unknown; historical coverage not established'),
             score=None,weekly=[],limitation='Social-first research candidate only. Missing news does not establish novelty, investor unawareness, product ownership or verified sales. Latest imported sample only; not automated social discovery.')
    if phrase(batch.get('geography','')) not in {'us','usa','u s','u s a','united states','united states of america'}:
        out['status']='Needs explicit US geography'
        return out
    try:
        url=urlparse(batch.get('url',''))
        if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or not str(batch.get('sampling','')).strip():
            raise ValueError()
    except (ValueError,TypeError,AttributeError):
        out['status']='Needs source and sampling documentation'
        return out
    try:
        if len(weeks)!=4 or any(
            date.fromisoformat(w['end'])!=as_of-timedelta(days=7*(3-i)) or
            date.fromisoformat(w['start'])!=as_of-timedelta(days=7*(3-i)+6)
            for i,w in enumerate(weeks)):
            raise ValueError()
    except (ValueError,TypeError,KeyError):
        out['status']='Needs four recent complete weeks'
        return out
    out['weekly']=[{k:w.get(k) for k in ('start','end','sample_size','purchase_pct','repeat_pct','intent_pct','negative_pct')} for w in weeks]
    if not weekly.get('comparable_sampling') or any(w.get('sample_size',0)<30 for w in weeks):
        out['status']='Insufficient or incomparable samples'
    elif trend!='Accelerating sample share':
        out['status']='Social acceleration not established'
    elif any(w.get('negative_pct') is None for w in weeks) or weeks[-1]['negative_pct']-weeks[-2]['negative_pct']>=2:
        out['status']='Social acceleration with possible adverse evidence; review'
    else:
        out['status']='Social-first candidate; investigate' if not matched else 'Social acceleration candidate; see matched radar lead'
    return out
