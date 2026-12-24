"""Historical & 365-day New TOP20 rankings builder, normalizer, and CSV/JSON/Excel importer."""

from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests

from .store import load_rankings, save_rankings

BOARD_SPECS = [
    ("total_sales", "total 销量排行", "上市至今累计销量 TOP20", "sales"),
    ("total_revenue", "total 销额排行", "上市至今累计销额 TOP20", "revenue"),
    ("new_sales", "New 销量排行", "近 365 天上市新品销量 TOP20", "sales"),
    ("new_revenue", "New 销额排行", "近 365 天上市新品销额 TOP20", "revenue"),
]

# Fallback exchange rates to CNY (updated from live rates when reachable).
DEFAULT_FX_TO_CNY: dict[str, float] = {
    "CNY": 1.0,
    "RMB": 1.0,
    "USD": 6.712,
    "EUR": 7.179,
    "GBP": 8.575,
    "CAD": 4.666,
    "AUD": 4.348,
    "JPY": 0.0415,
    "TWD": 0.2026,
    "HKD": 0.8571,
    "PLN": 1.6165,
    "SEK": 0.6374,
}

CURRENCY_ALIASES: dict[str, str] = {
    "CNY": "CNY",
    "RMB": "CNY",
    "¥": "CNY",
    "￥": "CNY",
    "元": "CNY",
    "USD": "USD",
    "$": "USD",
    "US$": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "GBP": "GBP",
    "£": "GBP",
    "CAD": "CAD",
    "CA$": "CAD",
    "C$": "CAD",
    "AUD": "AUD",
    "A$": "AUD",
    "AU$": "AUD",
    "JPY": "JPY",
    "JP¥": "JPY",
    "TWD": "TWD",
    "NT$": "TWD",
    "HKD": "HKD",
    "HK$": "HKD",
    "PLN": "PLN",
    "ZŁ": "PLN",
    "SEK": "SEK",
    "KR": "SEK",
}

NON_RULE_TABLETOP_RE = re.compile(
    r"(专属收纳|收纳盒|收纳大盒|牌套|卡垫|卡砖|卡牌收集册|卡册|亚克力立牌|设定集|原画集|画集|"
    r"\bstl\b|3d[\s-]?print(?:able)?|dice\s+(?:tray|tower|set|bag|vault)|metal\s+(?:dice|coins?)|"
    r"card\s+sleeves?|playmat\s+collection|organizer|insert\s+for|art\s*book|novel|hardcover\s+comic|"
    r"plush(?:ie)?|enamel\s+pin|blind\s+box|盲盒|周边挂件)",
    re.I,
)


def normalize_currency_code(raw: Any, default: str = "CNY") -> str:
    """Normalize currency code or symbol (`USD`, `€`, `$`, `¥`) into ISO code."""
    text = str(raw or "").strip().upper()
    if not text:
        return default
    return CURRENCY_ALIASES.get(text, text if len(text) == 3 and text.isalpha() else default)


