"""End-to-end fixtures for historical scan timing; no real feeds or API calls."""
import json
import unittest
from auto_discovery import attach_market_timing
from research_quality import report

NOW = '2026-12-17T18:00:00+00:00'
def make_lead(topic, priority=10):
    return dict(topic=topic, priority=priority, status='Fixture demand',
                evidence={}, first_observed_headline_utc='2026-12-16T12:00:00+00:00',
                stock_candidates=[{'name':'Five Below, Inc.'}])

def make_result(leads):
    return dict(retrieved_utc=NOW, trend_leads=leads[:],
                research_groups={'demand':leads[:]}, news=[], errors=[])

class MarketTimingIntegrationTests(unittest.TestCase):
    def test_historical_feed_updates_rank_and_report(self):
        old=make_lead('Squishy Dumplings',20)
        other=make_lead('Other Toy',10)
        result=make_result([old,other])
        def rss(query):
            return ([{'title':'Five Below earnings and Squishy Dumplings',
                      'link':'https://example.com/investors',
                      'date':'Thu, 04 Jun 2026 12:00:00 GMT'}] if 'Squishy Dumplings' in query else []), 'fixture'
        attach_market_timing(result,rss,lambda q:q)
        self.assertEqual(old['market_timing']['status'],'Investor coverage found')
        self.assertEqual(old['market_timing']['investor_coverage_age_days'],196)
        self.assertEqual(result['research_groups']['demand'][0]['topic'],'Other Toy')
        exported=json.loads(report(result))
        self.assertEqual(exported['groups']['demand'][1]['market_timing']['status'],'Investor coverage found')
    def test_query_budget_and_unknown_leads(self):
        leads=[make_lead('Toy '+str(i)) for i in range(7)]
        result=make_result(leads)
        calls=[]
        def rss(query):
            calls.append(query)
            return [],'fixture'
        attach_market_timing(result,rss,lambda q:q)
        self.assertEqual(len(calls),10)
        self.assertTrue(all('when:365d' in q for q in calls))
        self.assertEqual(leads[-1]['market_timing']['status'],'Not checked; timing unknown')
    def test_failed_feed_does_not_imply_early_signal(self):
        lead=make_lead('Squishy Dumplings')
        result=make_result([lead])
        def rss(query):
            raise OSError('fixture feed unavailable')
        attach_market_timing(result,rss,lambda q:q)
        self.assertTrue(lead['market_timing']['search_incomplete'])
        self.assertEqual(len(result['errors']),1)
        self.assertIn('unknown',lead['market_timing']['status'])

if __name__=='__main__':
    unittest.main()
