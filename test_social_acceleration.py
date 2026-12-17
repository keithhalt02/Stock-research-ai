"""Social acceleration regression tests with synthetic dated samples."""
import unittest
from datetime import date,timedelta
from social_intelligence import analyze

AS_OF=date(2026,12,16)
def sample(sizes,purchases):
    rows=[]
    for w,(n,p) in enumerate(zip(sizes,purchases)):
        day=AS_OF-timedelta(days=7*(3-w))
        for i in range(n):
            text=('I bought this' if i<p else 'Looks interesting')+f' sample {w}-{i}'
            rows.append({'text':text,'date':day.isoformat()})
    return rows

class SocialAccelerationTests(unittest.TestCase):
    def test_accelerating_purchase_share(self):
        r=analyze(sample([100]*4,[5,8,14,25]),AS_OF,True)['weekly_purchase_signals']
        self.assertEqual(r['purchase']['status'],'Accelerating sample share')
        self.assertEqual(r['purchase']['changes_pp'],[3.0,6.0,11.0])
    def test_more_comments_not_more_purchase_share(self):
        r=analyze(sample([50,100,150,200],[5,10,15,20]),AS_OF,True)['weekly_purchase_signals']
        self.assertEqual(r['purchase']['status'],'Flat or mixed sample share')
    def test_sampling_gate(self):
        r=analyze(sample([100]*4,[5,8,14,25]),AS_OF)['weekly_purchase_signals']
        self.assertEqual(r['purchase']['status'],'Sampling comparability unconfirmed')
        self.assertEqual(r['purchase']['changes_pp'],[])
    def test_small_samples(self):
        r=analyze(sample([20,40,60,80],[3,8,18,40]),AS_OF,True)['weekly_purchase_signals']
        self.assertEqual(r['purchase']['status'],'Insufficient dated sample')
    def test_repeat_overlap_and_negation(self):
        rows=[{'text':t,'date':AS_OF.isoformat()} for t in [
            'I bought it again','I never bought it','I bought this but returned it',
            'Where can I buy this?','I do not want to buy this','I just ordered one']]
        w=analyze(rows,AS_OF)['weekly_purchase_signals']['weeks'][-1]
        self.assertEqual(w['purchase_count'],2)
        self.assertEqual(w['repeat_count'],1)
        self.assertEqual(w['intent_count'],1)
    def test_undated_future_and_duplicate_excluded(self):
        rows=[{'text':'I bought this','date':AS_OF.isoformat()},
              {'text':'I BOUGHT THIS','date':(AS_OF-timedelta(days=7)).isoformat()},
              {'text':'I ordered one','date':''},
              {'text':'I purchased one','date':(AS_OF+timedelta(days=1)).isoformat()}]
        weeks=analyze(rows,AS_OF)['weekly_purchase_signals']['weeks']
        self.assertEqual(sum(w['sample_size'] for w in weeks),1)
        self.assertEqual(weeks[-2]['purchase_count'],1)
        self.assertEqual(weeks[-1]['purchase_count'],0)

if __name__=='__main__':
    unittest.main()
