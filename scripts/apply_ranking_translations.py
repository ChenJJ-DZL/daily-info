"""Apply a {original_name: chinese_name} mapping to all ranking items and the translation cache.

Usage:
    python scripts/apply_ranking_translations.py --mapping mapping.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.store import load_rankings, load_translation_cache, save_rankings, save_translation_cache  # noqa: E402
from src.translator import make_translation_key  # noqa: E402

BOARD_GROUPS = ("boards", "boards_canonical", "boards_cn", "boards_live")


def iter_ranking_items(payload: dict):
    for group in BOARD_GROUPS:
        for board in payload.get(group) or []:
            for item in board.get("items") or []:
                yield item
    for block in payload.get("retail_trends") or []:
        for item in block.get("items") or []:
            yield item


def apply_mapping(mapping: dict[str, str]) -> dict:
    clean = {str(k).strip(): str(v).strip() for k, v in mapping.items() if str(k).strip() and str(v).strip()}
    unmatched = set(clean)
    updated_items = 0
    updated_files = []

    rankings_dir = ROOT / "data" / "rankings"
    for path in sorted(rankings_dir.glob("*.json")):
        category = path.stem
        payload = load_rankings(category)
        if not payload:
            continue
        changed = False
        for item in iter_ranking_items(payload):
            name = str(item.get("name") or "").strip()
            if name in clean:
                unmatched.discard(name)
                if item.get("name_zh") != clean[name]:
                    item["name_zh"] = clean[name]
                    changed = True
                    updated_items += 1
        if changed:
            save_rankings(category, payload)
            updated_files.append(category)

    cache = load_translation_cache()
    cache_updates = 0
    for name, zh in clean.items():
        key = make_translation_key(name, "")
        entry = dict(cache.get(key) or {})
        if entry.get("title_zh") != zh:
            entry["title_zh"] = zh
            entry.setdefault("summary_zh", "")
            cache[key] = entry
            cache_updates += 1
    if cache_updates:
        save_translation_cache(cache)

    return {
        "updated_items": updated_items,
        "updated_files": updated_files,
        "cache_updates": cache_updates,
        "unmatched_keys": sorted(unmatched),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply ranking title translations")
    parser.add_argument("--mapping", required=True, help="JSON file: {original: chinese} or {translations: {...}}")
    args = parser.parse_args()
    data = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    mapping = data.get("translations", data) if isinstance(data, dict) else {}
    res = apply_mapping(mapping)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
