"""Command-line entry point for fetching, summarizing, validating, and serving the dashboard."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from src.config import load_dotenv
from src.pipeline import run_fetch, run_refresh, run_summarize_only
from src.rankings import import_rankings_file
from src.server import serve_dashboard
from src.store import load_digest, load_raw, save_digest, today_date_str, validate_digest
from src.summarizer import build_prompt_bundle
from src.translator import enrich_digest_translations


def _print_health(health: list[dict]) -> None:
    ok_count = sum(1 for h in health if h.get("ok"))
    skip_count = sum(1 for h in health if h.get("skipped"))
    fail_list = [h for h in health if not h.get("ok") and not h.get("skipped")]
    print(f"\nSource Health: {ok_count} OK, {len(fail_list)} failed, {skip_count} skipped")
    for h in health:
        if h.get("skipped"):
            mark = f"SKIP({h.get('status')})"
        elif h.get("ok"):
            mark = f"OK ({h.get('count', 0)} items)"
        else:
            mark = f"FAIL ({h.get('error')})"
        print(f"  - [{h['id']}] {h['name']}: {mark}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv()
    parser = argparse.ArgumentParser(description="Daily News Dashboard CLI (Model & Harness Agnostic)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch raw articles into data/raw/YYYY-MM-DD.json")
    p_fetch.add_argument("--date", default=None)
    p_fetch.add_argument("--category", default="all")
    p_fetch.add_argument("--hours", type=int, default=None)
    p_fetch.add_argument("--dry-run", action="store_true")

    p_sum = sub.add_parser("summarize", help="Summarize existing data/raw/YYYY-MM-DD.json into a digest")
    p_sum.add_argument("--date", default=None)
    p_sum.add_argument("--provider", default=None)
    p_sum.add_argument("--model", default=None)

    p_ref = sub.add_parser("refresh", help="Fetch and summarize end-to-end")
    p_ref.add_argument("--date", default=None)
    p_ref.add_argument("--category", default="all")
    p_ref.add_argument("--hours", type=int, default=None)
    p_ref.add_argument("--provider", default=None)
    p_ref.add_argument("--model", default=None)
    p_ref.add_argument("--dry-run", action="store_true")

    p_exp = sub.add_parser("export-prompt", help="Export prompt + raw items JSON for any AI agent harness")
    p_exp.add_argument("--date", default=None)
    p_exp.add_argument("--out", default=None)

    p_val = sub.add_parser("validate", help="Validate digest JSON structure and citation links")
    p_val.add_argument("--date", default=None)
    p_val.add_argument("--file", default=None)

    p_tr = sub.add_parser("translate", help="Enrich non-Chinese digest items with Chinese translations")
    p_tr.add_argument("--date", default=None)
    p_tr.add_argument("--provider", default=None)
    p_tr.add_argument("--model", default=None)
    p_tr.add_argument("--mode", default=None, help="auto | llm | free | none")

    p_rk = sub.add_parser("import-rankings", help="Import historical & 365d-new TOP20 rankings from JSON/CSV/XLSX")
    p_rk.add_argument("--category", required=True, choices=["furniture", "boardgame"])
    p_rk.add_argument("--file", required=True)
    p_rk.add_argument("--sheet", default=None)
    p_rk.add_argument("--date", default=None, help="Reference YYYY-MM-DD date for 365d window")
    p_rk.add_argument("--note", default="")

    p_frk = sub.add_parser("fetch-rankings", help="Fetch live boardgame/furniture free rankings & retail trends")
    p_frk.add_argument("--category", default="all", choices=["all", "boardgame", "furniture"])
    p_frk.add_argument("--date", default=None, help="Reference YYYY-MM-DD date for 365d window")

    p_exp_static = sub.add_parser("export-static", help="Export static dashboard bundle with strict translation gate")
    p_exp_static.add_argument("--out", required=True, help="Target output directory")
    p_exp_static.add_argument("--max-dates", type=int, default=14)

    p_srv = sub.add_parser("serve", help="Start local web dashboard server")
    p_srv.add_argument("--host", default=os.environ.get("DAILY_NEWS_HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.environ.get("DAILY_NEWS_PORT", "8787")))
    p_srv.add_argument("--open", action="store_true", help="Open dashboard URL in default browser")

    args = parser.parse_args(argv)

    if args.cmd == "fetch":
        res = run_fetch(date_str=args.date, category=args.category, window_hours=args.hours, dry_run=args.dry_run)
        print(f"Fetched {len(res['raw']['items'])} items for {res['date']} (dry_run={args.dry_run})")
        _print_health(res["raw"]["health"])
        return 0

    if args.cmd == "summarize":
        res = run_summarize_only(date_str=args.date, provider=args.provider, model=args.model)
        print(f"Saved digest: {res['digest_path']} using {res['generator']}")
        print(f"Category item counts: {res['counts']}")
        return 0

    if args.cmd == "refresh":
        res = run_refresh(
            date_str=args.date,
            category=args.category,
            window_hours=args.hours,
            provider=args.provider,
            model=args.model,
            dry_run=args.dry_run,
        )
        if res.get("dry_run"):
            print(f"[DRY-RUN] {res['date']}: collected {res['total_items']} items across sources")
        else:
            print(f"Saved digest: {res['digest_path']} using {res['generator']}")
            print(f"Category item counts: {res['counts']}")
        _print_health(res["health"])
        return 0

    if args.cmd == "export-prompt":
        target_date = args.date or today_date_str()
        raw_payload = load_raw(target_date)
        if raw_payload is None:
            print(f"No raw payload found for {target_date}. Run `python cli.py fetch --date {target_date}` first.", file=sys.stderr)
            return 1
        bundle = build_prompt_bundle(target_date, raw_payload)
        out_text = json.dumps(bundle, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(out_text, encoding="utf-8")
            print(f"Exported prompt bundle to {args.out}")
        else:
            print(out_text)
        return 0

    if args.cmd == "validate":
        if args.file:
            payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
        else:
            payload = load_digest(args.date)
        if payload is None:
            print("Digest not found.", file=sys.stderr)
            return 1
        errors = validate_digest(payload)
        if errors:
            print("Validation FAILED:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print(f"Validation PASSED for digest {payload.get('date')}")
        return 0

    if args.cmd == "translate":
        target_date = args.date or today_date_str()
        payload = load_digest(target_date)
        if payload is None:
            print(f"Digest not found for {target_date}.", file=sys.stderr)
            return 1
        enriched = enrich_digest_translations(payload, provider=args.provider, model=args.model, translator_mode=args.mode)
        saved_path = save_digest(enriched)
        print(f"Translated and saved digest: {saved_path}")
        return 0

    if args.cmd == "import-rankings":
        from datetime import date as _date

        ref_dt = _date.fromisoformat(args.date) if args.date else None
        saved_path = import_rankings_file(
            Path(args.file),
            category=args.category,
            sheet_name=args.sheet,
            ref_date=ref_dt,
            source_note=args.note,
        )
        print(f"Imported TOP20 rankings for '{args.category}': {saved_path}")
        return 0

    if args.cmd == "fetch-rankings":
        from datetime import date as _date
        from src.rankings_collector import refresh_boardgame_rankings, refresh_furniture_retail_trends

        ref_dt = _date.fromisoformat(args.date) if args.date else None
        if args.category in ("all", "boardgame"):
            saved_path, payload = refresh_boardgame_rankings(ref_date=ref_dt)
            counts = {b["id"]: len(b["items"]) for b in payload.get("boards", [])}
            print(f"Fetched live boardgame rankings -> {saved_path}: {counts}")
        if args.category in ("all", "furniture"):
            saved_path, payload = refresh_furniture_retail_trends()
            trend_counts = {t["id"]: len(t.get("items") or []) for t in payload.get("retail_trends", []) if t.get("id") != "furniture_caliber_note"}
            print(f"Fetched live furniture retail trends -> {saved_path}: {trend_counts}")
        return 0

    if args.cmd == "export-static":
        from scripts.export_static import build_static_bundle

        summary = build_static_bundle(Path(args.out), max_dates=args.max_dates)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "serve":
        serve_dashboard(host=args.host, port=args.port, open_browser=args.open)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
