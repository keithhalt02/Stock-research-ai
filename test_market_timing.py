"""Regression tests for market-awareness timing; fixtures are not live sales data."""
import unittest
from research_quality import timing_assessment

NOW='2026-12-17T18:00:00+00:00'
LEAD={'topic':'Squishy Dumplings','first_observed_headline_utc':'2026-12-16T12:00:00+00:00'}
def row(title, date, suffix):
    return {'title':title,'url':'https://example.com/'+suffix,'published_utc':date+'T12:00:00+00:00'}

class MarketTimingTests(unittest.TestCase):
    def test_five_below_historical_financial_coverage(self):
        rows=[row("Five Below's Revenue Surges on Squishy Dumplings and Social Media Listening",'2026-06-04','june'),
              row('Five Below Squishy Dumplings earnings update','2026-12-03','december')]
        result=timing_assessment(LEAD,rows,NOW,['Five Below, Inc.'])
        self.assertEqual(result['status'],'Investor coverage found')
        self.assertTrue(result['earliest_investor_coverage_utc'].startswith('2026-06-04'))
        self.assertEqual(result['investor_coverage_age_days'],196)
    def test_unrelated_issuer_does_not_count(self):
        result=timing_assessment(LEAD,[row('Other retailer earnings and Squishy Dumplings','2026-03-01','other')],NOW,['Five Below'])
        self.assertIsNone(result['earliest_investor_coverage_utc'])
    def test_future_and_stale_articles_excluded(self):
        result=timing_assessment(LEAD,[row('Five Below earnings and Squishy Dumplings','2026-12-18','future'),
                                      row('Five Below earnings and Squishy Dumplings','2025-12-01','old')],NOW,['Five Below'])
        self.assertEqual(result['evidence'],[])
    def test_no_coverage_never_means_early(self):
        result=timing_assessment(LEAD,[],NOW,['Five Below'])
        self.assertIn('unverified',result['status'])
        self.assertIsNone(result['earliest_investor_coverage_utc'])
    def test_failed_search_stays_unknown(self):
        result=timing_assessment(LEAD,[],NOW,['Five Below'],failed=True)
        self.assertTrue(result['search_incomplete'])
        self.assertIn('unknown',result['status'])
    def test_old_consumer_signal_not_proof_of_investor_awareness(self):
        result=timing_assessment(LEAD,[row('Squishy Dumplings sold out','2026-02-01','consumer')],NOW,['Five Below'])
        self.assertEqual(result['status'],'Previously reported demand; investor awareness unknown')
        self.assertIsNone(result['earliest_investor_coverage_utc'])

if __name__=='__main__':
    unittest.main()
