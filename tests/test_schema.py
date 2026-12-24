"""Unit tests for digest schema validation, read state persistence, and summarizer fallback."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import store
from src.summarizer import summarize_raw_to_digest
from src.translator import enrich_digest_translations, is_mostly_chinese


class TestSchemaAndStore(unittest.TestCase):
    def test_validate_rejects_dangling_citation(self) -> None:
        bad_digest = {
            "date": "2026-12-22",
            "updated_at": "2026-12-22T12:00:00Z",
            "display_updated_at": "2026年12月22日 12:00",
            "categories": {
                "boardgame": {
                    "label": "桌游资讯",
                    "conclusion_title": "桌游资讯 · 今日结论",
                    "conclusions": [{"index": 1, "text": "某事件进展 [99]"}],
                    "citations": [
                        {
                            "id": 1,
                            "title": "Valid Source",
                            "url": "https://example.com/1",
                            "source": "Example",
                        }
                    ],
                    "items": [],
                }
            },
        }
        errors = store.validate_digest(bad_digest)
        self.assertTrue(any("missing citation [99]" in e for e in errors))

    def test_extractive_summarizer_produces_valid_digest(self) -> None:
        raw_payload = {
            "fetched_at": "2026-12-22T03:00:00Z",
            "items": [
                {
                    "id": "abc123",
                    "title": "Asmodee Q2 Board Game Revenue Climbs 18.4%",
                    "url": "https://boardgamewire.com/asmodee-q2",
                    "source": "BoardGameWire",
                    "source_id": "boardgamewire",
                    "category": "boardgame",
                    "tier": "T2",
                    "priority": "P0",
                    "published_at": "2026-12-22T02:00:00+00:00",
                    "summary": "TCG distribution also grew over 51%.",
                    "tags": ["Watchlist"],
                },
                {
                    "id": "def456",
                    "title": "Sleep Products Safety Standard Update",
                    "url": "https://beddingnewsnow.com/safety",
                    "source": "Bedding News Now",
                    "source_id": "beddingnewsnow",
                    "category": "furniture",
                    "tier": "T2",
                    "priority": "P0",
                    "published_at": "2026-12-22T01:00:00+00:00",
                    "summary": "FR compliance update.",
                    "tags": [],
                },
            ],
        }
        digest = summarize_raw_to_digest("2026-12-22", raw_payload, provider="extractive")
        errors = store.validate_digest(digest)
        self.assertEqual(errors, [])
        self.assertEqual(len(digest["categories"]["boardgame"]["citations"]), 1)
        self.assertEqual(digest["categories"]["ai"]["items"], [])

    def test_read_state_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(store, "DATA_DIR", Path(tmp)):
                state = store.update_read_state(["id1", "id2"], is_read=True)
                self.assertIn("id1", state)
                self.assertIn("id2", state)
                state = store.update_read_state(["id1"], is_read=False)
                self.assertNotIn("id1", state)
                self.assertIn("id2", state)

    def test_bilingual_translation_detection_and_cache(self) -> None:
        self.assertTrue(is_mostly_chinese("金可儿智能睡眠全球1号店在上海启幕"))
        self.assertFalse(is_mostly_chinese("Ares Games Partners with Sorry We Are French"))

        digest = {
            "date": "2026-12-22",
            "updated_at": "2026-12-22T12:00:00Z",
            "display_updated_at": "2026年12月22日 12:00",
            "categories": {
                "boardgame": {
                    "label": "桌游资讯",
                    "conclusion_title": "桌游资讯 · 今日结论",
                    "conclusions": [{"index": 1, "text": "合作新闻 [1]"}],
                    "citations": [
                        {
                            "id": 1,
                            "title": "Ares Games Partners with Sorry We Are French",
                            "url": "https://example.com/1",
                            "source": "ICv2",
                            "item_id": "item-en-1",
                        }
                    ],
                    "items": [
                        {
                            "id": "item-en-1",
                            "title": "Ares Games Partners with Sorry We Are French",
                            "url": "https://example.com/1",
                            "source": "ICv2",
                            "summary": "To release an English edition.",
                        },
                        {
                            "id": "item-zh-1",
                            "title": "国产神明职场肉鸽卡牌开启测试",
                            "url": "https://example.com/2",
                            "source": "机核",
                            "summary": "限时公开测试开启。",
                        },
                    ],
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(store, "DATA_DIR", Path(tmp)), patch(
                "src.translator._translate_free_text", side_effect=lambda txt: f"译:{txt}"
            ):
                enriched = enrich_digest_translations(digest, translator_mode="free")
                items = enriched["categories"]["boardgame"]["items"]
                self.assertEqual(items[0]["title_zh"], "译:Ares Games Partners with Sorry We Are French")
                self.assertEqual(items[0]["summary_zh"], "译:To release an English edition.")
                self.assertNotIn("title_zh", items[1])
                self.assertEqual(
                    enriched["categories"]["boardgame"]["citations"][0]["title_zh"],
                    "译:Ares Games Partners with Sorry We Are French",
                )


if __name__ == "__main__":
    unittest.main()
