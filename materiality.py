"""Financial materiality sensitivity, not a forecast or recommendation."""
from math import isfinite

def number(value):
    return type(value) in (int,float) and isfinite(value)

def annual_baseline(groups):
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
              'net_income':None,'revenue_yoy_pct':None}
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
    return {'exposure_pct_assumed':exposure_pct,'product_revenue_growth_pct_assumed':growth_pct,
            'incremental_operating_margin_pct_assumed':incremental_margin_pct,
            'incremental_revenue_usd':delta,'company_revenue_change_pct':100*delta/rev,
            'incremental_operating_income_usd':operating_delta,
            'operating_income_change_pct':100*operating_delta/op if number(op) and op>0 else None}

def default_scenarios(baseline):
    return [sensitivity(baseline,share,growth,20) for share in (1,5,10) for growth in (10,25,50)]

def required_exposure(target_company_growth_pct, product_growth_pct):
    if not number(target_company_growth_pct) or not number(product_growth_pct) or product_growth_pct<=0 or target_company_growth_pct<0:
        return None
    return 100*target_company_growth_pct/product_growth_pct
