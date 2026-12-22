import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from refresh import (
    SHANGHAI,
    canonicalize_url,
    classify_category,
    compute_publish_at,
    dedupe_items,
    make_conclusions,
    make_quality,
    previous_issue_for,
    strip_html,
)


class RefreshPipelineTests(unittest.TestCase):
    def test_canonicalize_removes_tracking_and_fragment(self):
        url = "http://Example.com/news/item/?utm_source=x&a=1&fbclid=y#section"
        self.assertEqual(canonicalize_url(url), "https://example.com/news/item?a=1")

    def test_strip_html_repairs_common_mojibake(self):
        self.assertEqual(strip_html("<p>agentâ€”combining</p>"), "agent—combining")

    def test_classification_uses_headline_context(self):
        source = {"tier": "industry"}
        self.assertEqual(
            classify_category(
                "boardgame",
                source,
                "New Palworld card game booster set announced",
                "It is available at retail next year.",
            ),
            "product",
        )
        self.assertEqual(
            classify_category(
                "furniture",
                source,
                "CPSC announces recall of unsafe mattresses",
                "A company update.",
            ),
            "regulation",
        )
        self.assertEqual(
            classify_category(
                "ai",
                source,
                "Claude Code 2.2 releases new coding agent harness",
                "Details",
            ),
            "harness",
        )

    def test_dedupe_merges_same_url_and_near_identical_headline(self):
        published = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
        base = {
            "title": "Company launches a new mattress collection",
            "details": "A new mattress collection was launched with three models.",
            "sourceUrl": "https://example.com/a",
            "citations": [{"sourceName": "A", "sourceUrl": "https://example.com/a"}],
            "_weight": 90,
            "_published": published,
        }
        duplicate = {
            **base,
            "title": "Company launches new mattress collection",
            "sourceUrl": "https://other.example/b",
            "citations": [{"sourceName": "B", "sourceUrl": "https://other.example/b"}],
            "_weight": 70,
        }
        kept = dedupe_items([base, duplicate])
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(kept[0]["citations"]), 2)

    def test_conclusions_prefer_recent_items(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        recent = {
            "id": "recent",
            "title": "Recent item",
            "summary": "Fresh",
            "_published": datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc),
            "_weight": 80,
            "importance": "worth",
            "citations": [],
        }
        older = {
            "id": "older",
            "title": "Older must-read",
            "summary": "Old",
            "_published": datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc),
            "_weight": 100,
            "importance": "must",
            "citations": [],
        }
        conclusions = make_conclusions([older, recent], now)
        self.assertEqual(conclusions[0]["itemId"], "recent")

    def test_scheduled_publish_targets_same_day_six_am_beijing(self):
        local = datetime(2026, 12, 22, 5, 45, tzinfo=SHANGHAI)
        target = compute_publish_at(local, scheduled=True)
        self.assertEqual(target.astimezone(SHANGHAI).hour, 6)
        self.assertEqual(target.astimezone(SHANGHAI).day, 22)

    def test_previous_issue_kept_until_publish_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "current.json"
            payload = {
                "publishAt": "2026-12-22T22:00:00Z",
                "issue": {"issueId": "new"},
                "previous": {"issueId": "old"},
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            before = datetime(2026, 12, 22, 21, 30, tzinfo=timezone.utc)
            after = datetime(2026, 12, 22, 22, 30, tzinfo=timezone.utc)
            self.assertEqual(previous_issue_for(path, before)["issueId"], "old")
            self.assertEqual(previous_issue_for(path, after)["issueId"], "new")

    def test_critical_source_failure_degrades_even_with_high_success_rate(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        item = {
            "_published": now,
            "sourceTier": "industry",
            "imageUrl": "",
            "title": "中文标题",
            "citations": [{"sourceUrl": "https://example.com"}],
            "sourceUrl": "https://example.com",
        }
        statuses = [
            {
                "id": f"ok-{index}",
                "name": f"OK {index}",
                "ok": True,
                "kept": 1,
                "durationMs": 100,
                "weight": 70,
                "error": "",
            }
            for index in range(9)
        ]
        statuses.append(
            {
                "id": "critical",
                "name": "Critical",
                "ok": False,
                "kept": 0,
                "durationMs": 100,
                "weight": 95,
                "error": "timeout",
            }
        )
        quality = make_quality("boardgame", [item], statuses, now, 72)
        self.assertEqual(quality["status"], "degraded")
        self.assertEqual(len(quality["criticalFailures"]), 1)


if __name__ == "__main__":
    unittest.main()
