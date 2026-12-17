import unittest
from trend_leads import discover

class TrendLeadTests(unittest.TestCase):
    def test_cross_feed_and_single_source(self):
        result=discover({
            'trends':[{'title':'Example Widget','url':'https://example.org/trend'},
                      {'title':'Novel Brand','url':'https://example.org/brand'}],
            'news':[{'title':'Example Widget sold out','url':'https://example.org/story',
                     'headline_keywords':['sold out']},
                    {'title':'Example Widget sold out','url':'https://example.org/story',
                     'headline_keywords':['sold out']}],
            'optional_sources':{'YouTube US popular videos':[
                {'title':'Example Widget review','url':'https://example.org/video'}]}
        })
        self.assertEqual(result[0]['topic'],'Example Widget')
        self.assertEqual(result[0]['source_types'],3)
        self.assertEqual(len(result[0]['evidence']['Demand-related headline']),1)
        self.assertEqual(result[1]['source_types'],1)

    def test_no_partial_word_match(self):
        result=discover({'trends':[{'title':'Novel','url':'https://example.org/a'}],
                         'news':[{'title':'Novelty sold out','url':'https://example.org/b',
                                  'headline_keywords':['sold out']}]})
        self.assertEqual(result[0]['source_types'],1)

    def test_rank_history_is_separate(self):
        result=discover({'apps':[{'id':'123','name':'Example App: games',
                                  'url':'https://example.org/a'}],
                         'daily_history':{'apple-us-free':{'rows':[{'id':'123','gain_7d':9}]}}})
        self.assertEqual(result[0]['rank_gain_7d'],9)
        self.assertEqual(result[0]['source_types'],1)

if __name__=='__main__':
    unittest.main()
