import unittest
from datetime import datetime, timezone
from auto_discovery import scan, post_uri, thread_sample, reply_rows, TRENDS

class AutoDiscoveryTests(unittest.TestCase):
    def test_scan_filters_dates_and_deduplicates(self):
        now=datetime(2026,12,17,12,tzinfo=timezone.utc)
        rows=[
            {'title':'Toy sold out','link':'https://example.com/a','date':'Wed, 16 Dec 2026 12:00:00 GMT','source':'Example'},
            {'title':'Old story','link':'https://example.com/b','date':'Tue, 1 Dec 2026 12:00:00 GMT'},
            {'title':'Future story','link':'https://example.com/c','date':'Fri, 18 Dec 2026 12:00:00 GMT'},
            {'title':'Missing date','link':'https://example.com/d','date':''}]
        def rss(url):
            if url==TRENDS:
                return [{'title':'Trending topic','link':'https://example.com/trend'}],'now'
            return rows,'now'
        result=scan(rss,lambda q:q,['Toys / games','Food / beverages'],now,fetch_apps=lambda: [{'id':'1','rank':1,'name':'Example app'}])
        self.assertEqual(result['apps'][0]['id'],'1')
        self.assertEqual(result['queries'],4)
        self.assertEqual(result['errors'],[])
        self.assertEqual(len(result['news']),1)
        self.assertEqual(len(result['news'][0]['categories']),2)
        self.assertEqual(result['news'][0]['headline_keywords'],['sold out'])
        self.assertEqual(len(result['trends']),1)

    def test_failure_not_zero_demand(self):
        def rss(url):
            raise RuntimeError('unavailable')
        def apps():
            raise RuntimeError('unavailable')
        result=scan(rss,lambda q:q,['Technology'],datetime.now(timezone.utc),fetch_apps=apps)
        self.assertEqual(len(result['errors']),3)
        self.assertEqual(result['apps'],[])
        self.assertIn('US App Store top free apps',[e['source'] for e in result['errors']])
        self.assertEqual(result['news'],[])

    def test_invalid_link(self):
        with self.assertRaises(ValueError):
            post_uri('https://example.com/profile/foo/post/bar')

    def test_public_thread(self):
        kind='app.bsky.feed.defs#threadViewPost'
        def node(uri,text,replies=None):
            return {'$type':kind,'post':{'uri':uri,'record':{'text':text,'createdAt':'2026-12-16T00:00:00Z'}},'replies':replies or []}
        child=node('a','I bought one')
        root=node('root','Not included',[child,child,{'$type':'app.bsky.feed.defs#blockedPost'},node('b','Sold out')])
        def fake(method,params):
            if method=='com.atproto.identity.resolveHandle':
                return {'did':'did:plc:example'}
            self.assertEqual(params['uri'],'at://did:plc:example/app.bsky.feed.post/key')
            self.assertEqual(params['depth'],2)
            return {'thread':root}
        rows=thread_sample('https://bsky.app/profile/example.bsky.social/post/key',fake)
        self.assertEqual([x['text'] for x in rows],['I bought one','Sold out'])
        self.assertEqual(len(reply_rows(root,1)),1)

if __name__=='__main__':
    unittest.main()
