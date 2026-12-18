"""Offline regression tests derived from the December 17 V6.1 scan."""
import json
import unittest
from discovery_v62 import (merge_groups, brand_matches, apply_event_review,
                           add_social_watch, match_social_batch)
from research_quality import timing_assessment, report

NOW = "2026-12-18T00:47:29+00:00"

def lead(topic, title, url="https://example.com/story"):
    return dict(topic=topic, group="demand", priority=5, status="Reported clue",
                evidence={"Demand-related headline":[dict(title=title,url=url,publisher="Test")]},
                rank_gain_7d=None, source_types=1)

def groups(*leads):
    return dict(demand=list(leads),supply=[],risk=[],watch=[])

class V62LiveRegression(unittest.TestCase):
    def test_shared_article_deduplicated(self):
        title="Five Below Sales Jump 25% as Viral Squishy Dumplings Draw Millions"
        result=merge_groups(groups(lead("Five Below",title),lead("Squishy Dumplings",title)))
        self.assertEqual(len(result["demand"]),1)
        self.assertEqual(result["demand"][0]["topic"],"Squishy Dumplings")
        self.assertEqual(set(result["demand"][0]["aliases"]),{"Five Below","Squishy Dumplings"})
        self.assertEqual(len(result["demand"][0]["evidence"]["Demand-related headline"]),1)

    def test_brand_registry_requires_issuer(self):
        issuers=[dict(ticker="SONY",name="SONY GROUP CORP",exchange="NYSE"),
                 dict(ticker="SJM",name="J M SMUCKER CO",exchange="NYSE"),
                 dict(ticker="EL",name="ESTEE LAUDER COMPANIES INC",exchange="NYSE")]
        for topic,ticker in [("PlayStation 5 and PS5 Pro","SONY"),("Uncrustables","SJM"),("M.A.C Collection","EL")]:
            with self.subTest(topic=topic):
                self.assertEqual([r["ticker"] for r in brand_matches(lead(topic,topic),issuers)],[ticker])
        self.assertEqual(brand_matches(lead("PlayStation","PlayStation"),[]),[])
        self.assertEqual(brand_matches(lead("Mac computer","Mac computer"),issuers),[])
        self.assertEqual(brand_matches(lead("PlayStation","PlayStation"),[dict(ticker="SONY",name="Unrelated")]),[])

    def test_historical_claim_review(self):
        topic="Taraji P. Henson's M.A.C Collection"
        stale=lead(topic,topic+" Sold Out So Fast Not Even Her Mom Could Buy It")
        fresh=lead(topic,topic+" relaunch sells out", "https://example.com/new")
        result=apply_event_review(groups(stale,fresh))
        self.assertEqual(result["watch"],[stale])
        self.assertEqual(result["demand"],[fresh])
        self.assertEqual(stale["event_review"]["historical_matches"][0]["original_event_date"],"2016-09-06")
        self.assertEqual(fresh["event_review"]["status"],"Event date unverified")

    def test_investor_stock_performance_detection(self):
        topic="Squishy Dumplings"
        rows=[dict(title="How Five Below, Up 187% In A Year, Rode Squishy Dumplings To Defy Tariffs",
                   url="https://example.com/march",published_utc="2026-03-27T07:00:00+00:00"),
              dict(title="Five Below earnings",url="https://example.com/earnings",
                   published_utc="2026-01-01T07:00:00+00:00")]
        result=timing_assessment(lead(topic,topic),rows,NOW,["FIVE BELOW, INC"],failed=True)
        self.assertEqual(result["status"],"Investor coverage found")
        self.assertTrue(result["search_incomplete"])
        self.assertEqual(result["earliest_investor_coverage_utc"],"2026-03-27T07:00:00+00:00")
        self.assertEqual(len(result["evidence"]),1)

    def test_public_social_watch_no_demand_claim(self):
        result=groups(lead("Uncrustables","Uncrustables"))
        add_social_watch(result,[dict(candidate_topics=["Uncrustables","Toy X"],query="toy",url="https://bsky.app/search?q=toy")])
        self.assertEqual([x["topic"] for x in result["watch"]],["Toy X"])
        self.assertNotIn("stock_candidates",result["watch"][0])
        self.assertIsNone(match_social_batch({"subject":"Five Below"},lead("Squishy Dumplings","Five Below")))
        self.assertEqual(match_social_batch({"subject":"Toy X"},result["watch"][0])["subject"],"Toy X")

    def test_export_preserves_review_and_history(self):
        result=apply_event_review(groups(lead("Uncrustables","Uncrustables")))
        payload=json.loads(report(dict(research_groups=result,retrieved_utc=NOW,daily_history={"apple-us-free":{"days_observed":1}})))
        self.assertEqual(payload["groups"]["demand"][0]["event_review"]["status"],"Event date unverified")
        self.assertEqual(payload["daily_history"]["apple-us-free"]["days_observed"],1)
        self.assertIsNone(payload["social_first_candidate"])

if __name__ == "__main__":
    unittest.main()
