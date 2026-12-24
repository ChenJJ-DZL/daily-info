"""Unit tests for fusion upgrades: half-open circuit breaker, degradation guard, SKU dedup, async refresh, and P0 pre-sort."""

from __future__ import annotations

import json
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

from unittest.mock import patch

from src.fetcher import FURNITURE_JOB_RE, NON_RULE_NEWS_RE, _fetch_single_source, _should_probe_paused, parse_feed_xml, parse_json_feed
from src.pipeline import apply_degradation_guard, build_health_summary
from src.rankings import compute_top20_boards
from src.rankings_collector import _normalize_amazon_url, merge_retail_trends_with_fallback
from src.server import DashboardHandler
from src.summarizer import build_prompt_bundle


class TestFusionUpgrades(unittest.TestCase):
    def test_half_open_cooldown_probe(self) -> None:
        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        self.assertFalse(_should_probe_paused({}, 24, now))
        self.assertTrue(_should_probe_paused({"auto_paused": True}, 24, now))
        recent = (now - timedelta(hours=4)).isoformat()
        self.assertFalse(_should_probe_paused({"auto_paused": True, "paused_at": recent}, 24, now))
        expired = (now - timedelta(hours=25)).isoformat()
        self.assertTrue(_should_probe_paused({"auto_paused": True, "paused_at": expired}, 24, now))

    def test_boardgame_non_rule_news_filter(self) -> None:
        self.assertIsNotNone(NON_RULE_NEWS_RE.search("卡游新品奥特曼卡盲盒发售"))
        self.assertIsNotNone(NON_RULE_NEWS_RE.search("PSA 10 sports cards auction record"))
        self.assertIsNotNone(NON_RULE_NEWS_RE.search("Preview: Inhyuk Lee's 'Street-Verse Winter' Variant Covers"))
        self.assertIsNotNone(NON_RULE_NEWS_RE.search("Marvel Comics announces a new graphic novel"))
        self.assertIsNotNone(NON_RULE_NEWS_RE.search("Comics Compendia Continue in Summer 2027"))
        self.assertIsNone(NON_RULE_NEWS_RE.search("Asmodee announces new Euro strategy board game"))

    def test_furniture_recruitment_filter(self) -> None:
        self.assertIsNotNone(FURNITURE_JOB_RE.search("Retail Sales Specialist, City Mattress Job Title: Retail Sales Specialist"))
        self.assertIsNotNone(FURNITURE_JOB_RE.search("Sales Consultant, Mattress Warehouse"))
        self.assertIsNone(FURNITURE_JOB_RE.search("Sleemon launches AI smart mattress at showroom"))

    def test_degradation_guard_carries_forward_on_critical_failure(self) -> None:
        health_report = [
            {"id": "s1", "name": "Core P0", "category": "boardgame", "tier": "T2", "priority": "P0", "status": "paused", "count": 0, "ok": False, "auto_paused": True},
            {"id": "s2", "name": "Core T1", "category": "boardgame", "tier": "T1", "priority": "P1", "status": "paused", "count": 0, "ok": False, "auto_paused": True},
            {"id": "s3", "name": "Minor P1", "category": "boardgame", "tier": "T3", "priority": "P1", "status": "active", "count": 2, "ok": True},
        ]
        summary = build_health_summary(health_report)
        self.assertEqual(summary["categories"]["boardgame"]["status"], "degraded")

        url_old = "https://icv2.com/"
        url_new = "https://www.rascal.news/"
        prev_digest = {
            "date": "2026-12-21",
            "categories": {
                "boardgame": {
                    "label": "桌游资讯",
                    "conclusion_title": "桌游资讯 · 今日结论",
                    "conclusions": [{"index": 1, "text": "上一期完整结论 [1]"}],
                    "citations": [{"id": 1, "title": "Old", "url": url_old, "source": "ICv2"}],
                    "items": [{"id": "old1", "title": "Old", "url": url_old, "source": "ICv2"}],
                }
            },
        }
        new_digest = {
            "date": "2026-12-23",
            "categories": {
                "boardgame": {
                    "label": "桌游资讯",
                    "conclusion_title": "桌游资讯 · 今日结论",
                    "conclusions": [{"index": 1, "text": "残缺结论 [1]"}],
                    "citations": [{"id": 1, "title": "New", "url": url_new, "source": "Minor P1"}],
                    "items": [{"id": "new1", "title": "New", "url": url_new, "source": "Minor P1"}],
                }
            },
        }

        guarded = apply_degradation_guard(new_digest, summary, prev_digest)
        bg = guarded["categories"]["boardgame"]
        self.assertTrue(bg["health_meta"]["carried_forward"])
        self.assertEqual(bg["health_meta"]["carried_from"], "2026-12-21")
        self.assertEqual(bg["items"][0]["id"], "old1")

    def test_ecommerce_sku_deduplication_collapses_tmall_duplicates(self) -> None:
        records = [
            {
                "name": "思骄椰棕垫1.5米",
                "url": "https://detail.tmall.com/item.htm?id=620582274780",
                "platform": "天猫",
                "channel_type": "ecommerce",
                "launch_date": "2020-06-01",
                "sales": 251240,
                "revenue_cny": 50869542.87,
            },
            {
                "name": "思骄椰棕垫家用1.5米",
                "url": "https://detail.tmall.com/item.htm?id=620582274780",
                "platform": "天猫",
                "channel_type": "ecommerce",
                "launch_date": "2020-06-01",
                "sales": 120000,
                "revenue_cny": 24000000.00,
            },
            {
                "name": "另一款床垫",
                "url": "https://detail.tmall.com/item.htm?id=41233159726",
                "platform": "天猫",
                "channel_type": "ecommerce",
                "launch_date": "2020-06-01",
                "sales": 148023,
                "revenue_cny": 35600838.07,
            },
        ]
        result = compute_top20_boards(records, ref_date=date(2026, 12, 23))
        total_sales_items = result["boards"][0]["items"]
        self.assertEqual(len(total_sales_items), 2)
        self.assertEqual(total_sales_items[0]["sales"], 251240.0)

    def test_prompt_bundle_presorts_p0_before_slicing(self) -> None:
        raw_items = [
            {
                "id": f"p1_{i}",
                "title": f"Low {i}",
                "url": "https://arstechnica.com/ai/",
                "source": "Blog",
                "category": "ai",
                "tier": "T3",
                "priority": "P1",
                "published_at": "2026-12-23T01:00:00+00:00",
            }
            for i in range(10)
        ]
        raw_items.append(
            {
                "id": "p0_late",
                "title": "Critical Release",
                "url": "https://openai.com/news/",
                "source": "OpenAI News",
                "category": "ai",
                "tier": "T1",
                "priority": "P0",
                "published_at": "2026-12-23T00:00:00+00:00",
            }
        )
        bundle = build_prompt_bundle("2026-12-23", {"items": raw_items}, max_items_per_cat=3)
        parsed_user = json.loads(bundle["user"])
        ai_cat = next(c for c in parsed_user["categories"] if c["id"] == "ai")
        self.assertEqual(len(ai_cat["raw_items"]), 3)
        self.assertEqual(ai_cat["raw_items"][0]["id"], "p0_late")

    def test_server_exposes_health_summary_and_refresh_status(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = "http://" + f"127.0.0.1:{port}"
            with urlopen(base + "/api/digest", timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("health_summary", data)
                self.assertIn("sources", data["health_summary"])
                self.assertIn("gtm", data)
                self.assertIn("audit", data)

            with urlopen(base + "/api/refresh-status", timeout=5) as resp:
                st = json.loads(resp.read().decode("utf-8"))
                self.assertIn("status", st)
        finally:
            server.shutdown()
            server.server_close()

    def test_polish_translation_and_extractive_localization(self) -> None:
        from src.translator import (
            _extract_clients5_text,
            _localize_extractive_conclusions,
            polish_translation,
            translate_texts_zero_key,
        )

        self.assertEqual(_extract_clients5_text([["桌面游戏\n策略", "en"]]), "桌面游戏\n策略")
        self.assertEqual(_extract_clients5_text(["桌面游戏"]), "桌面游戏")
        self.assertEqual(
            polish_translation("人工智能特工 在棋盘游戏领域发布了一个播客", "Agent AI podcast"),
            "AI 智能体 在桌游领域推出一档播客",
        )
        self.assertIn("Restonic", polish_translation("恢复式推出新品", "Restonic mattress launch"))
        self.assertEqual(
            translate_texts_zero_key(["v2.1.354", "0.181.0-alpha.15", "asgi-gzip 0.4"]),
            ["版本发布 v2.1.354", "版本发布 0.181.0-alpha.15", "版本发布 asgi-gzip 0.4"],
        )

        cat = {
            "citations": [
                {"id": 1, "title": "Sleep Tech Launch", "title_zh": "睡眠科技新品发布", "source": "BedTimes", "item_id": "x1"},
                {"id": 2, "title": "v2.1.354", "title_zh": "", "source": "Claude Code Releases", "item_id": "x2"},
            ],
            "items": [
                {"id": "x1", "title": "Sleep Tech Launch", "title_zh": "睡眠科技新品发布", "summary": "New model.", "summary_zh": "推出全新型号。"},
                {"id": "x2", "title": "v2.1.354", "title_zh": "", "summary": "Added Opus.", "summary_zh": "新增 Opus 模型。"},
            ],
            "conclusions": [
                {"index": 1, "text": "BedTimes：Sleep Tech Launch — New model. [1]"},
                {"index": 2, "text": "Claude Code Releases：v2.1.354 — Added Opus. [2]"},
            ],
        }
        _localize_extractive_conclusions(cat)
        self.assertIn("睡眠科技新品发布", cat["conclusions"][0]["text"])
        self.assertTrue(cat["conclusions"][0]["text"].endswith("[1]"))
        self.assertIn("新增 Opus 模型", cat["conclusions"][1]["text"])

    def test_gtm_topic_classifier_and_review_momentum(self) -> None:
        from src.gtm import build_gtm_for_category, classify_item_topic
        from src.rankings_collector import _build_amazon_review_momentum_block

        tid, tlbl = classify_item_topic("furniture", "CPSC Recall of Sleep Products Mattress")
        self.assertEqual(tid, "regulation")
        self.assertEqual(tlbl, "法规/召回")

        gtm = build_gtm_for_category(
            "furniture",
            {
                "items": [
                    {"id": "1", "title": "CPSC Recall", "title_zh": "CPSC 安全召回", "summary_zh": "合规风险。", "url": "https://example.com/1", "source": "CPSC", "tier": "T1", "priority": "P0"},
                    {"id": "2", "title": "Sleepon Launch", "title_zh": "床垫新品发布", "summary_zh": "高端市场增长。", "url": "https://example.com/2", "source": "ISPA", "tier": "T2", "priority": "P1"},
                ]
            },
            {"boards": [{"id": "total_revenue", "items": [{"name": "Test Bed", "revenue": 1000000, "sales": 500, "url": "https://example.com/b"}]}], "retail_trends": []},
        )
        self.assertIsNotNone(gtm)
        self.assertEqual([l["id"] for l in gtm["layers"]], ["decision", "demand", "competitor", "channel", "brands"])
        self.assertTrue(all(layer.get("detail") for layer in gtm["layers"][:4]))
        decision_layer = next(layer for layer in gtm["layers"] if layer["id"] == "decision")
        self.assertIn("优先机会", decision_layer["detail"])
        self.assertIn("优先风险", decision_layer["detail"])

        rev_block = _build_amazon_review_momentum_block(
            [{"items": [{"rank": 1, "name": "A", "meta": "★4.8 · 12,500评", "url": "https://amazon.com/dp/A"}]}],
            block_id="amazon_boardgame_reviews",
            title="评论热度",
            region="US",
            source_url="https://amazon.com",
        )
        self.assertIsNotNone(rev_block)
        self.assertEqual(rev_block["items"][0]["rank"], 1)

    def test_resilient_xml_json_and_fallback_feed(self) -> None:
        messy_xml = '<?xml version="1.0"?><rss><channel><item><title>BoardGame & Card News</title><link>https://example.com/p?a=1&b=2</link></item></channel></rss>'
        parsed = parse_feed_xml(messy_xml, {"id": "bgw", "name": "BGW", "category": "boardgame", "url": "https://example.com"})
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["title"], "BoardGame & Card News")

        hn_json = '{"hits":[{"objectID":"123","title":"New AI Agent","url":"https://example.com/agent","created_at":"2026-12-23T01:00:00Z","points":99,"num_comments":12}]}'
        hn_items = parse_json_feed(hn_json, {"id": "hn", "name": "HN", "category": "ai", "url": "https://news.ycombinator.com"})
        self.assertEqual(len(hn_items), 1)
        self.assertEqual(hn_items[0]["title"], "New AI Agent")

        bgg_json = '{"posts":[{"title":"Sky 5 Diary","href":"/blog/1/blogpost/9/sky-5","publishdate":"2026-12-22","numcomments":"10","blogger":"<a href=\\"/blog/1?bloggerid=2\\">Mike Belsole</a>"}]}'
        bgg_items = parse_json_feed(bgg_json, {"id": "bgg", "name": "BGG", "category": "boardgame", "url": "https://boardgamegeek.com"})
        self.assertEqual(len(bgg_items), 1)
        self.assertEqual(bgg_items[0]["url"], "https://boardgamegeek.com/blog/1/blogpost/9/sky-5")
        self.assertIn("Mike Belsole", bgg_items[0]["summary"])
        self.assertIn("10 comments", bgg_items[0]["summary"])

        good_rss = '<rss version="2.0"><channel><item><title>Fallback Story</title><link>https://example.com/fb</link></item></channel></rss>'

        def fake_get(url: str, timeout: int = 20, retries: int = 2):
            if "primary-blocked" in url:
                raise RuntimeError("HTTP 403 Forbidden")
            return 200, url, good_rss

        with patch("src.fetcher._http_get_text", side_effect=fake_get):
            res = _fetch_single_source(
                {
                    "id": "bgw",
                    "name": "BGW",
                    "category": "boardgame",
                    "url": "https://example.com",
                    "feed_url": "https://primary-blocked.example/feed",
                    "fallback_feed_url": "https://news.google.com/rss/search?q=bgw",
                }
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["mode"], "fallback_feed")
            self.assertEqual(res["items"][0]["title"], "Fallback Story")


if __name__ == "__main__":
    unittest.main()
