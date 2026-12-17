import unittest
from datetime import date
from social_intelligence import analyze, classify, parse_csv, parse_date

class SocialIntelligenceTests(unittest.TestCase):
    def test_purchase_vs_negation(self):
        self.assertIn('Reported purchase', classify('I just bought this'))
        self.assertNotIn('Reported purchase', classify("I wish I bought this"))
        self.assertNotIn('Reported purchase', classify("I bought it?"))
        self.assertIn('Ambiguous / needs review', classify("I never bought it"))
        self.assertIn('Negative / return', classify("I returned mine for a refund"))

    def test_shortage_and_restock(self):
        self.assertIn('Reported shortage', classify('Sold out everywhere'))
        self.assertIn('Reported restock', classify('Back in stock'))
        self.assertNotIn('Reported shortage', classify('Not sold out'))

    def test_csv_quoted_text_and_ignored_fields(self):
        rows = parse_csv(b'comment,date,username\n"I bought it, twice",2026-12-10,ignored\n')
        self.assertEqual(rows, [{'text': 'I bought it, twice', 'date': '2026-12-10'}])

    def test_bad_header_and_date(self):
        with self.assertRaises(ValueError):
            parse_csv(b'likes,date\n5,2026-12-10')
        self.assertIsNone(parse_date('2026-02-30'))
        self.assertIsNone(parse_date('yesterday'))

    def test_dedup_and_window_math(self):
        rows = [{'text':'I bought this','date':'2026-12-15'},
                {'text':'  I BOUGHT THIS ','date':'2026-12-03'},
                {'text':'I ordered mine','date':'2026-12-14'},
                {'text':'Looks nice','date':'2026-12-05'},
                {'text':'Sold out','date':''},
                {'text':'Future','date':'2026-12-17'}]
        r = analyze(rows, date(2026,12,16))
        self.assertEqual(r['duplicates'],1)
        self.assertEqual(r['sample_sizes'],{'recent':1,'prior':2,'outside':1,'undated':1})
        purchase = next(x for x in r['comparison'] if x['signal']=='Reported purchase')
        self.assertEqual(purchase['change_pp'],50.0)

    def test_no_baseline(self):
        r = analyze([{'text':'Sold out','date':'2026-12-16'}],date(2026,12,16))
        self.assertTrue(all(x['change_pp'] is None for x in r['comparison']))

    def test_limit_and_blank(self):
        r = analyze([{'text':'  '},{'text':'x'*2001},{'text':'Looks nice'}],date(2026,12,16))
        self.assertEqual((r['blank_rows'],r['oversize_rows'],r['unique_texts']),(1,1,1))
        with self.assertRaises(ValueError):
            analyze([{}]*5001,date(2026,12,16))

if __name__ == '__main__':
    unittest.main()
