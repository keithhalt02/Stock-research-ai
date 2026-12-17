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

if __name__=='__main__':
    unittest.main()
