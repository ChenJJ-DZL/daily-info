"""Unit tests for RSS/Atom feed parsing and HTTP server API."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from src import server as srv
from src import store
from src.fetcher import canonicalize_url, parse_feed_xml
from scripts.export_static import build_static_bundle

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Boardgame Feed</title>
    <item>
      <title>Asmodee Q2 Update</title>
      <link>https://example.com/news/1?utm_source=rss&amp;utm_medium=feed</link>
      <pubDate>Tue, 22 Dec 2026 02:30:00 GMT</pubDate>
      <description>&lt;p&gt;Strong Q2 growth across tabletop.&lt;/p&gt;</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Test AI Feed</title>
  <entry>
    <title>Open Weights Agent Release</title>
    <link rel="alternate" href="https://example.com/ai/2" />
    <updated>2026-12-22T03:00:00Z</updated>
    <summary>New model benchmark results.</summary>
  </entry>
</feed>
"""


class TestFetcherAndServer(unittest.TestCase):
    def test_beijing_publication_time_helpers(self) -> None:
        utc_value = datetime(2026, 12, 24, 22, 30, tzinfo=timezone.utc)
        self.assertEqual(store.format_display_updated_at(utc_value), "2026年12月25日 06:30")
        self.assertEqual(float(store.BEIJING_TZ.utcoffset(None).total_seconds()), 8 * 3600)

    def test_canonicalize_url_strips_utm(self) -> None:
        clean = canonicalize_url("https://Example.com/post?a=1&utm_source=x&fbclid=y#sec")
        self.assertEqual(clean, "https://example.com/post?a=1")

    def test_parse_rss_and_atom(self) -> None:
        src_rss = {"id": "bgw", "name": "BGW", "category": "boardgame", "url": "https://example.com", "tier": "T2"}
        items_rss = parse_feed_xml(SAMPLE_RSS, src_rss)
        self.assertEqual(len(items_rss), 1)
        self.assertEqual(items_rss[0]["url"], "https://example.com/news/1")
        self.assertEqual(items_rss[0]["summary"], "Strong Q2 growth across tabletop.")

        src_atom = {"id": "ai1", "name": "AI", "category": "ai", "url": "https://example.com", "tier": "T1"}
        items_atom = parse_feed_xml(SAMPLE_ATOM, src_atom)
        self.assertEqual(len(items_atom), 1)
        self.assertEqual(items_atom[0]["title"], "Open Weights Agent Release")

    def test_server_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.object(store, "DATA_DIR", tmp_path):
                digest = {
                    "date": "2026-12-22",
                    "updated_at": "2026-12-22T03:57:00Z",
                    "display_updated_at": "2026年12月22日 11:57",
                    "categories": {
                        "ai": {"label": "AI资讯", "conclusion_title": "AI资讯 · 今日结论", "conclusions": [], "citations": [], "items": []},
                        "furniture": {"label": "家具资讯", "conclusion_title": "家具资讯 · 今日结论", "conclusions": [], "citations": [], "items": []},
                        "boardgame": {
                            "label": "桌游资讯",
                            "conclusion_title": "桌游资讯 · 今日结论",
                            "conclusions": [{"index": 1, "text": "测试结论 [1]"}],
                            "citations": [{"id": 1, "title": "Test Item", "url": "https://example.com/1", "source": "Test", "item_id": "item1"}],
                            "items": [{"id": "item1", "title": "Test Item", "url": "https://example.com/1", "source": "Test"}],
                        },
                    },
                }
                store.save_digest(digest)
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.DashboardHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/digest") as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(data["dates"], ["2026-12-22"])
                    self.assertEqual(data["read_ids"], [])

                    req = Request(
                        f"http://127.0.0.1:{port}/api/read-state",
                        data=json.dumps({"item_ids": ["item1"], "read": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req) as resp:
                        r2 = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(r2["read_ids"], ["item1"])
                finally:
                    httpd.shutdown()
                    httpd.server_close()

    def test_static_export_writes_github_pages_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            summary = build_static_bundle(Path(tmp), max_dates=14)
            self.assertGreaterEqual(summary["digest_count"], 1)
            self.assertTrue((Path(tmp) / "index.html").exists())
            self.assertTrue((Path(tmp) / "data.json").exists())
            self.assertTrue((Path(tmp) / ".nojekyll").exists())
            html = (Path(tmp) / "index.html").read_text(encoding="utf-8")
            self.assertIn("static-adapter.js", html)


if __name__ == "__main__":
    unittest.main()
