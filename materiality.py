"""Financial materiality sensitivity, not a forecast or recommendation."""
from math import isfinite
from financial_truth import filing_period, select_fact

def number(value):
    return type(value) in (int,float) and isfinite(value)

def annual_baseline(groups):
    if isinstance(groups,dict):
        try:
            return annual_baseline(groups['periods'])
        except ValueError:
            if groups.get('foreign_baseline'):
                return groups['foreign_baseline']
            raise
    group=next((g for g in groups if g.get('label')=='Latest annual'),None)
    if group is None:
        raise ValueError('Annual USD financial data unavailable.')
    facts=group.get('facts',[])
    revenue=next((r for r in facts if r.get('metric')=='Revenue'),None)
    if not revenue or not number(revenue.get('USD')) or revenue['USD']<=0:
        raise ValueError('Positive reported annual revenue unavailable.')
    if any(r.get('metric')=='Alternative revenue measure (see XBRL tag)' and r.get('USD')!=revenue['USD'] for r in facts):
        raise ValueError('Conflicting revenue measures; inspect annual filing.')
    baseline={'revenue':revenue['USD'],'period_end':revenue['period_end'],
              'start':revenue['start'],'source':revenue['source'],'operating_income':None,
              'net_income':None,'revenue_yoy_pct':None,'currency':'USD'}
    def same_period(row):
        return all(row.get(k)==revenue.get(k) for k in ('start','period_end','source'))
    for metric,key in [('Operating income','operating_income'),('Consolidated net income','net_income')]:
        row=next((r for r in facts if r.get('metric')==metric and same_period(r)),None)
        if row and number(row.get('USD')):
            baseline[key]=row['USD']
    prior=revenue.get('prior_year') or {}
    if number(prior.get('USD')) and prior['USD']>0:
        baseline['revenue_yoy_pct']=100*(revenue['USD']/prior['USD']-1)
    return baseline

def sensitivity(baseline, exposure_pct, growth_pct, incremental_margin_pct):
    rev=baseline.get('revenue')
    if not number(rev) or rev<=0:
        raise ValueError('Positive reported revenue required.')
    if not all(number(x) for x in (exposure_pct,growth_pct,incremental_margin_pct)):
        raise ValueError('Finite scenario inputs required.')
    if not 0<=exposure_pct<=100 or not -100<=growth_pct<=1000 or not -100<=incremental_margin_pct<=100:
        raise ValueError('Scenario outside supported ranges.')
    delta=rev*exposure_pct/100*growth_pct/100
    operating_delta=delta*incremental_margin_pct/100
    op=baseline.get('operating_income')
    currency=baseline.get('currency','USD')
    return {'currency':currency,'incremental_revenue_reported':delta,'incremental_operating_income_reported':operating_delta,'exposure_pct_assumed':exposure_pct,'product_revenue_growth_pct_assumed':growth_pct,
            'incremental_operating_margin_pct_assumed':incremental_margin_pct,
            'incremental_revenue_usd':delta if currency=='USD' else None,'company_revenue_change_pct':100*delta/rev,
            'incremental_operating_income_usd':operating_delta if currency=='USD' else None,
            'operating_income_change_pct':100*operating_delta/op if number(op) and op>0 else None}

def default_scenarios(baseline):
    return [sensitivity(baseline,share,growth,20) for share in (1,5,10) for growth in (10,25,50)]

def required_exposure(target_company_growth_pct, product_growth_pct):
    if not number(target_company_growth_pct) or not number(product_growth_pct) or product_growth_pct<=0 or target_company_growth_pct<0:
        return None
    return 100*target_company_growth_pct/product_growth_pct


def foreign_annual(sub,facts,cik):
    """Read the latest 20-F or 40-F IFRS annual filing in its reported currency.
    Refuse ambiguous currency or conflicting revenue tags; do not convert to USD.
    Financial facts must refer to the same annual period and filing."""
    periods=[filing_period(sub,form) for form in ('20-F','40-F')]
    end,acc=max(periods,key=lambda p:p[0] or '')
    if not end: return None
    ifrs=facts.get('facts',{}).get('ifrs-full',{})
    tags=('Revenue','RevenueFromContractsWithCustomers')
    currencies=set()
    for tag in tags:
        for unit in ifrs.get(tag,{}).get('units',{}):
            if len(unit)==3 and unit.isupper(): currencies.add(unit)
    candidates=[]
    for currency in sorted(currencies):
        # Reuse validated filing/period selection; synthetic USD key is local
        # to this selector only and is never returned as reported USD.
        mapped={tag:{'units':{'USD':value.get('units',{}).get(currency,[])}}
                for tag,value in ifrs.items()}
        rows=[select_fact(mapped,tag,cik,end,acc,'annual') for tag in tags]
        rows=[row for row in rows if row and row['USD']>0]
        if not rows: continue
        if len({(x['USD'],x['start'],x['source']) for x in rows})!=1: return None
        revenue=rows[0]
        base=dict(revenue=revenue['USD'],currency=currency,period_end=end,start=revenue['start'],
                  source=revenue['source'],operating_income=None,net_income=None,revenue_yoy_pct=None)
        for tag,key in [('ProfitLossFromOperatingActivities','operating_income'),('ProfitLoss','net_income')]:
            row=select_fact(mapped,tag,cik,end,acc,'annual')
            if row and (row['start'],row['source'])==(revenue['start'],revenue['source']):
                base[key]=row['USD']
        candidates.append(base)
    # Multiple reported currencies may be translations or separate measurements.
    return candidates[0] if len(candidates)==1 else None
