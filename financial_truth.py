"""Deterministic, period-matched SEC XBRL calculations; no AI or paid API."""
from datetime import date
from math import isfinite

FLOW_TAGS = {
    'Revenue': ('Revenues','RevenueFromContractWithCustomerExcludingAssessedTax','SalesRevenueNet'),
    'Net sales of goods (separate reported measure)': ('SalesRevenueGoodsNet',),
    'Operating income': ('OperatingIncomeLoss',),
    'Consolidated net income': ('ProfitLoss',),
    'Net income attributable to parent': ('NetIncomeLoss',),
    'Operating cash flow': ('NetCashProvidedByUsedInOperatingActivities',),
    'Capital expenditure': ('PaymentsToAcquirePropertyPlantAndEquipment','PaymentsToAcquireProductiveAssets'),
    'Interest expense': ('InterestExpense','InterestAndDebtExpense','InterestExpenseNonOperating'),
}
POINT_TAGS = {
    'Cash and equivalents': ('CashAndCashEquivalentsAtCarryingValue',),
    'Cash including restricted cash (separate measure)': ('CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents',),
    'Total assets': ('Assets',),
    'Total liabilities': ('Liabilities',),
    'Long-term debt, current': ('LongTermDebtCurrent',),
    'Long-term debt, noncurrent': ('LongTermDebtNoncurrent',),
    'Short-term borrowings': ('ShortTermBorrowings',),
}

def days_between(a,b):
    try:
        return (date.fromisoformat(b)-date.fromisoformat(a)).days
    except (ValueError,TypeError):
        return None

def source(cik,acc):
    return f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace("-","")}/{acc}-index.htm'

def select_fact(gaap,tag,cik,end,accessions,kind):
    """Only take facts from the selected filing(s); no invented or ambiguous values."""
    rows=[]
    for x in gaap.get(tag,{}).get('units',{}).get('USD',[]):
        if x.get('accn') not in accessions or x.get('end')!=end:
            continue
        val=x.get('val')
        if isinstance(val,bool) or not isinstance(val,(int,float)) or not isfinite(val):
            continue
        start=x.get('start','')
        duration=days_between(start,end)
        if kind=='balance':
            if start: continue
        elif kind=='quarter':
            if duration is None or not 70<=duration<=110: continue
        elif kind=='ytd':
            if duration is None or not 150<=duration<=310: continue
        elif kind=='annual':
            if duration is None or not 330<=duration<=400: continue
        else:
            continue
        rows.append(x)
    if not rows: return None
    # A filing amendment can omit financial statements. Prefer its facts only if present.
    latest=max(x.get('filed','') for x in rows)
    rows=[x for x in rows if x.get('filed','')==latest]
    if len({(x.get('start',''),x['val']) for x in rows})!=1:
        return None
    x=rows[0]
    return {'period_end':end,'start':x.get('start',''),'USD':x['val'],'tag':tag,
            'filed':x.get('filed',''),'source':source(cik,x['accn'])}

def filing_period(sub,form):
    recent=sub.get('filings',{}).get('recent',{})
    found=[]
    for f,end,acc in zip(recent.get('form',[]),recent.get('reportDate',[]),recent.get('accessionNumber',[])):
        if f in (form,form+'/A') and end and acc and days_between(end,end)==0:
            found.append((end,acc))
    if not found: return None,set()
    end=max(x[0] for x in found)
    return end,{acc for d,acc in found if d==end}

def prior_end(gaap,tag,current,accessions,kind):
    """Find a comparable prior-year period in the same filing, never a different quarter."""
    candidates=set()
    for x in gaap.get(tag,{}).get('units',{}).get('USD',[]):
        if x.get('accn') not in accessions: continue
        end=x.get('end','')
        diff=days_between(end,current['period_end'])
        if diff is not None and 358<=diff<=373:
            candidates.add(end)
    if len(candidates)!=1: return None
    return next(iter(candidates))

