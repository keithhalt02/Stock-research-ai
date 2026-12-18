import unittest
from datetime import date,datetime,timezone,timedelta
from urllib.error import HTTPError
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from discovery_v62 import discover_social, consolidate_memory
from social_reliability import youtube_sample
from scan_journal import scope_key,snapshot,record,summary,backup,load_backup,disk_record
from research_quality import timing_assessment,report
from materiality import foreign_annual,sensitivity

NOW=datetime(2026,12,18,9,33,tzinfo=timezone.utc)

def lead(topic,title,url):
    return dict(topic=topic,aliases=[topic],priority=3,source_types=1,
                evidence={"Demand-related headline":[dict(title=title,url=url)]})

class Reliability(unittest.TestCase):
    def test_access_denied_is_not_retried_or_zero_demand(self):
        calls=[]
        def fetch(*args):
            calls.append(args)
            raise HTTPError("https://example.com",403,"Forbidden",{},None)
        item=discover_social(fetch,[],NOW,"toy")[0]
        self.assertEqual(len(calls),1)
        self.assertEqual(item["errors"],["Access denied (HTTP 403)"])
        self.assertIn("Unavailable",item["status"])

    def test_transient_retry(self):
        calls=[]
        def fetch(*args):
            calls.append(args)
            if len(calls)==1: raise HTTPError("https://example.com",503,"Unavailable",{},None)
            return {"posts":[]}
        item=discover_social(fetch,[],NOW,"toy")[0]
        self.assertEqual(len(calls),2)
        self.assertNotIn("Unavailable",item["status"])

    def test_optional_youtube_sample(self):
        def fetch(method,params):
            if method=="search":
                return {"items":[{"id":{"videoId":"abcdefghijk"}}]}
            comment={"snippet":{"topLevelComment":{"snippet":{"textOriginal":"I bought the toy","publishedAt":"2026-12-17T12:00:00Z"}}}}
            return {"items":[comment,comment]}
        row=youtube_sample(fetch,"toy",NOW)
        self.assertEqual(row["matched_posts"],1)
        self.assertEqual(row["quota_units_requested"],101)
        self.assertEqual(row["signals"]["Reported purchase"],1)
        self.assertNotIn("I bought the toy",str(row))

    def test_supply_cluster_preserves_evidence(self):
        groups={"supply":[lead("global memory","Global memory shortage","https://a.example/1"),
                          lead("HBM","Chip shipments despite HBM shortage","https://a.example/2"),
                          lead("gaming console","Gaming console shortage","https://a.example/3")]}
        consolidate_memory(groups)
        self.assertEqual(len(groups["supply"]),2)
        self.assertEqual(groups["supply"][0]["topic"],"Memory chip shortage")
        self.assertEqual(len(groups["supply"][0]["evidence"]["Demand-related headline"]),2)

    def test_earlier_investor_coverage(self):
        rows=[dict(title="The J.M. Smucker Uncrustables Drives Growth: More Upside Ahead?",
                   url="https://example.com/story",published_utc="2026-04-07T07:00:00+00:00")]
        result=timing_assessment(dict(topic="Uncrustables"),rows,NOW.isoformat(),["J M SMUCKER Co"],True)
        self.assertEqual(result["status"],"Investor coverage found")

    def test_journal_restore_and_no_missing_baseline(self):
        scope=scope_key(["Toys"],"")
        def item(when,complete,count):
            return snapshot(dict(retrieved_utc=when.isoformat(),news=[{}]*count,research_groups={}),scope,complete)
        a=item(NOW-timedelta(days=7),False,3)
        b=item(NOW,True,5)
        rows=record(record([],a,NOW.date()),b,NOW.date())
        self.assertEqual(load_backup(backup(rows),NOW.date()),rows)
        self.assertFalse(summary(rows,b,NOW.date())["prior_7d_available"])
        rows=record(rows,item(NOW-timedelta(days=7),True,3),NOW.date())
        self.assertTrue(summary(rows,b,NOW.date())["prior_7d_available"])
        with TemporaryDirectory() as d:
            path=str(Path(d)/"history.sqlite")
            self.assertEqual(len(disk_record(path,a,NOW.date())),1)
            self.assertEqual(len(disk_record(path,b,NOW.date())),2)

    def test_reported_currency_not_usd(self):
        acc="0000000001-26-000001"
        sub={"filings":{"recent":{"form":["20-F"],"reportDate":["2026-03-31"],"accessionNumber":[acc]}}}
        row=dict(accn=acc,end="2026-03-31",start="2025-04-01",filed="2026-06-20",val=1000)
        facts={"facts":{"ifrs-full":{"Revenue":{"units":{"JPY":[row]}}}}}
        baseline=foreign_annual(sub,facts,1)
        self.assertEqual(baseline["currency"],"JPY")
        case=sensitivity(baseline,10,50,20)
        self.assertEqual(case["incremental_revenue_reported"],50)
        self.assertIsNone(case["incremental_revenue_usd"])

    def test_export_version(self):
        payload=json.loads(report(dict(scan_history={"days_observed":1})))
        self.assertEqual(payload["version"],"V6.3 research triage")
        self.assertEqual(payload["scan_history"]["days_observed"],1)

if __name__=="__main__":
    unittest.main()
