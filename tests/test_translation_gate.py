import unittest

from scripts.export_static import find_untranslated


def _base_payload():
    return {
        "rankings": {
            "boardgame": {
                "boards": [
                    {
                        "id": "total_sales",
                        "items": [{"name": "Exploding Kittens", "name_zh": "炸弹猫"}],
                    }
                ],
                "retail_trends": [
                    {
                        "id": "amazon_us",
                        "items": [{"name": "Candy Land Board Game", "name_zh": "糖果乐园"}],
                    }
                ],
            }
        },
        "digests": {
            "2026-12-22": {
                "categories": {
                    "boardgame": {
                        "items": [
                            {
                                "title": "Lairs",
                                "title_zh": "魔窟巢穴",
                                "summary": "A game about monsters.",
                                "summary_zh": "一款关于怪物的游戏。",
                            }
                        ],
                        "citations": [{"title": "Lairs on BGG", "title_zh": "BGG 上的魔窟巢穴"}],
                    }
                }
            }
        },
    }


class TestTranslationGate(unittest.TestCase):
    def test_fully_translated_payload_passes(self):
        self.assertEqual(find_untranslated(_base_payload()), [])

    def test_chinese_only_text_needs_no_translation(self):
        payload = _base_payload()
        payload["rankings"]["furniture"] = {
            "boards": [{"id": "total_sales", "items": [{"name": "喜临门白骑士plus床垫", "name_zh": ""}]}]
        }
        self.assertEqual(find_untranslated(payload), [])

    def test_missing_ranking_translation_is_reported(self):
        payload = _base_payload()
        payload["rankings"]["boardgame"]["retail_trends"][0]["items"].append(
            {"name": "Herd Mentality Board Game", "name_zh": ""}
        )
        missing = find_untranslated(payload)
        self.assertEqual(len(missing), 1)
        self.assertIn("Herd Mentality", missing[0])

    def test_missing_digest_title_summary_and_citation_are_reported(self):
        payload = _base_payload()
        cat = payload["digests"]["2026-12-22"]["categories"]["boardgame"]
        cat["items"][0]["title_zh"] = ""
        cat["items"][0]["summary_zh"] = ""
        cat["citations"][0]["title_zh"] = ""
        self.assertEqual(len(find_untranslated(payload)), 3)


if __name__ == "__main__":
    unittest.main()
