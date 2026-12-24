"""End-to-end daily refresh pipeline orchestrator."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from .config import load_categories, load_dotenv, load_sources_registry
from .fetcher import SKIP_STATUSES, fetch_all_sources, parse_datetime_utc
from .gtm import annotate_digest_topics
from .store import (
    list_digest_dates,
    load_digest,
    load_last_run_health,
    load_raw,
    load_seen_items,
    load_source_health,
    save_digest,
    save_last_run_health,
    save_raw,
    save_seen_items,
    today_date_str,
)
from .summarizer import summarize_raw_to_digest
from .translator import enrich_digest_translations, is_mostly_chinese


def build_health_summary(
    health_report: list[dict[str, Any]],
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """Aggregate per-category and global source health metrics from a fetch health report."""
    by_cat: dict[str, dict[str, Any]] = {}
    for entry in health_report:
        cid = entry.get("category") or "other"
        bucket = by_cat.setdefault(
            cid,
            {
                "ok_sources": 0,
                "failed_sources": [],
                "paused_sources": [],
                "skipped_sources": 0,
                "active_total": 0,
                "critical_failures": [],
                "item_count": 0,
                "latencies": [],
            },
        )
        status = str(entry.get("status") or "")
        is_critical = entry.get("priority") == "P0" or entry.get("tier") == "T1"
        if entry.get("skipped"):
            if entry.get("auto_paused"):
                bucket["active_total"] += 1
                bucket["paused_sources"].append(entry["name"])
                if is_critical:
                    bucket["critical_failures"].append(entry["name"])
            else:
                bucket["skipped_sources"] += 1
        elif entry.get("ok"):
            bucket["active_total"] += 1
            bucket["ok_sources"] += 1
            bucket["item_count"] += int(entry.get("count", 0))
            if entry.get("latency_ms"):
                bucket["latencies"].append(int(entry["latency_ms"]))
        else:
            bucket["active_total"] += 1
            bucket["failed_sources"].append(entry["name"])
            if entry.get("auto_paused"):
                bucket["paused_sources"].append(entry["name"])
            if is_critical:
                bucket["critical_failures"].append(entry["name"])
            if entry.get("latency_ms"):
                bucket["latencies"].append(int(entry["latency_ms"]))

    cat_summary: dict[str, Any] = {}
    total_active = 0
    total_ok = 0
    total_issues = 0
    all_latencies: list[int] = []
    for cid, b in by_cat.items():
        active = b["active_total"]
        ok_cnt = b["ok_sources"]
        ok_rate = round(ok_cnt / active, 3) if active else 1.0
        issue_names = list(dict.fromkeys(b["failed_sources"] + b["paused_sources"]))
        all_latencies.extend(b["latencies"])
        avg_lat = round(sum(b["latencies"]) / len(b["latencies"])) if b["latencies"] else 0
        total_active += active
        total_ok += ok_cnt
        total_issues += len(issue_names)
        cat_summary[cid] = {
            "status": "degraded" if (b["critical_failures"] and ok_rate < 0.8) else ("warn" if issue_names else "ok"),
            "ok_sources": ok_cnt,
            "active_total": active,
            "ok_rate": ok_rate,
            "avg_latency_ms": avg_lat,
            "item_count": b["item_count"],
            "failed_sources": b["failed_sources"],
            "paused_sources": b["paused_sources"],
            "critical_failures": b["critical_failures"],
            "carried_forward": False,
            "carried_from": None,
        }

    return {
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "total_active": total_active,
        "total_ok": total_ok,
        "total_issues": total_issues,
        "avg_latency_ms": round(sum(all_latencies) / len(all_latencies)) if all_latencies else 0,
        "categories": cat_summary,
        "sources": health_report,
    }


def compute_digest_audit(digest: dict[str, Any] | None, health_summary: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute per-category freshness, citation, and bilingual translation coverage stats."""
    if not digest:
        return {}
    now = datetime.now(timezone.utc)
    cat_health = (health_summary or {}).get("categories", {})
    out: dict[str, Any] = {}
    for cid, cdata in (digest.get("categories") or {}).items():
        items = cdata.get("items") or []
        total = len(items)
        zh_titles = 0
        bilingual_ok = 0
        cites_ok = 0
        fresh_24h = 0
        newest_dt: datetime | None = None
        for item in items:
            title = str(item.get("title") or "").strip()
            summary = str(item.get("summary") or "").strip()
            has_zh_title = is_mostly_chinese(title) or bool(str(item.get("title_zh") or "").strip())
            has_zh_sum = (not summary) or is_mostly_chinese(summary) or bool(str(item.get("summary_zh") or "").strip())
            if has_zh_title:
                zh_titles += 1
            if has_zh_title and has_zh_sum:
                bilingual_ok += 1
            if str(item.get("url") or "").startswith(("http://", "https://")):
                cites_ok += 1
            pub_dt = parse_datetime_utc(item.get("published_at"))
            if pub_dt:
                if newest_dt is None or pub_dt > newest_dt:
                    newest_dt = pub_dt
                if (now - pub_dt).total_seconds() <= 86400:
                    fresh_24h += 1
        newest_age_hours = round(max(0.0, (now - newest_dt).total_seconds() / 3600), 1) if newest_dt else None
        ch = cat_health.get(cid, {})
        out[cid] = {
            "total_items": total,
            "fresh_24h": fresh_24h,
            "newest_age_hours": newest_age_hours,
            "avg_latency_ms": int(ch.get("avg_latency_ms") or 0),
            "chinese_title_cov": f"{zh_titles}/{total}",
            "bilingual_cov": f"{bilingual_ok}/{total}",
            "citation_cov": f"{cites_ok}/{total}",
            "ok_sources": int(ch.get("ok_sources") or 0),
            "active_total": int(ch.get("active_total") or 0),
        }
    return out


