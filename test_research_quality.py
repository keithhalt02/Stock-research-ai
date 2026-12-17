import json
import unittest
from research_quality import classify, triage, report, unique_news
from stock_candidates import candidates, directory

def row(title, n):
    return {'title':title,'url':'https://example.com/'+str(n),'publisher':'Example','headline_keywords':['shortage']}

class QualityTests(unittest.TestCase):
    def test_context_and_direction(self):
        cases={'Viral beauty pageant':'non-market context',
               'Toys for Tots donation shortage':'non-market context',
               'NutriBullet recalls products':'negative / risk',
               'Memory chip shortage raises costs':'supply constraint',
               'Skincare product sold out':'demand clue',
               'Brand denies reports of stockout':'attention / unconfirmed',
               'Popular app goes viral':'attention / unconfirmed',
               'Product back in stock':'supply constraint'}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(classify(text),expected)

    def test_duplicate_headlines(self):
        self.assertEqual(len(unique_news([row('Memory chip shortage raises costs',1),
                                          row('Memory chip shortage raises costs!',2)])),1)

    def test_unquoted_subject_and_watch(self):
        groups, headlines=triage({'news':[row('Memory chip shortage raises costs',1),
                                          row('NutriBullet recalls products',2),
                                          row('Toys for Tots donation shortage',3)],
                                   'trends':[row('Popular App',4)]})
        self.assertIn('Memory chip',[x['topic'] for x in groups['supply']])
        self.assertIn('NutriBullet',[x['topic'] for x in groups['risk']])
        self.assertIn('Popular App',[x['topic'] for x in groups['watch']])
        self.assertFalse(groups['demand'])
        self.assertEqual(len(headlines['non-market context']),1)

    def test_popularity_cannot_crowd_out_news(self):
        scan={'trends':[row('Popular app '+str(i),i+100) for i in range(45)],
              'news':[row('Widget shortage raises costs',1)]}
        groups,_=triage(scan)
        self.assertEqual(len(groups['watch']),45)
        self.assertEqual(groups['supply'][0]['topic'],'Widget')

    def test_export_excludes_secrets_and_comments(self):
        groups, headlines=triage({'news':[row('Widget shortage raises costs',1)]})
        data=json.loads(report({'research_groups':groups,'research_headlines':headlines,
                                'api_key':'SECRET','raw_comments':['PRIVATE']}))
        self.assertNotIn('SECRET',json.dumps(data))
        self.assertNotIn('PRIVATE',json.dumps(data))
        self.assertEqual(data['headlines']['supply constraint'][0]['url'],'https://example.com/1')

    def test_contradictory_evidence_is_preserved(self):
        rows=[row('Widget sold out at stores',1),row('Widget sales fell in stores',2)]
        groups,_=triage({'news':rows})
        self.assertFalse(groups['demand'])
        self.assertEqual(groups['risk'][0]['topic'],'Widget')

    def test_negation_is_not_a_duplicate(self):
        rows=[row('Widget sold out at every store across the country',1),
              row('Widget not sold out at every store across the country',2)]
        self.assertEqual(len(unique_news(rows)),2)
        groups,_=triage({'news':rows})
        self.assertFalse(groups['demand'])
        self.assertEqual(groups['watch'][0]['topic'],'Widget')

    def test_distinctive_developer_prefix(self):
        issuers=directory({'fields':['cik','name','ticker','exchange'],
                           'data':[[1,'Example Credit Financial Corp','ECF','NYSE']]})
        lead={'topic':'Example Credit Banking','evidence':{}}
        app={'name':'Example Credit Banking','developer':'Example Credit LLC','url':'https://example.com/app'}
        self.assertEqual(candidates(lead,[app],issuers)[0]['ticker'],'ECF')
        self.assertFalse(candidates(lead,[dict(app,developer='Unrelated LLC')],issuers))


    def test_live_v6_negated_sellout(self):
        headline='The Air Jordan 4 "Bred" Still Hasn’t Sold Out'
        self.assertEqual(classify(headline),'attention / unconfirmed')
        groups,_=triage({'news':[row(headline,1)]})
        self.assertFalse(groups['demand'])

    def test_live_v6_named_products(self):
        cases=[
            ('Five Below Sales Jump 25% as Viral Squishy Dumplings Draw Millions','demand','Squishy Dumplings'),
            ('Uncrustables are in high demand. Should parents worry about a shortage?','demand','Uncrustables'),
            ('Unhype, skincare brand of Vijay Deverakonda, sells 75,000 units in two months; actor apologises to customers over stock shortage','demand','Unhype'),
            ('AI buildout exacerbates shortage of printed circuit boards','supply','printed circuit boards'),
            ('The PlayStation 5 and PS5 Pro are back in stock (update: sold out)','demand','PlayStation 5 and PS5 Pro'),
            ('Taraji P. Henson’s M.A.C Collection Sold Out So Fast Not Even Her Mom Could Buy It','demand','Taraji P. Henson\'s M.A.C Collection'),
        ]
        for headline, category, expected in cases:
            with self.subTest(headline=headline):
                groups,_=triage({'news':[row(headline,1)]})
                self.assertIn(expected,[x['topic'] for x in groups[category]])
                self.assertNotIn('stock',[x['topic'] for items in groups.values() for x in items])

    def test_live_v6_confirmed_recall_with_may(self):
        self.assertEqual(classify('Another Grocery Recall: Bread May Contain Metal Fragments'),'negative / risk')

    def test_live_v6_syndication(self):
        a=dict(row('Wikipedia Faces 3x Higher Costs Due to AI-Driven Memory Shortage - PCMag Australia',1),publisher='PCMag Australia')
        b=dict(row('Wikipedia Faces 3x Higher Costs Due to AI-Driven Memory Shortage - PCMag Middle East',2),publisher='PCMag Middle East')
        self.assertEqual(len(unique_news([a,b])),1)

    def test_live_v6_stock_match_requires_relation(self):
        issuers=directory({'fields':['cik','name','ticker','exchange'],'data':[
            [1,'Five Below Inc','FIVE','Nasdaq'],[2,'Applied Aerospace & Defense Inc','AADX','NYSE']]})
        lead={'topic':'stock','evidence':{}}
        self.assertFalse(candidates(lead,[],issuers,[row('Applied Aerospace & Defense supplier stock jumps',2)]))
        lead={'topic':'Squishy Dumplings','evidence':{'Other news':[row('Five Below Sales Jump 25% as Viral Squishy Dumplings Draw Millions',1),row('Applied Aerospace & Defense supplier discusses Squishy Dumplings',2)]}}
        self.assertEqual([x['ticker'] for x in candidates(lead,[],issuers)],['FIVE'])

    def test_live_v6_app_evidence_and_irrelevance(self):
        scan={'apps':[{'name':'DoorDash','url':'https://example.com/app','id':'1'}],
              'trends':[row('al hilal sfc vs abha club standings',1),row('senator cramer',2)]}
        groups,headlines=triage(scan)
        self.assertEqual([x['topic'] for x in groups['watch']],['DoorDash'])
        exported=json.loads(report({'research_groups':groups,'research_headlines':headlines}))
        self.assertEqual(exported['groups']['watch'][0]['evidence']['App ranking'][0]['url'],'https://example.com/app')

if __name__=='__main__':
    unittest.main()
