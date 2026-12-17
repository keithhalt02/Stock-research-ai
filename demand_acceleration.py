"""Comparable weekly evidence velocity, not estimated sales or investment returns."""
from datetime import datetime, timedelta, timezone
from research_quality import classify, unique_news
from trend_leads import contains, phrase

LIMITATION = ('Counts are deduplicated matching headlines returned by a bounded search, not '
              'consumer purchases, market share or complete news volumes. Publication date is not event date. '
              'Search coverage, seasonality and reporting intensity can change.')

def windows(now):
    end = now.astimezone(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    return [(end-timedelta(days=7*i),end-timedelta(days=7*(i-1))) for i in (4,3,2,1)]

def growth_pattern(values):
    """Four equal, comparable observations; refuse zero or tiny denominators."""
    if len(values)!=4 or any(type(x) is not int or x<0 for x in values):
        return dict(status='Insufficient comparable history', growth_pct=[])
    if min(values[:3])<3:
        return dict(status='Insufficient baseline',growth_pct=[])
    rates=[100*(b-a)/a for a,b in zip(values,values[1:])]
    if all(r>0 for r in rates) and rates[1]-rates[0]>=10 and rates[2]-rates[1]>=10:
        status='Accelerating'
    elif rates[-1]<-10:
        status='Declining'
    elif rates[-1]>10 and rates[-1]<rates[-2]-10:
        status='Growing but slowing'
    elif all(r>0 for r in rates):
        status='Growing; acceleration not established'
    else:
        status='Flat or mixed'
    return dict(status=status,growth_pct=[round(r,1) for r in rates])

def assess_headlines(topic, batches, now):
    periods=windows(now)
    base=dict(status='Insufficient comparable history',metric='Reported demand headline count',
              weeks=[],growth_pct=[],limitation=LIMITATION)
    if len(batches)!=4:
        return base
    if any(b.get('failed') or b.get('truncated') for b in batches):
        base['status']='Incomplete or capped feed; acceleration unknown'
        return base
    valid=[]
    for batch,(start,end) in zip(batches,periods):
        for row in batch.get('rows',[]):
            try:
                dt=datetime.fromisoformat(row.get('published_utc','').replace('Z','+00:00'))
                if dt.tzinfo is None or not start<=dt<end:
                    continue
            except (TypeError,ValueError,AttributeError):
                continue
            if contains(row.get('title',''),phrase(topic)):
                valid.append((dt,row))
    # De-duplicate across windows, assigning repeated coverage to its first returned date.
    valid.sort(key=lambda x:x[0])
    rows=unique_news([row for _,row in valid])
    dated={row['url']:dt for dt,row in reversed(valid)}
    for start,end in periods:
        hits=[r for r in rows if start<=dated[r['url']]<end]
        demand=[r for r in hits if classify(r['title'])=='demand clue']
        supply=[r for r in hits if classify(r['title'])=='supply constraint']
        risk=[r for r in hits if classify(r['title'])=='negative / risk']
        base['weeks'].append(dict(start=start.date().isoformat(),end_exclusive=end.date().isoformat(),
                                  demand=len(demand),supply=len(supply),risk=len(risk),attention=len(hits)-len(demand)-len(supply)-len(risk),
                                  publishers=len({r.get('publisher','').strip().casefold() for r in demand if r.get('publisher','').strip()})))
    trend=growth_pattern([w['demand'] for w in base['weeks']])
    base.update(trend)
    if base['status']=='Accelerating':
        if base['weeks'][-1]['publishers']<2:
            base['status']='Acceleration clue; limited publisher diversity'
        elif base['weeks'][-1]['risk']:
            base['status']='Acceleration clue; conflicting risk evidence'
        else:
            base['status']='Accelerating headline evidence'
    return base
