"""Conservative SEC company-concept recovery for failed companyfacts payloads."""
from financial_truth import filing_period, FLOW_TAGS
from materiality import annual_baseline, foreign_annual
from financial_truth import financial_periods

def financial_loader(sub, facts, cik, load_concept):
    """No stale periods, no vendor estimates and no silent selection of conflicting tags."""
    payload={'periods':financial_periods(sub,facts,cik),'foreign_baseline':foreign_annual(sub,facts,cik)}
    try:
        annual_baseline(payload)
        return payload
    except ValueError as exc:
        if 'Conflicting' in str(exc):
            raise
    if facts.get('facts'):
        # The companyfacts response is complete enough to inspect. The concept API
        # is the same SEC dataset, not a way to bypass missing or ambiguous facts.
        raise ValueError('SEC facts received but latest annual revenue is missing or ambiguous; inspect the filing.')
    domestic=bool(filing_period(sub,'10-K')[0])
    foreign=bool(filing_period(sub,'20-F')[0] or filing_period(sub,'40-F')[0])
    if not domestic and not foreign:
        raise ValueError('No supported annual 10-K, 20-F or 40-F filing found.')
    if domestic:
        taxonomy='us-gaap'
        tags=FLOW_TAGS['Revenue']+('OperatingIncomeLoss','ProfitLoss')
    else:
        taxonomy='ifrs-full'
        tags=('Revenue','RevenueFromContractsWithCustomers','ProfitLossFromOperatingActivities','ProfitLoss')
    recovered={}
    failed=[]
    for tag in tags:
        try:
            item=load_concept(taxonomy,tag)
            if item.get('taxonomy')!=taxonomy or item.get('tag')!=tag or int(item.get('cik',-1))!=int(cik):
                raise ValueError('Mismatched concept')
            if not isinstance(item.get('units'),dict):
                raise ValueError('Missing units')
            recovered[tag]={'units':item['units']}
        except Exception as exc:
            # A 404 is an absent standard concept; all other failures leave
            # revenue coverage incomplete and cannot establish a baseline.
            if getattr(exc,'code',None)!=404 and tag in (FLOW_TAGS['Revenue'] if domestic else ('Revenue','RevenueFromContractsWithCustomers')):
                failed.append(tag)
    if failed:
        raise ValueError('SEC companyfacts unavailable; revenue concept recovery incomplete.')
    recovered_facts={'facts':{taxonomy:recovered}}
    payload={'periods':financial_periods(sub,recovered_facts,cik),
             'foreign_baseline':foreign_annual(sub,recovered_facts,cik)}
    try:
        annual_baseline(payload)
    except ValueError as exc:
        raise ValueError('SEC concept fallback: '+str(exc)) from None
    return payload