def fetch_fx_rates_to_cny(timeout: int = 6) -> tuple[dict[str, float], str]:
    """Fetch live foreign-to-CNY spot rates with deterministic fallback if offline."""
    rates = dict(DEFAULT_FX_TO_CNY)
    try:
        resp = requests.get("https://open.er-api.com/v6/latest/CNY", timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        raw_rates = payload.get("rates") or {}
        for code in ("USD", "EUR", "GBP", "CAD", "AUD", "JPY", "TWD", "HKD", "PLN", "SEK"):
            val = float(raw_rates.get(code) or 0)
            if val > 0:
                rates[code] = round(1.0 / val, 4)
        updated = str(payload.get("time_last_update_utc") or "")[:16] or "live"
        return rates, updated
    except Exception:
        return rates, "fallback"


def parse_launch_date(raw: Any) -> date | None:
    """Parse YYYY-MM-DD, YYYY/MM/DD, YYYY-MM, or YYYYMM launch strings into a `date`."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, int):
        raw = str(raw)
    text = str(raw).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            pass
    m = re.match(r"^(\d{4})[-/.](\d{1,2})$", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    m_compact = re.match(r"^(\d{4})(\d{2})$", text)
    if m_compact:
        return date(int(m_compact.group(1)), int(m_compact.group(2)), 1)
    return None


def _to_number(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[,￥$€£¥\s]", "", str(val))
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "是")


def _clean_url(raw: Any) -> str:
    url = str(raw or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    return re.sub(r"^(https?://[^/:]+):443(/|$)", r"\1\2", url)


def is_excluded_tabletop_record(record: dict[str, Any]) -> bool:
    """Reject non-rule tabletop accessories, organizers, blind boxes, STL, and pure merch."""
    cat_hint = str(record.get("_tta_category") or record.get("rule_category") or "").strip().lower()
    if cat_hint in ("accessory", "accessories", "other", "comics", "books", "art"):
        return True
    title = str(record.get("title") or record.get("name") or "").strip()
    title_zh = str(record.get("name_zh") or "").strip()
    return bool(NON_RULE_TABLETOP_RE.search(f"{title} {title_zh}"))


def _normalize_record(
    r: dict[str, Any],
    anchor: date,
    fx_rates: dict[str, float],
) -> dict[str, Any] | None:
    title = str(r.get("title") or r.get("name") or "").strip()
    if not title:
        return None

    ldate = parse_launch_date(r.get("launch_date"))
    edate = parse_launch_date(r.get("end_date"))
    status = str(r.get("product_status") or "").strip()
    is_live = status == "live_crowdfunding"
    launch_recent = ldate is not None and 0 <= (anchor - ldate).days <= 365
    end_recent = edate is not None and 0 <= (anchor - edate).days <= 365
    is_new = is_live or launch_recent or end_recent

    channel_type = str(r.get("channel_type") or "").strip()
    currency_orig = normalize_currency_code(r.get("currency_orig"), default="CNY")

    raw_rev_cny = _to_number(r.get("revenue_cny"))
    raw_rev_orig = _to_number(r.get("revenue_orig"))
    legacy_rev = _to_number(r.get("total_revenue", r.get("revenue", 0)))

    if raw_rev_cny > 0:
        revenue_cny = raw_rev_cny
        revenue_orig = raw_rev_orig if raw_rev_orig > 0 else raw_rev_cny
    elif raw_rev_orig > 0:
        revenue_orig = raw_rev_orig
        revenue_cny = raw_rev_orig * fx_rates.get(currency_orig, 1.0)
    else:
        revenue_orig = legacy_rev
        revenue_cny = legacy_rev * fx_rates.get(currency_orig, 1.0)

    units_or_backers = _to_number(r.get("units_or_backers", r.get("total_sales", r.get("sales", 0))))
    units_label = str(r.get("units_label") or ("支持人数" if channel_type == "crowdfunding" else "销量")).strip()
    url = _clean_url(r.get("source_url") or r.get("url"))

    return {
        "canonical_game_id": str(r.get("canonical_game_id") or "").strip(),
        "name": title,
        "title": title,
        "name_zh": str(r.get("name_zh") or "").strip(),
        "url": url,
        "source_url": url,
        "brand": str(r.get("brand") or r.get("creator") or "").strip(),
        "region": str(r.get("region") or "").strip(),
        "platform": str(r.get("platform") or "").strip(),
        "channel_type": channel_type,
        "product_status": status,
        "launch_date": ldate.isoformat() if ldate else str(r.get("launch_date") or "").strip(),
        "end_date": edate.isoformat() if edate else str(r.get("end_date") or "").strip(),
        "metric_basis": str(r.get("metric_basis") or ("pledge_exact" if channel_type == "crowdfunding" else "")).strip(),
        "units_or_backers": round(units_or_backers, 2),
        "units_label": units_label,
        "sales": round(units_or_backers, 2),
        "revenue_orig": round(revenue_orig, 2),
        "currency_orig": currency_orig,
        "revenue_cny": round(revenue_cny, 2),
        "revenue": round(revenue_cny, 2),
        "includes_late_pledge": bool(r.get("includes_late_pledge")),
        "rule_category": str(r.get("rule_category") or "").strip(),
        "is_new_365d": is_new,
    }


def _build_boards_from_pool(
    pool_all: list[dict[str, Any]],
    pool_new: list[dict[str, Any]],
    caliber_note: str = "",
) -> list[dict[str, Any]]:
    boards: list[dict[str, Any]] = []
    for key, title, subtitle, metric in BOARD_SPECS:
        pool = pool_new if key.startswith("new_") else pool_all
        secondary = "revenue" if metric == "sales" else "sales"
        ranked_all = sorted(pool, key=lambda x: (x[metric], x[secondary]), reverse=True)
        ranked = ranked_all[:20]
        rows = [{**item, "rank": idx} for idx, item in enumerate(ranked, start=1)]
        sub = f"{subtitle} · {caliber_note}" if caliber_note and rows and caliber_note not in subtitle else subtitle
        board_obj: dict[str, Any] = {"id": key, "title": title, "subtitle": sub, "metric": metric, "items": rows}

        # Live crowdfunding campaigns compete in the same pool; expose their best rank
        # even when they fall below the TOP20 cutoff so the pool composition is transparent.
        for idx, item in enumerate(ranked_all, start=1):
            if item.get("product_status") == "live_crowdfunding":
                board_obj["live_best"] = {
                    "rank": idx,
                    "title": item.get("title") or item.get("name") or "",
                    "name_zh": item.get("name_zh") or "",
                    "value": round(float(item.get(metric) or 0), 2),
                    "pool_size": len(ranked_all),
                    "in_top20": idx <= 20,
                }
                break
        boards.append(board_obj)
    return boards


def _aggregate_by_canonical(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge multi-platform campaigns sharing the same explicit `canonical_game_id`."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for idx, item in enumerate(items):
        gid = item.get("canonical_game_id") or f"__single_{idx}"
        groups.setdefault(gid, []).append(item)

    merged: list[dict[str, Any]] = []
    for gid, grp in groups.items():
        if len(grp) == 1 or gid.startswith("__single_"):
            merged.extend(grp)
            continue
        primary = max(grp, key=lambda x: x["revenue"])
        platforms = " + ".join(dict.fromkeys(x["platform"] for x in grp if x.get("platform")))
        regions = " / ".join(dict.fromkeys(x["region"] for x in grp if x.get("region")))
        has_live = any(x.get("product_status") == "live_crowdfunding" for x in grp)
        dates = [x["launch_date"] for x in grp if x.get("launch_date")]
        merged.append(
            {
                **primary,
                "platform": platforms or primary["platform"],
                "region": regions or primary["region"],
                "product_status": "live_crowdfunding" if has_live else primary["product_status"],
                "launch_date": max(dates) if dates else primary["launch_date"],
                "sales": round(sum(x["sales"] for x in grp), 2),
                "units_or_backers": round(sum(x["units_or_backers"] for x in grp), 2),
                "revenue": round(sum(x["revenue"] for x in grp), 2),
                "revenue_cny": round(sum(x["revenue_cny"] for x in grp), 2),
                "merged_campaigns": len(grp),
            }
        )
    return merged


def _ecommerce_sku_key(item: dict[str, Any]) -> str | None:
    """Extract canonical platform SKU key for e-commerce deduplication (Tmall/Taobao/JD/Amazon/Douyin)."""
    if item.get("channel_type") == "crowdfunding":
        return None
    url = str(item.get("source_url") or item.get("url") or "").strip().lower()
    if not url:
        return None
    m_tm = re.search(r"(?:tmall\.com|taobao\.com)/.*?[?&]id=(\d+)", url)
    if m_tm:
        return f"tmall:{m_tm.group(1)}"
    m_jd = re.search(r"item\.jd\.com/(\d+)\.html", url)
    if m_jd:
        return f"jd:{m_jd.group(1)}"
    m_amz = re.search(r"amazon\.[a-z.]+/(?:.*/)?dp/([a-z0-9]{10})", url)
    if m_amz:
        return f"amazon:{m_amz.group(1)}"
    m_dy = re.search(r"(?:haohuo\.jinritemai\.com|douyin\.com)/.*?[?&]id=(\d+)", url)
    if m_dy:
        return f"douyin:{m_dy.group(1)}"
    return None


def _dedupe_ecommerce_skus(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate e-commerce rows pointing to the same platform SKU ID, keeping the strongest metrics."""
    by_key: dict[str, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for item in items:
        sku_key = _ecommerce_sku_key(item)
        if not sku_key:
            out.append(item)
            continue
        prev = by_key.get(sku_key)
        if prev is None:
            by_key[sku_key] = item
        else:
            if (item["revenue"], item["sales"]) > (prev["revenue"], prev["sales"]):
                by_key[sku_key] = item
    out.extend(by_key.values())
    return out


def compute_top20_boards(
    records: list[dict[str, Any]],
    ref_date: date | None = None,
    source_note: str = "",
    *,
    fx_rates: dict[str, float] | None = None,
    exclude_non_rule: bool = False,
    channel_scope: str = "",
    retail_trends: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute 4 TOP20 boards (`total_sales`, `total_revenue`, `new_sales`, `new_revenue`) and optional canonical view."""
    anchor = ref_date or date.today()
    rates = {**DEFAULT_FX_TO_CNY, **(fx_rates or {})}
    normalized: list[dict[str, Any]] = []
    for r in records:
        if exclude_non_rule and is_excluded_tabletop_record(r):
            continue
        item = _normalize_record(r, anchor=anchor, fx_rates=rates)
        if item:
            normalized.append(item)

    normalized = _dedupe_ecommerce_skus(normalized)
    new_items = [x for x in normalized if x["is_new_365d"]]
    is_cf = any(x.get("channel_type") == "crowdfunding" for x in normalized)
    caliber_note = "众筹支持人数（近似销量）｜多币种折算CNY" if is_cf else ""

    boards = _build_boards_from_pool(normalized, new_items, caliber_note=caliber_note)

    payload: dict[str, Any] = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "ref_date": anchor.isoformat(),
        "source_note": source_note,
        "channel_scope": channel_scope or ("全球众筹 / 预售硬数榜" if is_cf else ""),
        "boards": boards,
    }

    if is_cf and normalized:
        canon_all = _aggregate_by_canonical(normalized)
        canon_new = _aggregate_by_canonical(new_items)
        merged_groups = sum(1 for x in canon_all if x.get("merged_campaigns", 1) > 1)
        payload["boards_canonical"] = _build_boards_from_pool(canon_all, canon_new, caliber_note=caliber_note)
        payload["merged_canonical_count"] = merged_groups

    if retail_trends is not None:
        payload["retail_trends"] = retail_trends

    return payload


def _map_row_dict(raw_row: dict[str, Any]) -> dict[str, Any]:
    """Normalize Chinese/English spreadsheet headers or user JSON ranking schema fields."""
    def pick(*keys: str) -> Any:
        for k in keys:
            if k in raw_row and raw_row[k] not in (None, ""):
                return raw_row[k]
        return None

    return {
        "canonical_game_id": pick("canonical_game_id", "game_id", "bgg_id"),
        "name": pick("title", "name", "宝贝名称", "商品名称", "产品名称"),
        "name_zh": pick("name_zh", "中文名称", "译名"),
        "url": pick("source_url", "url", "宝贝链接", "商品链接", "链接"),
        "brand": pick("brand", "creator", "品牌", "掌柜名", "发行商"),
        "region": pick("region", "地区", "区域"),
        "platform": pick("platform", "渠道", "平台"),
        "channel_type": pick("channel_type", "渠道类型"),
        "product_status": pick("product_status", "项目状态", "状态"),
        "launch_date": pick("launch_date", "上市日期", "上架月份", "上架日期", "上市时间"),
        "end_date": pick("end_date", "结束日期", "截筹日期"),
        "metric_basis": pick("metric_basis", "统计口径"),
        "units_or_backers": pick("units_or_backers", "total_sales", "sales", "销量", "累计销量", "退货后销量", "支持人数"),
        "units_label": pick("units_label", "销量标签"),
        "revenue_orig": pick("revenue_orig", "原币金额"),
        "currency_orig": pick("currency_orig", "currency", "币种"),
        "revenue_cny": pick("revenue_cny", "total_revenue", "revenue", "销售额", "累计销售额", "销额", "退货后销售额"),
        "includes_late_pledge": _to_bool(pick("includes_late_pledge", "含晚筹")),
        "rule_category": pick("rule_category", "商品类别", "品类", "类型"),
    }


def import_rankings_file(
    file_path: Path,
    category: str,
    sheet_name: str | None = None,
    ref_date: date | None = None,
    source_note: str = "",
) -> Path:
    """Import `.json`, `.csv`, or `.xlsx` records into `data/rankings/<category>.json`."""
    suffix = file_path.suffix.lower()
    records: list[dict[str, Any]] = []
    retail_trends: list[dict[str, Any]] | None = None

    if suffix == ".json":
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "boards" in data:
            return save_rankings(category, data)
        raw_list = data.get("records", data) if isinstance(data, dict) else data
        if isinstance(data, dict) and isinstance(data.get("retail_trends"), list):
            retail_trends = data["retail_trends"]
        records = [_map_row_dict(r) for r in raw_list if isinstance(r, dict)]
    elif suffix == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            records = [_map_row_dict(row) for row in reader]
    elif suffix in (".xlsx", ".xlsm"):
        import openpyxl  # optional dependency for Excel import

        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            sheets = [sheet_name] if sheet_name else wb.sheetnames
            for sname in sheets:
                if sname not in wb.sheetnames:
                    continue
                ws = wb[sname]
                rows_iter = ws.iter_rows(values_only=True)
                headers = [str(h or "").strip() for h in next(rows_iter, ())]
                if not headers:
                    continue
                for row in rows_iter:
                    row_dict = dict(zip(headers, row))
                    mapped = _map_row_dict(row_dict)
                    plat = str(mapped.get("platform") or "").strip()
                    if sname in ("天猫", "京东", "抖音"):
                        if not plat:
                            mapped["platform"] = sname
                        elif plat != sname and not plat.startswith(sname):
                            mapped["platform"] = f"{sname}·{plat}"
                    if not mapped.get("channel_type"):
                        mapped["channel_type"] = "ecommerce"
                    if mapped["name"]:
                        records.append(mapped)
        finally:
            wb.close()
    else:
        raise ValueError(f"Unsupported rankings file type: {suffix}")

    if retail_trends is None:
        existing_rk = load_rankings(category)
        if existing_rk and isinstance(existing_rk.get("retail_trends"), list):
            retail_trends = existing_rk["retail_trends"]

    fx_rates, _ = fetch_fx_rates_to_cny() if any(r.get("currency_orig") not in (None, "", "CNY", "RMB") for r in records) else (DEFAULT_FX_TO_CNY, "cny")
    payload = compute_top20_boards(
        records,
        ref_date=ref_date,
        source_note=source_note or file_path.name,
        fx_rates=fx_rates,
        exclude_non_rule=(category == "boardgame"),
        retail_trends=retail_trends,
    )
    return save_rankings(category, payload)


def get_rankings_for_categories(category_ids: list[str]) -> dict[str, Any]:
    """Load persisted rankings per category if available, otherwise return empty 4-board structure."""
    out: dict[str, Any] = {}
    for cid in category_ids:
        existing = load_rankings(cid)
        if existing:
            out[cid] = existing
        else:
            out[cid] = compute_top20_boards([], source_note="未配置榜单数据源")
    return out