def get_current_health_summary() -> dict[str, Any]:
    """Return latest run health summary, or synthesize baseline from config + source_health.json."""
    saved = load_last_run_health()
    if saved and isinstance(saved.get("sources"), list):
        return saved

    registry = load_sources_registry()
    rt_map = load_source_health()
    report: list[dict[str, Any]] = []
    for s in registry.get("sources", []):
        sid = s["id"]
        rt = rt_map.get(sid, {})
        base_status = s.get("status", "active")
        auto_paused = bool(rt.get("auto_paused"))
        if base_status in SKIP_STATUSES:
            report.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "category": s.get("category", ""),
                    "tier": s.get("tier", "T2"),
                    "priority": s.get("priority", "P1"),
                    "status": base_status,
                    "count": 0,
                    "skipped": True,
                    "auto_paused": False,
                    "error": "",
                    "latency_ms": 0,
                }
            )
        elif auto_paused:
            report.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "category": s.get("category", ""),
                    "tier": s.get("tier", "T2"),
                    "priority": s.get("priority", "P1"),
                    "status": "paused",
                    "count": 0,
                    "skipped": True,
                    "auto_paused": True,
                    "error": rt.get("last_error") or "连续失败已触发熔断",
                    "latency_ms": int(rt.get("last_latency_ms", 0)),
                }
            )
        else:
            report.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "category": s.get("category", ""),
                    "tier": s.get("tier", "T2"),
                    "priority": s.get("priority", "P1"),
                    "status": base_status,
                    "count": int(rt.get("last_count", 0)),
                    "ok": True,
                    "auto_paused": False,
                    "error": "",
                    "latency_ms": int(rt.get("last_latency_ms", 0)),
                }
            )
    return build_health_summary(report)


def _find_previous_digest(target_date: str) -> dict[str, Any] | None:
    """Return the most recent existing digest (preferring an earlier date, or same date as fallback)."""
    dates = list_digest_dates()
    for d in dates:
        if d != target_date:
            prev = load_digest(d)
            if prev:
                return prev
    return load_digest(target_date)


def apply_degradation_guard(
    digest: dict[str, Any],
    health_summary: dict[str, Any],
    prev_digest: dict[str, Any] | None,
    category_filter: str | None = None,
) -> dict[str, Any]:
    """Carry forward previous category data when a category suffers critical degradation or 0 items."""
    prev_cats = (prev_digest or {}).get("categories", {})
    prev_date = (prev_digest or {}).get("date")
    cat_health = health_summary.get("categories", {})

    for cid, cdata in digest.get("categories", {}).items():
        if category_filter and category_filter != "all" and cid != category_filter:
            continue
        ch = cat_health.get(cid, {})
        items = cdata.get("items") or []
        prev_cat = prev_cats.get(cid)
        has_prev = bool(prev_cat and (prev_cat.get("items") or []))

        is_critical_degraded = bool(ch.get("critical_failures")) and float(ch.get("ok_rate", 1.0)) < 0.8
        should_carry = has_prev and (len(items) == 0 or is_critical_degraded)

        if should_carry and prev_cat is not None:
            carried = dict(prev_cat)
            meta = {
                "status": "degraded",
                "carried_forward": True,
                "carried_from": prev_date,
                "ok_sources": ch.get("ok_sources", 0),
                "active_total": ch.get("active_total", 0),
                "failed_sources": ch.get("failed_sources", []),
                "paused_sources": ch.get("paused_sources", []),
                "critical_failures": ch.get("critical_failures", []),
            }
            carried["health_meta"] = meta
            digest["categories"][cid] = carried
            if cid in cat_health:
                cat_health[cid]["status"] = "degraded"
                cat_health[cid]["carried_forward"] = True
                cat_health[cid]["carried_from"] = prev_date
        else:
            cdata["health_meta"] = {
                "status": ch.get("status", "ok"),
                "carried_forward": False,
                "carried_from": None,
                "ok_sources": ch.get("ok_sources", 0),
                "active_total": ch.get("active_total", 0),
                "failed_sources": ch.get("failed_sources", []),
                "paused_sources": ch.get("paused_sources", []),
                "critical_failures": ch.get("critical_failures", []),
            }
    return digest


