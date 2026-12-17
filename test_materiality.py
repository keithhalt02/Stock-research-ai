import unittest
from materiality import annual_baseline, sensitivity, default_scenarios, required_exposure

class MaterialityTests(unittest.TestCase):
    def setUp(self):
        self.row={'start':'2025-01-01','period_end':'2025-12-31','source':'https://example.org/filing'}
        self.groups=[{'label':'Latest annual','facts':[
            dict(self.row,metric='Revenue',USD=100_000_000,prior_year={'USD':80_000_000}),
            dict(self.row,metric='Operating income',USD=10_000_000),
            dict(self.row,metric='Consolidated net income',USD=8_000_000)]}]

    def test_reported_baseline_and_scenario(self):
        base=annual_baseline(self.groups)
        self.assertEqual(base['revenue_yoy_pct'],25)
        case=sensitivity(base,10,50,20)
        self.assertEqual(case['incremental_revenue_usd'],5_000_000)
        self.assertEqual(case['company_revenue_change_pct'],5)
        self.assertEqual(case['incremental_operating_income_usd'],1_000_000)
        self.assertEqual(case['operating_income_change_pct'],10)
        self.assertEqual(len(default_scenarios(base)),9)

    def test_missing_and_loss(self):
        with self.assertRaises(ValueError):
            annual_baseline([])
        self.assertIsNone(sensitivity({'revenue':100,'operating_income':-5},5,25,20)['operating_income_change_pct'])
        self.groups[0]['facts'][1]['source']='https://example.org/different'
        self.assertIsNone(annual_baseline(self.groups)['operating_income'])

    def test_conflicting_revenue(self):
        self.groups[0]['facts'].append(dict(self.row,metric='Alternative revenue measure (see XBRL tag)',USD=90))
        with self.assertRaises(ValueError):
            annual_baseline(self.groups)

    def test_invalid_scenario(self):
        with self.assertRaises(ValueError):
            sensitivity({'revenue':100},101,25,20)
        self.assertEqual(required_exposure(5,25),20)
        self.assertIsNone(required_exposure(5,0))

if __name__=='__main__':
    unittest.main()
