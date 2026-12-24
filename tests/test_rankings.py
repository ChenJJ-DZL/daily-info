"""Unit tests for historical & 365-day New TOP20 rankings calculation and import."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src import store
from src.rankings import compute_top20_boards, import_rankings_file


class TestRankings(unittest.TestCase):
    def test_total_and_new_365d_boards(self) -> None:
        records = [
            {"name": "Old Best Seller", "launch_date": "2020-03-01", "total_sales": 50000, "total_revenue": 12000000},
            {"name": "New Hit A", "launch_date": "2026-03-15", "total_sales": 18000, "total_revenue": 9000000},
            {"name": "New Hit B", "launch_date": "2026-10-01", "total_sales": 12000, "total_revenue": 15000000},
            {"name": "Borderline Old", "launch_date": "2025-12-20", "total_sales": 99999, "total_revenue": 99999999},
        ]
        res = compute_top20_boards(records, ref_date=date(2026, 12, 22))
        boards = {b["id"]: b["items"] for b in res["boards"]}

        self.assertEqual(boards["total_sales"][0]["name"], "Borderline Old")
        self.assertEqual(boards["total_revenue"][0]["name"], "Borderline Old")

        # Near-365d new boards must exclude 2020-03-01 and 2025-12-20 (>365 days before 2026-12-22)
        self.assertEqual([x["name"] for x in boards["new_sales"]], ["New Hit A", "New Hit B"])
        self.assertEqual([x["name"] for x in boards["new_revenue"]], ["New Hit B", "New Hit A"])

    def test_import_csv_rankings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_file = tmp_path / "boardgames.csv"
            csv_file.write_text(
                "商品名称,上架日期,销量,销售额,品牌,渠道\n"
                "Game Old,2022-05-01,8000,320000,PubA,Modian\n"
                "Game New,2026-06-01,3000,450000,PubB,Gamefound\n",
                encoding="utf-8",
            )
            with patch.object(store, "DATA_DIR", tmp_path):
                out_path = import_rankings_file(csv_file, category="boardgame", ref_date=date(2026, 12, 22))
                saved = json.loads(out_path.read_text(encoding="utf-8"))
                boards = {b["id"]: b["items"] for b in saved["boards"]}
                self.assertEqual(len(boards["total_sales"]), 2)
                self.assertEqual(len(boards["new_sales"]), 1)
                self.assertEqual(boards["new_sales"][0]["name"], "Game New")

    def test_crowdfunding_currency_canonical_and_exclusion(self) -> None:
        records = [
            {
                "canonical_game_id": "bgg-410201",
                "title": "Scoundrels",
                "platform": "Gamefound",
                "channel_type": "crowdfunding",
                "product_status": "live_crowdfunding",
                "launch_date": "2026-12-01",
                "units_or_backers": 8000,
                "revenue_orig": 2000000,
                "currency_orig": "EUR",
                "rule_category": "Tabletop / Dice / Co-op",
            },
            {
                "canonical_game_id": "bgg-410201",
                "title": "Scoundrels CN",
                "platform": "Modian",
                "channel_type": "crowdfunding",
                "product_status": "ended",
                "launch_date": "2026-11-15",
                "units_or_backers": 1200,
                "revenue_cny": 600000,
                "currency_orig": "CNY",
            },
            {
                "title": "Wooden Organizer Insert for Foo",
                "platform": "Modian",
                "channel_type": "crowdfunding",
                "launch_date": "2026-10-01",
                "units_or_backers": 50000,
                "revenue_cny": 99999999,
            },
        ]
        res = compute_top20_boards(
            records,
            ref_date=date(2026, 12, 22),
            fx_rates={"EUR": 7.2, "CNY": 1.0},
            exclude_non_rule=True,
        )
        boards = {b["id"]: b["items"] for b in res["boards"]}
        # Organizer must be excluded while Scoundrels (with Dice tag) must remain
        names = [x["name"] for x in boards["total_revenue"]]
        self.assertEqual(names, ["Scoundrels", "Scoundrels CN"])
        self.assertAlmostEqual(boards["total_revenue"][0]["revenue_cny"], 14400000.0)
        self.assertEqual(boards["new_sales"][0]["product_status"], "live_crowdfunding")
        # Canonical merge combines both campaigns for bgg-410201
        self.assertEqual(res["merged_canonical_count"], 1)
        canon_rev = {b["id"]: b["items"] for b in res["boards_canonical"]}["total_revenue"]
        self.assertEqual(len(canon_rev), 1)
        self.assertAlmostEqual(canon_rev[0]["revenue_cny"], 15000000.0)
        self.assertEqual(canon_rev[0]["sales"], 9200.0)

    def test_import_user_schema_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            json_file = tmp_path / "cf_records.json"
            json_file.write_text(
                json.dumps(
                    [
                        {
                            "canonical_game_id": "bgg-999",
                            "title": "Dune Expansion",
                            "platform": "Gamefound",
                            "channel_type": "crowdfunding",
                            "product_status": "live_crowdfunding",
                            "launch_date": "2026-12-10",
                            "units_or_backers": 5000,
                            "revenue_orig": 1000000,
                            "currency_orig": "USD",
                            "revenue_cny": 6712000,
                            "source_url": "https://gamefound.com/en/projects/test/dune",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with patch.object(store, "DATA_DIR", tmp_path):
                out_path = import_rankings_file(json_file, category="boardgame", ref_date=date(2026, 12, 22))
                saved = json.loads(out_path.read_text(encoding="utf-8"))
                top_rev = saved["boards"][1]["items"][0]
                self.assertEqual(top_rev["canonical_game_id"], "bgg-999")
                self.assertEqual(top_rev["product_status"], "live_crowdfunding")
                self.assertEqual(top_rev["revenue_cny"], 6712000.0)

    def test_xinwuji_hash_url_dedup_key(self) -> None:
        from src.rankings_collector import _merge_crowdfunding_sources, _slug_from_project_url

        k1 = _slug_from_project_url("https://shop.zhuoyou.com/pc/#/detail?id=3294")
        k2 = _slug_from_project_url("https://shop.zhuoyou.com/pc/#/detail?id=3506")
        self.assertNotEqual(k1, k2)

        merged = _merge_crowdfunding_sources(
            [],
            [],
            [],
            [
                {"title": "Game A", "platform": "新物集", "source_url": "https://shop.zhuoyou.com/pc/#/detail?id=3294", "revenue_orig": 9800000, "units_or_backers": 3100, "product_status": "ended"},
                {"title": "Game B", "platform": "新物集", "source_url": "https://shop.zhuoyou.com/pc/#/detail?id=3506", "revenue_orig": 5900000, "units_or_backers": 2600, "product_status": "ended"},
            ],
        )
        self.assertEqual(len(merged), 2)


if __name__ == "__main__":
    unittest.main()
