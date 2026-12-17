"""Offline weekly demand-evidence tests. Counts are headlines, not sales."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from demand_acceleration import growth_pattern, windows, assess_headlines
from auto_discovery import attach_demand_acceleration
from research_quality import report

NOW=datetime(2026,12,17,18,tzinfo=timezone.utc)
TOPIC='Squishy Dumplings'

def article(start, i, publisher='Retail A'):
    return dict(title=f'{TOPIC} sold out at outlet location{i} report{i}',
                url=f'https://example.com/{start.date()}/{i}',publisher=publisher,
                published_utc=(start+timedelta(hours=12)).isoformat())

class AccelerationTests(unittest.TestCase):
    def test_acceleration_math(self):
        r=growth_pattern([100,120,180,360])
        self.assertEqual(r['status'],'Accelerating')
        self.assertEqual(r['growth_pct'],[20.0,50.0,100.0])
    def test_steady_growth_not_accelerating(self):
        self.assertEqual(growth_pattern([10,20,30,40])['status'],'Growing but slowing')
        self.assertEqual(growth_pattern([10,20,40,80])['status'],'Growing; acceleration not established')
    def test_decline_and_small_baseline(self):
        self.assertEqual(growth_pattern([10,20,30,15])['status'],'Declining')
        self.assertEqual(growth_pattern([0,2,5,20])['status'],'Insufficient baseline')
    def test_exact_complete_windows(self):
        periods=windows(NOW)
        self.assertEqual(periods[-1][1],NOW.replace(hour=0))
        self.assertTrue(all(end-start==timedelta(days=7) for start,end in periods))
        self.assertTrue(all(periods[i][1]==periods[i+1][0] for i in range(3)))
    def test_capped_or_failed_search(self):
        batches=[{'rows':[]} for _ in range(4)]
        batches[2]['truncated']=True
        self.assertIn('unknown',assess_headlines(TOPIC,batches,NOW)['status'])
        batches[2]={'failed':True}
        self.assertIn('unknown',assess_headlines(TOPIC,batches,NOW)['status'])
    def test_dedup_attention_and_negation(self):
        batches=[{'rows':[]} for _ in range(4)]
        start=windows(NOW)[-1][0]
        a=article(start,0)
        b=dict(a,url='https://example.com/syndicated')
        c=dict(a,title='Squishy Dumplings go viral',url='https://example.com/viral')
        d=dict(a,title="Squishy Dumplings haven't sold out",url='https://example.com/negation')
        batches[-1]['rows']=[a,b,c,d]
        r=assess_headlines(TOPIC,batches,NOW)
        self.assertEqual(r['weeks'][-1]['demand'],1)
        self.assertEqual(r['weeks'][-1]['attention'],2)
    def test_scanner_integration_and_query_limit(self):
        leads=[dict(topic=f'Toy {i}',status='fixture') for i in range(7)]
        result=dict(retrieved_utc=NOW.isoformat(),trend_leads=leads,
                    research_groups={'demand':leads},errors=[])
        calls=[]
        def rss(q):
            calls.append(q)
            return [],'fixture'
        attach_demand_acceleration(result,rss,lambda q:q)
        self.assertEqual(len(calls),20)
        self.assertTrue(all('after:' in q and 'before:' in q for q in calls))
        self.assertEqual(result['acceleration_queries'],20)
        self.assertEqual(len(leads[0]['demand_acceleration']['weeks']),4)
        self.assertIn('Not checked',leads[5]['demand_acceleration']['status'])
        data=json.loads(report(result))
        self.assertEqual(data['groups']['demand'][0]['demand_acceleration']['weeks'][-1]['demand'],0)
    def test_scanner_cap_is_not_growth(self):
        lead={'topic':TOPIC,'status':'fixture'}
        result=dict(retrieved_utc=NOW.isoformat(),trend_leads=[lead],
                    research_groups={'demand':[lead]},errors=[])
        def rss(q):
            return [dict(title=TOPIC,link='https://example.com/a',
                         date=format_datetime(NOW))]*35,'fixture'
        attach_demand_acceleration(result,rss,lambda q:q)
        self.assertIn('unknown',lead['demand_acceleration']['status'])
        self.assertEqual(len(result['errors']),1)

if __name__=='__main__':
    unittest.main()
