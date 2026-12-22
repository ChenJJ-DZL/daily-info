import unittest
from datetime import datetime, timezone

from market_data import convert_to_cny, parse_amazon_html, parse_price
from translation import polish_translation


class MarketDataTests(unittest.TestCase):
    def test_price_and_fx_conversion(self):
        amount, currency = parse_price("JPY 4,371")
        self.assertEqual((amount, currency), (4371.0, "JPY"))
        fx = {"ok": True, "rates": {"CNY": 7.0, "USD": 1.0, "JPY": 150.0}}
        self.assertEqual(convert_to_cny(amount, currency, fx), 204.0)

    def test_parse_amazon_card(self):
        html = """
        <div id="gridItemRoot">
          <span class="zg-bdg-text">#2</span>
          <a href="/Example-Product/dp/B000000002"><img alt="Example Board Game" src="https://example.com/img.jpg" /></a>
          <a class="a-link-normal" href="/Example-Product/dp/B000000002">Example Board Game</a>
          <a href="/product-reviews/B000000002" aria-label="4.7 out of 5 stars, 12,345 ratings">4.7</a>
          <span class="a-color-price">$19.99</span>
        </div>
        """
        rows = parse_amazon_html(
            html,
            "https://www.amazon.com/best",
            "retail_rank",
            "Amazon 示例榜",
            datetime(2026, 12, 22, tzinfo=timezone.utc),
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["platformRank"], 2)
        self.assertEqual(row["title"], "Example Board Game")
        self.assertEqual(row["rating"], 4.7)
        self.assertEqual(row["ratingsCount"], 12345)
        self.assertEqual(row["priceCurrency"], "USD")

    def test_translation_glossary(self):
        self.assertEqual(polish_translation("人工智能代理"), "AI 智能体")
        self.assertEqual(polish_translation("棋盘游戏巨头"), "桌游巨头")


if __name__ == "__main__":
    unittest.main()
