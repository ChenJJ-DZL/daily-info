"""Persistence layer for digests, raw fetches, read state, and validation."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CITE_RE = re.compile(r"\[(\d+)\]")
BEIJING_TZ = timezone(timedelta(hours=8))


def _ensure_dirs() -> None:
    for sub in ("raw", "digests", "state", "rankings"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)


def today_date_str() -> str:
    """Return YYYY-MM-DD in Beijing time (matches the publication schedule)."""
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def format_display_updated_at(dt: datetime | None = None) -> str:
    """Format timestamp to match Muse UI (`YYYY年MM月DD日 HH:MM`) in Beijing time."""
    now = dt or datetime.now(BEIJING_TZ)
    if now.tzinfo is not None:
        now = now.astimezone(BEIJING_TZ)
    return now.strftime("%Y年%m月%d日 %H:%M")


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_digest_dates() -> list[str]:
    """Return available digest dates sorted newest-first."""
    _ensure_dirs()
    digests_dir = DATA_DIR / "digests"
    dates = [p.stem for p in digests_dir.glob("*.json") if DATE_RE.match(p.stem)]
    return sorted(dates, reverse=True)


def load_digest(date_str: str | None = None) -> dict[str, Any] | None:
    """Load digest JSON for `date_str` (or latest available digest if omitted)."""
    _ensure_dirs()
    target_date = date_str or (list_digest_dates()[0] if list_digest_dates() else None)
    if not target_date or not DATE_RE.match(target_date):
        return None
    path = DATA_DIR / "digests" / f"{target_date}.json"
    return _read_json(path, None)


def save_digest(digest: dict[str, Any]) -> Path:
    """Validate and save digest JSON to `data/digests/YYYY-MM-DD.json`."""
    errors = validate_digest(digest)
    if errors:
        raise ValueError("Invalid digest payload: " + "; ".join(errors))
    _ensure_dirs()
    path = DATA_DIR / "digests" / f"{digest['date']}.json"
    _write_json(path, digest)
    return path


def load_raw(date_str: str) -> dict[str, Any] | None:
    """Load raw fetched payload for `date_str`."""
    _ensure_dirs()
    return _read_json(DATA_DIR / "raw" / f"{date_str}.json", None)


def save_raw(date_str: str, payload: dict[str, Any]) -> Path:
    """Persist raw fetched payload for `date_str`."""
    _ensure_dirs()
    path = DATA_DIR / "raw" / f"{date_str}.json"
    _write_json(path, payload)
    return path


def load_read_state() -> dict[str, str]:
    """Return mapping of read `item_id` -> ISO timestamp."""
    _ensure_dirs()
    data = _read_json(DATA_DIR / "state" / "read_state.json", {"read": {}})
    read_map = data.get("read", {})
    return read_map if isinstance(read_map, dict) else {}


def update_read_state(item_ids: list[str], is_read: bool = True) -> dict[str, str]:
    """Mark one or more item IDs as read or unread and persist atomically."""
    _ensure_dirs()
    state = load_read_state()
    now_iso = datetime.now(timezone.utc).isoformat()
    for item_id in item_ids:
        key = str(item_id).strip()
        if not key:
            continue
        if is_read:
            state[key] = now_iso
        else:
            state.pop(key, None)
    _write_json(DATA_DIR / "state" / "read_state.json", {"read": state})
    return state


def load_seen_items() -> dict[str, dict[str, str]]:
    """Load 30-day deduplication store keyed by canonical item ID."""
    _ensure_dirs()
    data = _read_json(DATA_DIR / "state" / "seen_items.json", {"items": {}})
    items = data.get("items", {})
    return items if isinstance(items, dict) else {}


def save_seen_items(items: dict[str, dict[str, str]], keep_days: int = 30) -> None:
    """Prune stale entries beyond `keep_days` and save deduplication store."""
    _ensure_dirs()
    now = datetime.now(timezone.utc)
    pruned: dict[str, dict[str, str]] = {}
    for key, meta in items.items():
        seen_at = meta.get("seen_at", "")
        try:
            dt = datetime.fromisoformat(seen_at.replace("Z", "+00:00"))
            if (now - dt).days <= keep_days:
                pruned[key] = meta
        except ValueError:
            pruned[key] = meta
    _write_json(DATA_DIR / "state" / "seen_items.json", {"items": pruned})


def load_source_health() -> dict[str, dict[str, Any]]:
    """Load runtime source failure counts and discovered feed overrides."""
    _ensure_dirs()
    data = _read_json(DATA_DIR / "state" / "source_health.json", {"sources": {}})
    sources = data.get("sources", {})
    return sources if isinstance(sources, dict) else {}


def save_source_health(health_map: dict[str, dict[str, Any]]) -> None:
    """Persist runtime source health state separately from tracked config YAML."""
    _ensure_dirs()
    _write_json(DATA_DIR / "state" / "source_health.json", {"sources": health_map})


def load_last_run_health() -> dict[str, Any] | None:
    """Load the most recent fetch/refresh health snapshot for UI display."""
    _ensure_dirs()
    return _read_json(DATA_DIR / "state" / "last_run_health.json", None)


def save_last_run_health(payload: dict[str, Any]) -> Path:
    """Persist the latest fetch/refresh health snapshot for UI & static export."""
    _ensure_dirs()
    path = DATA_DIR / "state" / "last_run_health.json"
    _write_json(path, payload)
    return path


def load_translation_cache() -> dict[str, dict[str, str]]:
    """Load cached Chinese translations keyed by content hash."""
    _ensure_dirs()
    data = _read_json(DATA_DIR / "state" / "translation_cache.json", {"translations": {}})
    mapping = data.get("translations", {})
    return mapping if isinstance(mapping, dict) else {}


def save_translation_cache(cache_map: dict[str, dict[str, str]]) -> None:
    """Persist translation cache to avoid duplicate translation calls across refreshes."""
    _ensure_dirs()
    _write_json(DATA_DIR / "state" / "translation_cache.json", {"translations": cache_map})


def load_rankings(category: str) -> dict[str, Any] | None:
    """Load persisted 4-board TOP20 rankings for a category if available."""
    _ensure_dirs()
    return _read_json(DATA_DIR / "rankings" / f"{category}.json", None)


def save_rankings(category: str, payload: dict[str, Any]) -> Path:
    """Save 4-board TOP20 rankings JSON to `data/rankings/<category>.json`."""
    _ensure_dirs()
    path = DATA_DIR / "rankings" / f"{category}.json"
    _write_json(path, payload)
    return path


def validate_digest(digest: Any) -> list[str]:
    """Validate structure and citation integrity of a digest dictionary."""
    errors: list[str] = []
    if not isinstance(digest, dict):
        return ["Digest root must be a JSON object"]

    for field in ("date", "updated_at", "display_updated_at", "categories"):
        if field not in digest:
            errors.append(f"Missing top-level field: {field}")

    date_val = str(digest.get("date", ""))
    if not DATE_RE.match(date_val):
        errors.append(f"Invalid date format '{date_val}', expected YYYY-MM-DD")

    categories = digest.get("categories")
    if not isinstance(categories, dict) or not categories:
        errors.append("'categories' must be a non-empty object")
        return errors

    for cat_id, cat_data in categories.items():
        if not isinstance(cat_data, dict):
            errors.append(f"Category '{cat_id}' must be an object")
            continue
        for req in ("label", "conclusion_title", "conclusions", "citations", "items"):
            if req not in cat_data:
                errors.append(f"Category '{cat_id}' missing field '{req}'")

        citations = cat_data.get("citations", [])
        cite_ids: set[int] = set()
        if not isinstance(citations, list):
            errors.append(f"Category '{cat_id}.citations' must be a list")
        else:
            for c in citations:
                cid = c.get("id")
                url = str(c.get("url", ""))
                if not isinstance(cid, int) or cid < 1:
                    errors.append(f"Category '{cat_id}' citation has invalid id: {cid}")
                else:
                    cite_ids.add(cid)
                if not url.startswith(("http://", "https://")):
                    errors.append(f"Category '{cat_id}' citation [{cid}] has invalid url: {url}")

        conclusions = cat_data.get("conclusions", [])
        if not isinstance(conclusions, list):
            errors.append(f"Category '{cat_id}.conclusions' must be a list")
        else:
            for bullet in conclusions:
                text = str(bullet.get("text", ""))
                for ref in CITE_RE.findall(text):
                    ref_id = int(ref)
                    if ref_id not in cite_ids:
                        errors.append(
                            f"Category '{cat_id}' conclusion references missing citation [{ref_id}]"
                        )

        items = cat_data.get("items", [])
        if not isinstance(items, list):
            errors.append(f"Category '{cat_id}.items' must be a list")
        else:
            for idx, item in enumerate(items):
                if not item.get("id") or not item.get("title"):
                    errors.append(f"Category '{cat_id}.items[{idx}]' missing id or title")
                url = str(item.get("url", ""))
                if not url.startswith(("http://", "https://")):
                    errors.append(f"Category '{cat_id}.items[{idx}]' invalid url: {url}")

    return errors
