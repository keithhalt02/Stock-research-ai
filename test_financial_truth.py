import unittest
from financial_truth import calculate, financial_periods

ACC='0000000000-26-000001'
ANN='0000000000-26-000002'
def fact(val,end,start='',acc=ACC):
    x={'val':val,'end':end,'accn':acc,'filed':'2026-11-05'}
    if start: x['start']=start
    return x

def fixture():
    recent={'form':['10-Q','10-K'],'reportDate':['2026-09-30','2025-12-31'],'accessionNumber':[ACC,ANN]}
    sub={'filings':{'recent':recent}}
    data={
        'RevenueFromContractWithCustomerExcludingAssessedTax':[
            fact(100,'2026-09-30','2026-07-01'),fact(80,'2025-09-30','2025-07-01'),
            fact(300,'2026-09-30','2026-01-01'),fact(250,'2025-09-30','2025-01-01'),
            fact(400,'2025-12-31','2025-01-01',ANN)],
        'OperatingIncomeLoss':[fact(60,'2026-09-30','2026-07-01')],
        'ProfitLoss':[fact(36,'2026-09-30','2026-07-01')],
        'NetIncomeLoss':[fact(15,'2026-09-30','2026-07-01')],
        'NetCashProvidedByUsedInOperatingActivities':[fact(132054,'2026-09-30','2026-01-01')],
        'PaymentsToAcquirePropertyPlantAndEquipment':[
            fact(1888,'2026-09-30','2026-01-01'),fact(4236,'2025-12-31','2025-01-01',ANN)],
        'CashAndCashEquivalentsAtCarryingValue':[fact(31,'2026-09-30')],
        'LongTermDebtCurrent':[fact(10,'2026-09-30')],
        'LongTermDebtNoncurrent':[fact(90,'2026-09-30')],
    }
    return sub,{'facts':{'us-gaap':{k:{'units':{'USD':v}} for k,v in data.items()}}}

class FinancialTruthTests(unittest.TestCase):
    def setUp(self):
        sub,facts=fixture()
        self.groups={g['label']:g for g in financial_periods(sub,facts,123)}
    def test_quarter_vs_ytd(self):
        q=self.groups['Latest reported quarter (10-Q)']
        y=self.groups['Latest interim year to date (10-Q)']
        self.assertEqual(q['facts'][0]['USD'],100)
        self.assertEqual(y['facts'][0]['USD'],300)
        self.assertEqual(q['facts'][0]['prior_year']['USD'],80)
        self.assertEqual(y['facts'][0]['prior_year']['USD'],250)
    def test_distinct_margins(self):
        calcs={x['metric']:x['value'] for x in self.groups['Latest reported quarter (10-Q)']['calculations']}
        self.assertEqual(calcs['Consolidated net profit margin'],36)
        self.assertEqual(calcs['Parent-attributable income / consolidated revenue'],15)
        self.assertEqual(calcs['Operating margin'],60)
        self.assertEqual(calcs['Revenue YoY'],25)
    def test_parent_income_never_used_as_consolidated(self):
        sub,facts=fixture()
        del facts['facts']['us-gaap']['ProfitLoss']
        groups=financial_periods(sub,facts,123)
        q=next(g for g in groups if g['label']=='Latest reported quarter (10-Q)')
        calcs={x['metric']:x['value'] for x in q['calculations']}
        self.assertNotIn('Consolidated net profit margin',calcs)
        self.assertEqual(calcs['Parent-attributable income / consolidated revenue'],15)
    def test_fcf_uses_same_period(self):
        calcs={x['metric']:x['value'] for x in self.groups['Latest interim year to date (10-Q)']['calculations']}
        self.assertEqual(calcs['Simple free cash flow'],130166)
        self.assertNotIn('Simple free cash flow',{x['metric'] for x in self.groups['Latest annual']['calculations']})
    def test_debt_components(self):
        calcs=self.groups['Latest reported balance sheet']['calculations']
        self.assertEqual(calcs[0]['value'],100)
        self.assertIn('not total debt',calcs[0]['metric'])
    def test_mismatched_period_rejected(self):
        rows=[{'metric':'Operating cash flow','USD':100,'start':'2026-01-01','period_end':'2026-09-30','source':'A'},
              {'metric':'Capital expenditure','USD':10,'start':'2025-01-01','period_end':'2025-12-31','source':'A'}]
        self.assertEqual(calculate(rows),[])
    def test_ambiguous_facts_not_used(self):
        sub,facts=fixture()
        revenue=facts['facts']['us-gaap']['RevenueFromContractWithCustomerExcludingAssessedTax']['units']['USD']
        revenue.append(fact(999,'2026-09-30','2026-07-01'))
        groups=financial_periods(sub,facts,123)
        q=next(g for g in groups if g['label']=='Latest reported quarter (10-Q)')
        self.assertNotIn('Revenue',{r['metric'] for r in q['facts']})
    def test_empty_facts(self):
        sub,_=fixture()
        self.assertEqual(financial_periods(sub,{},123),[])

if __name__=='__main__':
    unittest.main()
