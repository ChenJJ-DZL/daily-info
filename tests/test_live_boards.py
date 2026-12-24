import unittest
from datetime import date

from src.rankings import compute_top20_boards
from src.rankings_collector import build_live_boards


def _ended(name: str, sales: float, revenue: float) -> dict:
    return {
        "name": name,
        "launch_date": "2020-01-01",
        "total_sales": sales,
        "total_revenue": revenue,
        "channel_type": "crowdfunding",
        "product_status": "ended",
    }


def _live(name: str, sales: float, revenue: float) -> dict:
    return {
        "name": name,
        "launch_date": "2026-11-29",
        "total_sales": sales,
        "total_revenue": revenue,
        "channel_type": "crowdfunding",
        "product_status": "live_crowdfunding",
    }


class TestLiveCrowdfundingBoards(unittest.TestCase):
    def test_live_rows_compete_in_global_pool_and_enter_top20_when_large(self) -> None:
        records = [_ended(f"Old {i}", 1000 + i * 10, 1_000_000 + i * 1000) for i in range(5)]
        records.append(_live("Big Live", 50000, 20_000_000))
        res = compute_top20_boards(records, ref_date=date(2026, 12, 22), exclude_non_rule=True)
        total_sales = next(b for b in res["boards"] if b["id"] == "total_sales")
        self.assertEqual(total_sales["items"][0]["name"], "Big Live")
        self.assertEqual(total_sales["items"][0]["product_status"], "live_crowdfunding")
        self.assertEqual(total_sales["live_best"]["rank"], 1)
        self.assertTrue(total_sales["live_best"]["in_top20"])

    def test_live_best_rank_reported_when_below_cutoff(self) -> None:
        records = [_ended(f"Old {i}", 50000 + i * 100, 5_000_000 + i * 1000) for i in range(25)]
        records.append(_live("Small Live", 8199, 16_919_304))
        res = compute_top20_boards(records, ref_date=date(2026, 12, 22), exclude_non_rule=True)
        total_sales = next(b for b in res["boards"] if b["id"] == "total_sales")
        self.assertNotIn("Small Live", [x["name"] for x in total_sales["items"]])
        self.assertEqual(total_sales["live_best"]["rank"], 26)
        self.assertFalse(total_sales["live_best"]["in_top20"])
        self.assertEqual(total_sales["live_best"]["pool_size"], 26)
        self.assertEqual(total_sales["live_best"]["title"], "Small Live")

    def test_build_live_boards_returns_two_deduped_boards(self) -> None:
        live_rows = [
            _live("Scoundrels", 8199, 16_919_304),
            _live("Kid", 2983, 5_231_100),
            _live("Drail", 2663, 2_282_000),
        ]
        boards = build_live_boards(live_rows, ref_date=date(2026, 12, 22))
        self.assertEqual([b["id"] for b in boards], ["live_sales", "live_revenue"])
        self.assertEqual([b["metric"] for b in boards], ["sales", "revenue"])
        self.assertEqual(boards[0]["title"], "正在众筹 · 销量排行")
        self.assertEqual(boards[1]["title"], "正在众筹 · 销额排行")
        self.assertEqual([x["name"] for x in boards[0]["items"]], ["Scoundrels", "Kid", "Drail"])
        self.assertEqual([x["name"] for x in boards[1]["items"]], ["Scoundrels", "Kid", "Drail"])
        for b in boards:
            self.assertNotIn("live_best", b)
            self.assertFalse(b["id"].startswith("new_"))


if __name__ == "__main__":
    unittest.main()
