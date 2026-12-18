import unittest
from datetime import datetime, timezone
from urllib.error import HTTPError
from reliability_v64 import bluesky_authenticated, headline_identity, mastodon_sample, news_coverage, RSS_LIMIT
from sec_reliability import financial_loader
from materiality import annual_baseline

class ReliabilityTests(unittest.TestCase):
    def test_auth_token_not_in_url(self):
        requests=[]
        def fetch(req):
            requests.append(req)
            return {'accessJwt':'fixture-token'} if req.get_method()=='POST' else {'posts':[]}
        search=bluesky_authenticated('fixture.bsky.social','fixture-password',fetch)
        self.assertEqual(search('app.bsky.feed.searchPosts',{'q':'toy'}),{'posts':[]})
        self.assertNotIn('fixture-token',requests[1].full_url)
        self.assertEqual(requests[1].get_header('Authorization'),'Bearer fixture-token')

    def test_same_title_different_publisher(self):
        self.assertEqual(headline_identity('Toy sold out - First','First'),headline_identity('Toy sold out - Second','Second'))

    def test_coverage(self):
        self.assertTrue(news_coverage([('Toys',[{'date':'2026-12-18'}],None)],1))
        self.assertFalse(news_coverage([('Toys',[{'date':'2026-12-18'}]*RSS_LIMIT,None)],RSS_LIMIT))
        self.assertFalse(news_coverage([('Toys',[{}],None)],1))

    def test_mastodon_access_denied_not_zero_demand(self):
        def denied(req):
            raise HTTPError(req.full_url,403,'Forbidden',None,None)
        out=mastodon_sample('toy',datetime(2026,12,18,tzinfo=timezone.utc),denied)
        self.assertEqual(out['status'],'Unavailable; no conclusion')
        self.assertTrue(out['errors'])

    def test_mastodon_recent_public_only(self):
        rows=[dict(visibility='public',language='en',created_at='2026-12-17T00:00:00Z',content='<p>I finally bought this toy</p>'),
              dict(visibility='private',language='en',created_at='2026-12-17T00:00:00Z',content='private'),
              dict(visibility='public',language='en',created_at='2026-11-17T00:00:00Z',content='old')]
        out=mastodon_sample('toy',datetime(2026,12,18,tzinfo=timezone.utc),lambda req: rows)
        self.assertEqual(out['sample_posts'],1)
        self.assertIn('unverified',out['status'])

    def test_sec_concept_recovers_annual_revenue(self):
        acc='0000000001-26-000001'
        sub={'filings':{'recent':{'form':['10-K'],'reportDate':['2025-12-31'],'accessionNumber':[acc]}}}
        def concept(tax,tag):
            if tag!='Revenues':
                raise HTTPError('https://data.sec.gov',404,'Not found',None,None)
            return dict(cik=1,taxonomy=tax,tag=tag,units={'USD':[dict(accn=acc,start='2025-01-01',end='2025-12-31',filed='2026-02-01',val=1000000)]})
        result=financial_loader(sub,{'error':'fixture'},1,concept)
        self.assertEqual(annual_baseline(result)['revenue'],1000000)
        with self.assertRaises(ValueError):
            financial_loader(sub,{'error':'fixture'},1,lambda *args: {})

if __name__=='__main__':
    unittest.main()
