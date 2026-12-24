import unittest

from src.rankings_collector import _parse_amazon_bestseller_items

SAMPLE_HTML = """
<div id="gridItemRoot">
  <span class="zg-bdg-text">#1</span>
  <a class="a-link-normal aok-block" href="/img-link"><img src="x.jpg"></a>
  <a class="a-link-normal aok-block" href="/Game-A/dp/B00000TEST/ref=zg_bs">Candy Land Board Game</a>
  <a class="a-link-normal" href="/product-reviews/B00000TEST/ref=zg">4.8 out of 5 stars 38,088</a>
  <span class="a-icon-alt">4.8 out of 5 stars</span>
  <span class="a-size-small">38,088</span>
  <span class="a-size-base a-color-price">$10.49</span>
</div>
<div id="gridItemRoot">
  <span class="zg-bdg-text">#7</span>
  <a class="a-link-normal aok-block" href="/Game-B/dp/B00000NEXT/ref=zg_bs">Blockus Board Game</a>
  <span class="a-icon-alt">5つ星のうち4.5</span>
  <span class="a-size-small">7,990</span>
</div>
"""


class TestAmazonBestsellerParser(unittest.TestCase):
    def test_parses_rank_title_asin_and_meta(self):
        items = _parse_amazon_bestseller_items(SAMPLE_HTML, "https://www.amazon.com/dp/", limit=20)
        self.assertEqual(len(items), 2)
        first = items[0]
        self.assertEqual(first["rank"], 1)
        self.assertEqual(first["name"], "Candy Land Board Game")
        self.assertEqual(first["url"], "https://www.amazon.com/dp/B00000TEST")
        self.assertEqual(first["meta"], "★4.8 · 38,088评")
        self.assertEqual(first["name_zh"], "")

        second = items[1]
        self.assertEqual(second["rank"], 7)
        self.assertEqual(second["url"], "https://www.amazon.com/dp/B00000NEXT")
        self.assertEqual(second["meta"], "★4.5 · 7,990评")

    def test_limit_and_japanese_base_url(self):
        items = _parse_amazon_bestseller_items(SAMPLE_HTML, "https://www.amazon.co.jp/dp/", limit=1)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["url"].startswith("https://www.amazon.co.jp/dp/"))

    def test_empty_html_returns_empty_list(self):
        self.assertEqual(_parse_amazon_bestseller_items("<html>captcha</html>", "https://x/"), [])


if __name__ == "__main__":
    unittest.main()
