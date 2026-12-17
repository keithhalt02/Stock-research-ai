"""Cross-source evidence rating regression tests; entirely synthetic evidence."""
import json
import unittest
from datetime import date,timedelta
from cross_source_demand import combine,attach_cross_source
from research_quality import report

def fixture():
    start=date(2026,11,19)
    news=[]; social=[]
    for i in range(4):
        a=start+timedelta(days=i*7)
        b=a+timedelta(days=7)
        news.append(dict(start=a.isoformat(),end_exclusive=b.isoformat(),risk=0))
        social.append(dict(start=a.isoformat(),end=(b-timedelta(days=1)).isoformat(),
                           sample_size=100,purchase_pct=[5,8,14,25][i],negative_pct=1))
    lead=dict(topic='Squishy Dumplings',status='fixture',
              demand_acceleration=dict(status='Accelerating headline evidence',weeks=news),
              market_timing=dict(status='Investor coverage found'))
    batch=dict(subject='Squishy Dumplings',geography='US',url='https://example.com/source',
               sampling='Same selection method',summary=dict(weekly_purchase_signals=dict(
                   comparable_sampling=True,purchase=dict(status='Accelerating sample share'),weeks=social)))
    return lead,batch

class CrossSourceTests(unittest.TestCase):
    def test_both_sources_agree(self):
        lead,batch=fixture()
        r=combine(lead,batch)
        self.assertEqual(r['score'],4)
        self.assertEqual(r['market_timing'],'Investor coverage found')
    def test_missing_and_unrelated_do_not_score(self):
        lead,batch=fixture()
        self.assertIsNone(combine(lead)['score'])
        batch['subject']='Other toy'
        self.assertIsNone(combine(lead,batch)['score'])
    def test_date_and_geography_alignment(self):
        lead,batch=fixture()
        batch['geography']='UK'
        self.assertIsNone(combine(lead,batch)['score'])
        batch['geography']='US'
        batch['summary']['weekly_purchase_signals']['weeks'][0]['start']='2026-11-18'
        self.assertIsNone(combine(lead,batch)['score'])
    def test_small_or_unconfirmed_sample(self):
        lead,batch=fixture()
        w=batch['summary']['weekly_purchase_signals']
        w['comparable_sampling']=False
        self.assertIsNone(combine(lead,batch)['score'])
        w['comparable_sampling']=True
        w['weeks'][1]['sample_size']=29
        self.assertIsNone(combine(lead,batch)['score'])
    def test_conflict_not_positive(self):
        lead,batch=fixture()
        lead['demand_acceleration']['status']='Declining'
        self.assertEqual(combine(lead,batch)['score'],0)
        lead['demand_acceleration']['status']='Accelerating headline evidence'
        lead['demand_acceleration']['weeks'][-1]['risk']=1
        self.assertEqual(combine(lead,batch)['score'],0)
    def test_social_priority_and_incomplete_headline(self):
        lead,batch=fixture()
        lead['demand_acceleration']['status']='Flat or mixed'
        self.assertEqual(combine(lead,batch)['score'],3)
        lead['demand_acceleration']['status']='Incomplete or capped feed; acceleration unknown'
        self.assertIsNone(combine(lead,batch)['score'])
    def test_export_and_refresh_no_raw_comments(self):
        lead,batch=fixture()
        batch['raw_comments']=['PRIVATE COMMENT']
        result={'research_groups':{'demand':[lead]}}
        attach_cross_source(result,batch)
        raw=report(result)
        self.assertNotIn('PRIVATE COMMENT',raw)
        self.assertNotIn(batch['url'],raw)
        self.assertEqual(json.loads(raw)['groups']['demand'][0]['cross_source_demand']['score'],4)
        attach_cross_source(result,None)
        self.assertIsNone(lead['cross_source_demand']['score'])

if __name__=='__main__':
    unittest.main()
