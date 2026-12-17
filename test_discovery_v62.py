import unittest
from datetime import datetime, timezone
from discovery_v62 import merge_groups, brand_matches, match_social_batch, discover_social, key

def lead(topic, url, title="", priority=5):
    return dict(topic=topic, evidence={"Demand-related headline":[dict(url=url,title=title)]},
                priority=priority, rank_gain_7d=None, source_types=1)

class DiscoveryV62Tests(unittest.TestCase):
    def test_unhype_and_console_aliases(self):
        groups={"demand":[lead("Unhype","https://a.example/1"),
                          lead("Vijay Deverakonda’s Unhype","https://b.example/2")],
                "supply":[lead("gaming console","https://a.example/3"),
                          lead("gaming consoles","https://b.example/4")]}
        merge_groups(groups)
        self.assertEqual(len(groups["demand"]),1)
        self.assertEqual(len(groups["supply"]),1)
        self.assertEqual(len(groups["demand"][0]["evidence"]["Demand-related headline"]),2)

    def test_product_and_retailer_shared_story(self):
        title="Five Below Sales Jump 25% as Viral Squishy Dumplings Draw Millions"
        groups={"demand":[lead("Five Below","https://a.example/story",title),
                          lead("Squishy Dumplings","https://a.example/story",title)]}
        merge_groups(groups)
        item=groups["demand"][0]
        self.assertEqual(len(groups["demand"]),1)
        self.assertEqual(item["topic"],"Squishy Dumplings")
        self.assertIn("Five Below",item["aliases"])
        self.assertIsNone(match_social_batch({"subject":"Five Below"},item))

    def test_unrelated_products_not_merged(self):
        self.assertNotEqual(key("John Smith's coffee"), key("coffee"))
        groups={"demand":[lead("Toy A","https://a.example/1"),lead("Toy B","https://a.example/2")],
                "risk":[lead("It Is Time to","https://a.example/3")]}
        merge_groups(groups)
        self.assertEqual(len(groups["demand"]),2)
        self.assertEqual(groups["risk"],[])

    def test_mac_requires_sec_issuer(self):
        item=lead("Taraji P. Henson's M.A.C Collection","https://example.com/story")
        issuer=dict(ticker="EL",name="ESTEE LAUDER COMPANIES INC",alias="estee lauder",
                    cik="1001250",exchange="NYSE",sec_url="https://www.sec.gov/edgar/browse/?CIK=1001250")
        self.assertEqual(brand_matches(item,[]),[])
        self.assertEqual(brand_matches(item,[issuer])[0]["ticker"],"EL")
        self.assertEqual(brand_matches(lead("Mac laptop","https://example.com/mac"),[issuer]),[])

    def test_social_subject_requires_identity(self):
        self.assertEqual(match_social_batch({"subject":"gaming consoles"},lead("gaming console","https://a.example/1"))["subject"],"gaming console")
        self.assertIsNone(match_social_batch({"subject":"unrelated"},lead("gaming console","https://a.example/1")))

    def test_public_post_samples_deduplicate_and_exclude_old_posts(self):
        def fetch(method,params):
            self.assertEqual(method,"app.bsky.feed.searchPosts")
            self.assertEqual(params["limit"],30)
            return {"posts":[{"record":{"text":"I bought the toy","createdAt":"2026-12-16T12:00:00Z"}},
                             {"record":{"text":"I bought the toy","createdAt":"2026-12-16T13:00:00Z"}},
                             {"record":{"text":"I ordered another toy","createdAt":"2026-10-01T12:00:00Z"}}]}
        now=datetime(2026,12,17,tzinfo=timezone.utc)
        result=discover_social(fetch,[],now,"toy")[0]
        self.assertEqual(result["matched_posts"],1)
        self.assertEqual(result["signals"]["Reported purchase"],1)
        self.assertNotIn("I bought the toy",str(result))

    def test_public_api_failure_is_unknown(self):
        def fetch(*args): raise RuntimeError()
        result=discover_social(fetch,[],datetime(2026,12,17,tzinfo=timezone.utc),"toy")[0]
        self.assertIn("Unavailable",result["status"])

if __name__=="__main__":
    unittest.main()
