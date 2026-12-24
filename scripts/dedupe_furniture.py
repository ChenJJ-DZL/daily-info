"""Deduplicate existing e-commerce SKU duplicates in data/rankings/furniture.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rankings import _dedupe_ecommerce_skus  # noqa: E402


def main() -> int:
    path = ROOT / "data" / "rankings" / "furniture.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    removed = 0
    for board in data.get("boards", []):
        orig = board.get("items", [])
        deduped = _dedupe_ecommerce_skus(orig)
        metric = board.get("metric", "sales")
        secondary = "revenue" if metric == "sales" else "sales"
        deduped.sort(key=lambda x: (x.get(metric, 0), x.get(secondary, 0)), reverse=True)
        for idx, item in enumerate(deduped, start=1):
            item["rank"] = idx
        removed += len(orig) - len(deduped)
        board["items"] = deduped
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Removed {removed} duplicate SKU rows across {len(data.get('boards', []))} boards")
    for b in data.get("boards", []):
        top3 = [(i["rank"], i.get("brand", ""), i.get("sales", 0)) for i in b["items"][:3]]
        print(f"  {b['id']}: len={len(b['items'])}, top3={top3}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
