"""Regression tests for social-first discovery without headline matches."""
import json
import unittest
from datetime import date
from test_cross_source_demand import fixture
from cross_source_demand import social_first_candidate
from research_quality import report

AS_OF=date(2026,12,16)

class SocialFirstTests(unittest.TestCase):
    def test_no_news_does_not_erase_social_candidate(self):
        _,batch=fixture()
        r=social_first_candidate(batch,AS_OF,{})
        self.assertEqual(r['status'],'Social-first candidate; investigate')
        self.assertFalse(r['news_match'])
        self.assertIsNone(r['score'])
        self.assertIn('Unknown',r['market_timing'])
    def test_existing_news_match_and_timing(self):
        lead,batch=fixture()
        r=social_first_candidate(batch,AS_OF,{'demand':[lead]})
        self.assertTrue(r['news_match'])
        self.assertEqual(r['market_timing'],'Investor coverage found')
    def test_stale_or_incomplete_weeks(self):
        _,batch=fixture()
        self.assertEqual(social_first_candidate(batch,date(2026,12,17))['status'],'Needs four recent complete weeks')
        batch['summary']['weekly_purchase_signals']['weeks'].pop()
        self.assertEqual(social_first_candidate(batch,AS_OF)['status'],'Needs four recent complete weeks')
    def test_sample_quality_and_negative_evidence(self):
        _,batch=fixture()
        w=batch['summary']['weekly_purchase_signals']
        w['weeks'][-1]['sample_size']=29
        self.assertIn('Insufficient',social_first_candidate(batch,AS_OF)['status'])
        w['weeks'][-1]['sample_size']=100
        w['weeks'][-1]['negative_pct']=5
        self.assertIn('adverse',social_first_candidate(batch,AS_OF)['status'])
    def test_source_metadata_and_private_export(self):
        _,batch=fixture()
        batch['raw_comments']=['PRIVATE COMMENT']
        r=social_first_candidate(batch,AS_OF)
        raw=report({'social_first_candidate':r})
        self.assertNotIn('PRIVATE COMMENT',raw)
        self.assertNotIn(batch['url'],raw)
        self.assertEqual(json.loads(raw)['social_first_candidate']['topic'],'Squishy Dumplings')
        batch['sampling']=''
        self.assertIn('documentation',social_first_candidate(batch,AS_OF)['status'])
    def test_missing_sample(self):
        self.assertIsNone(social_first_candidate(None,AS_OF))

if __name__=='__main__':
    unittest.main()
