import unittest
from stock_candidates import directory, candidates

class StockCandidateTests(unittest.TestCase):
    def setUp(self):
        self.issuers=directory({'fields':['cik','name','ticker','exchange'],'data':[
            [123,'Example Widget Inc.','EXW','Nasdaq'],
            [456,'Other Company Corp.','OTHR','NYSE'],
            [789,'Unlisted Example Inc.','UNLX','OTC']]})

    def test_developer_match(self):
        lead={'topic':'Widget App','evidence':{}}
        result=candidates(lead,[{'name':'Widget App: games','developer':'Example Widget, Inc.',
                                  'url':'https://example.org/app'}],self.issuers)
        self.assertEqual([r['ticker'] for r in result],['EXW'])
        self.assertIn('not verified',result[0]['evidence'][0]['reason'])

    def test_relationship_headline_and_ticker(self):
        lead={'topic':'New Toy','evidence':{}}
        result=candidates(lead,[],self.issuers,[
            {'title':'New Toy made by Example Widget ($EXW)','link':'https://example.org/story'},
            {'title':'Different Toy $OTHR','link':'https://example.org/unrelated'}])
        self.assertEqual([r['ticker'] for r in result],['EXW'])

    def test_unlisted_and_unresolved(self):
        result=candidates({'topic':'New Toy','evidence':{}},[],self.issuers,[
            {'title':'New Toy $UNLX','link':'https://example.org/story'}])
        self.assertEqual(result,[])

if __name__=='__main__':
    unittest.main()