def run_fetch(
    date_str: str | None = None,
    category: str | None = None,
    window_hours: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Fetch sources, merge/deduplicate into `data/raw/YYYY-MM-DD.json`, and update seen state."""
    load_dotenv()
    target_date = date_str or today_date_str()
    hours = window_hours or int(os.environ.get("DAILY_NEWS_WINDOW_HOURS", "48"))
    timeout = int(os.environ.get("DAILY_NEWS_TIMEOUT_SEC", "15"))

    raw_payload = fetch_all_sources(
        category_filter=category,
        window_hours=hours,
        timeout=timeout,
        update_registry=not dry_run,
    )

    if not dry_run:
        # If refreshing a single category, preserve existing items from other categories on the same date
        existing_raw = load_raw(target_date)
        if category and category != "all" and existing_raw:
            kept = [i for i in existing_raw.get("items", []) if i.get("category") != category]
            raw_payload["items"] = raw_payload["items"] + kept
        save_raw(target_date, raw_payload)

        seen = load_seen_items()
        now_iso = datetime.now(timezone.utc).isoformat()
        for item in raw_payload["items"]:
            seen[item["id"]] = {"url": item["url"], "title": item["title"], "seen_at": now_iso}
        save_seen_items(seen)

        health_summary = build_health_summary(raw_payload.get("health", []), fetched_at=raw_payload.get("fetched_at"))
        save_last_run_health(health_summary)

    return {"date": target_date, "raw": raw_payload}


def run_refresh(
    date_str: str | None = None,
    category: str | None = None,
    window_hours: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run fetch + summarize + degradation guard + validate + save."""
    fetch_res = run_fetch(
        date_str=date_str,
        category=category,
        window_hours=window_hours,
        dry_run=dry_run,
    )
    target_date = fetch_res["date"]
    raw_payload = fetch_res["raw"]
    health_summary = build_health_summary(raw_payload.get("health", []), fetched_at=raw_payload.get("fetched_at"))

    if dry_run:
        return {
            "date": target_date,
            "dry_run": True,
            "total_items": len(raw_payload["items"]),
            "health": raw_payload["health"],
            "health_summary": health_summary,
        }

    prev_digest = _find_previous_digest(target_date)
    digest = summarize_raw_to_digest(
        date_str=target_date,
        raw_payload=raw_payload,
        provider=provider,
        model=model,
    )
    digest = enrich_digest_translations(digest, provider=provider, model=model)
    digest = annotate_digest_topics(digest)
    digest = apply_degradation_guard(digest, health_summary, prev_digest, category_filter=category)

    # Preserve untouched categories when refreshing a subset
    if category and category != "all":
        same_day_prev = load_digest(target_date)
        if same_day_prev:
            for cid, cdata in same_day_prev.get("categories", {}).items():
                if cid != category:
                    digest["categories"][cid] = cdata

    save_last_run_health(health_summary)
    saved_path = save_digest(digest)
    counts = {cid: len(cdata.get("items", [])) for cid, cdata in digest.get("categories", {}).items()}
    return {
        "date": target_date,
        "dry_run": False,
        "digest_path": str(saved_path),
        "generator": digest.get("generator"),
        "counts": counts,
        "health": raw_payload["health"],
        "health_summary": health_summary,
    }


def run_summarize_only(
    date_str: str | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Re-summarize an already fetched `data/raw/YYYY-MM-DD.json` file."""
    load_dotenv()
    target_date = date_str or today_date_str()
    raw_payload = load_raw(target_date)
    if raw_payload is None:
        raise FileNotFoundError(f"No raw fetch file found for {target_date}. Run `python cli.py fetch --date {target_date}` first.")
    digest = summarize_raw_to_digest(target_date, raw_payload, provider=provider, model=model)
    digest = enrich_digest_translations(digest, provider=provider, model=model)
    digest = annotate_digest_topics(digest)
    saved_path = save_digest(digest)
    categories = load_categories()
    return {
        "date": target_date,
        "digest_path": str(saved_path),
        "generator": digest.get("generator"),
        "counts": {c.id: len(digest["categories"].get(c.id, {}).get("items", [])) for c in categories},
    }
