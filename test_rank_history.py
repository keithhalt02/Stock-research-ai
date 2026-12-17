import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from rank_history import compare

class RankHistoryTests(unittest.TestCase):
    def test_exact_windows_and_first_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'history.sqlite')
            now=datetime.now(timezone.utc)
            def run(days,rows,source='apple-us-free'):
                return compare(path,source,rows,(now-timedelta(days=days)).isoformat())
            def rows(rank):
                return [{'id':'123','rank':rank}]
            run(90,rows(48))
            run(30,rows(30))
            run(7,rows(20))
            out=run(0,rows(10))
            self.assertEqual(out['days_observed'],4)
            self.assertEqual([out['rows'][0]['gain_'+str(n)+'d'] for n in (7,30,90)],[10,20,38])
            second=run(0,rows(1))
            self.assertFalse(second['saved_new_day'])
            self.assertEqual(second['rows'][0]['daily_rank'],10)
    def test_missing_and_category_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'history.sqlite')
            now=datetime.now(timezone.utc)
            compare(path,'keepa-us-123',[{'id':'B000000001','rank':5}],(now-timedelta(days=7)).isoformat())
            compare(path,'keepa-us-456',[{'id':'B000000002','rank':5}],(now-timedelta(days=7)).isoformat())
            out=compare(path,'keepa-us-456',[{'id':'B000000001','rank':1}],now.isoformat())
            self.assertIsNone(out['rows'][0]['gain_7d'])
            self.assertEqual(out['rows'][0]['baseline_7d'],'not observed')
            self.assertEqual(out['rows'][0]['baseline_30d'],'missing scan')
    def test_invalid_does_not_create_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'history.sqlite')
            with self.assertRaises(ValueError):
                compare(path,'apple-us-free',[{'id':'1','rank':0}],datetime.now(timezone.utc).isoformat())
            self.assertFalse(Path(path).exists())

if __name__=='__main__':
    unittest.main()