def period_facts(gaap,cik,end,accessions,kind):
    tags=POINT_TAGS if kind=='balance' else FLOW_TAGS
    out=[]
    for metric,options in tags.items():
        choices=[]
        for tag in options:
            now=select_fact(gaap,tag,cik,end,accessions,kind)
            if now is None: continue
            prior=None
            if kind!='balance':
                prev=prior_end(gaap,tag,now,accessions,kind)
                if prev:
                    prior=select_fact(gaap,tag,cik,prev,accessions,kind)
                    if prior:
                        start_gap=days_between(prior['start'],now['start'])
                        a=days_between(now['start'],now['period_end'])
                        b=days_between(prior['start'],prior['period_end'])
                        if start_gap is None or not 358<=start_gap<=373 or abs(a-b)>7:
                            prior=None
            choices.append((now,prior))
        if not choices: continue
        now,prior=choices[0]  # explicit tag precedence; do not switch definitions for growth
        out.append({'metric':metric,**now,'prior_year':prior} if prior else {'metric':metric,**now})
        if metric=='Revenue':
            for alternate,alternate_prior in choices[1:]:
                if alternate['USD']!=now['USD']:
                    label='Alternative revenue measure (see XBRL tag)'
                    out.append({'metric':label,**alternate,'prior_year':alternate_prior} if alternate_prior else {'metric':label,**alternate})
    return out

def calculate(rows):
    """Calculations use exactly matching dates and same filing; missing inputs stay missing."""
    by={r['metric']:r for r in rows}
    out=[]
    def pair(a,b):
        x,y=by.get(a),by.get(b)
        if not x or not y: return None
        if (x['start'],x['period_end'],x['source'])!=(y['start'],y['period_end'],y['source']): return None
        return x,y
    def ratio(name,a,b,scale,unit):
        p=pair(a,b)
        if p and p[1]['USD']>0:
            x,y=p
            out.append({'metric':name,'value':round(x['USD']/y['USD']*scale,4),'unit':unit,
                'formula':a+' / '+b+(' x 100' if scale==100 else ''),'source':x['source']})
    ratio('Consolidated net profit margin','Consolidated net income','Revenue',100,'%')
    ratio('Parent-attributable income / consolidated revenue','Net income attributable to parent','Revenue',100,'%')
    ratio('Operating margin','Operating income','Revenue',100,'%')
    ratio('Operating-income interest coverage (not covenant or debt-service coverage)','Operating income','Interest expense',1,'x')
    p=pair('Operating cash flow','Capital expenditure')
    if p and p[1]['USD']>=0:
        x,y=p
        out.append({'metric':'Simple free cash flow','value':x['USD']-y['USD'],'unit':'USD',
            'formula':'Operating cash flow - capital expenditure; excludes acquisitions and financing','source':x['source']})
    p=pair('Long-term debt, current','Long-term debt, noncurrent')
    if p and all(x['USD']>=0 for x in p):
        x,y=p
        out.append({'metric':'Long-term debt carrying amount including current portion (not total debt)','value':x['USD']+y['USD'],'unit':'USD',
            'formula':'Current portion + noncurrent carrying amount; may be net of issuance costs or discounts; excludes other borrowings','source':x['source']})
    for row in rows:
        prior=row.get('prior_year')
        if prior and prior['USD']>0:
            out.append({'metric':row['metric']+' YoY','value':round((row['USD']/prior['USD']-1)*100,4),'unit':'%',
                'formula':'(Current / comparable prior year - 1) x 100','source':row['source']})
    return out

def financial_periods(sub,facts,cik):
    gaap=facts.get('facts',{}).get('us-gaap',{})
    annual,annual_acc=filing_period(sub,'10-K')
    quarter,quarter_acc=filing_period(sub,'10-Q')
    groups=[]
    for label,end,acc,kind in [('Latest annual',annual,annual_acc,'annual'),
                              ('Latest reported quarter (10-Q)',quarter,quarter_acc,'quarter'),
                              ('Latest interim year to date (10-Q)',quarter,quarter_acc,'ytd')]:
        if not end: continue
        rows=period_facts(gaap,cik,end,acc,kind)
        if rows:
            groups.append({'label':label,'period_end':end,'facts':rows,'calculations':calculate(rows)})
    # Balance sheet is from newest reporting date, which can be annual or interim.
    end,acc=max([(annual or '',annual_acc),(quarter or '',quarter_acc)],key=lambda x:x[0])
    if end:
        rows=period_facts(gaap,cik,end,acc,'balance')
        if rows:
            groups.append({'label':'Latest reported balance sheet','period_end':end,'facts':rows,'calculations':calculate(rows)})
    return groups
