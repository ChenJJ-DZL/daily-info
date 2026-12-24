"""Live boardgame rankings collector: Modian + Tabletop Analytics + Gamefound + Philibert + BGG."""

from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover - optional anti-bot TLS impersonation
    cffi_requests = None

from .rankings import (
    compute_top20_boards,
    fetch_fx_rates_to_cny,
    is_excluded_tabletop_record,
    parse_launch_date,
)
from .store import load_rankings, load_translation_cache, save_rankings, save_translation_cache
from .translator import is_mostly_chinese, make_translation_key, polish_translation, translate_texts_zero_key

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

HEADERS_EN = {
    **HEADERS,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Upgrade-Insecure-Requests": "1",
}

HEADERS_JA = {
    **HEADERS,
    "Accept-Language": "ja-JP,ja;q=0.9,en-US;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Upgrade-Insecure-Requests": "1",
}

# Amazon category bestseller pages (no login / no API key required; 30 items, updated hourly).
# Note: Amazon US renders prices in local visitor currency, so only rating + review count go into `meta`.
AMAZON_BESTSELLER_SOURCES: dict[str, dict[str, Any]] = {
    "amazon_us": {
        "title": "美国线上大众热销 · Amazon 桌游 TOP20",
        "region": "美国 · Amazon 线上",
        "url": "https://www.amazon.com/Best-Sellers-Toys-Games-Board-Games/zgbs/toys-and-games/166225011",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Board Games 类目 Best Sellers 销量排位（每小时更新）· 元信息为评分与评论数，无公开销售额 · 仅代表该平台大众线上渠道",
        "english": True,
    },
    "amazon_us_new": {
        "title": "美国线上新品风向 · Amazon 桌游新品 TOP20",
        "region": "美国 · Amazon 桌游新品",
        "url": "https://www.amazon.com/gp/new-releases/toys-and-games/166225011",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Board Games New Releases 实时新品热度排位（免费公开风向）",
        "english": True,
    },
    "amazon_jp": {
        "title": "日本线上大众热销 · Amazon 桌游 TOP20",
        "region": "日本 · Amazon 线上",
        "url": "https://www.cdn.amazon.co.jp/-/gp/bestsellers/toys/2189603051",
        "base_url": "https://www.amazon.co.jp/dp/",
        "note": "Amazon.co.jp ボードゲーム 类目 Best Sellers 销量排位（每小时更新）· 元信息为评分与评论数，无公开销售额 · 仅代表该平台大众线上渠道",
        "english": False,
    },
    "amazon_us_furniture": {
        "title": "美国线上大众热销 · Amazon 家具 TOP20",
        "region": "美国 · Amazon 家具",
        "url": "https://www.amazon.com/Best-Sellers-Home-Kitchen-Furniture/zgbs/home-garden/1063306",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Furniture 类目 Best Sellers 实时排位（免费公开风向，不代表全市场 GMV，不与国内情报通销额混排）",
        "english": True,
    },
    "amazon_us_bedding": {
        "title": "美国线上大众热销 · Amazon 寝具 TOP20",
        "region": "美国 · Amazon 寝具",
        "url": "https://www.amazon.com/Best-Sellers-Home-Kitchen-Bedding/zgbs/home-garden/1063252",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Bedding 类目 Best Sellers 实时排位（免费公开风向，不代表全市场 GMV，不与国内情报通销额混排）",
        "english": True,
    },
    "amazon_us_furniture_new": {
        "title": "美国线上新品风向 · Amazon 家具新品 TOP20",
        "region": "美国 · Amazon 家具新品",
        "url": "https://www.amazon.com/gp/new-releases/home-garden/1063306",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Furniture New Releases 实时新品热度排位（免费公开风向）",
        "english": True,
    },
    "amazon_us_bedding_new": {
        "title": "美国线上新品风向 · Amazon 寝具新品 TOP20",
        "region": "美国 · Amazon 寝具新品",
        "url": "https://www.amazon.com/gp/new-releases/home-garden/1063252",
        "base_url": "https://www.amazon.com/dp/",
        "note": "Amazon.com Bedding New Releases 实时新品热度排位（免费公开风向）",
        "english": True,
    },
}

GAMEFOUND_CURRENCY_MAP: dict[int, str] = {
    1: "USD",
    2: "EUR",
    3: "GBP",
    4: "PLN",
    5: "CAD",
    6: "AUD",
    7: "SEK",
}


def _fetch_html(url: str, timeout: int = 15, english: bool = False) -> str:
    resp = requests.get(url, headers=HEADERS_EN if english else HEADERS, timeout=timeout)
    resp.raise_for_status()
    if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = "utf-8"
    return resp.text


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(title or "").lower())


def _slug_from_project_url(url: str) -> str:
    """Return normalized `<host>/<path>` (including hash route for SPA project URLs) for deduplication."""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().split(":")[0].replace("www.", "")
    path = re.sub(r"^/(?:en|zh|de|fr|es|it|pl|pt)/", "/", parsed.path).strip("/").lower()
    frag = parsed.fragment.strip("/").lower()
    query = f"?{parsed.query.lower()}" if parsed.query else ""
    if frag:
        return f"{host}/{path}#/{frag}{query}"
    return f"{host}/{path}{query}"


def _parse_tta_page(url: str, today_iso: str) -> list[dict[str, Any]]:
    html = _fetch_html(url)
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []

    for card in soup.select("div.gross-card"):
        title_link = card.select_one(".gross-details > a")
        if not title_link:
            continue
        title = title_link.get_text(" ", strip=True)
        tta_href = title_link.get("href", "")

        gf_a = card.select_one("a.gross-gamefound")
        ks_a = card.select_one("a.gross-kickstarter")
        bk_a = card.select_one("a.gross-backerkit")
        bgg_a = card.select_one("a.gross-bgg")

        if gf_a and gf_a.get("href"):
            platform, region, proj_url = "Gamefound", "EU/Global", gf_a["href"]
        elif bk_a and bk_a.get("href"):
            platform, region, proj_url = "BackerKit", "US/Global", bk_a["href"]
        elif ks_a and ks_a.get("href"):
            platform, region, proj_url = "Kickstarter", "US/Global", ks_a["href"]
        else:
            platform, region, proj_url = "Crowdfunding", "Global", tta_href

        canonical_id = ""
        if bgg_a and bgg_a.get("href"):
            m_bgg = re.search(r"/boardgame/(\d+)", bgg_a["href"])
            if m_bgg:
                canonical_id = f"bgg-{m_bgg.group(1)}"

        cat_el = card.select_one(".lblCategory")
        tta_cat = cat_el.get_text(" ", strip=True) if cat_el else ""
        tags = [t.get_text(" ", strip=True) for t in card.select(".lblTag")]

        creator_el = card.select_one(".gross-subtitle a")
        creator = creator_el.get_text(" ", strip=True) if creator_el else ""

        flat_text = " | ".join(card.stripped_strings)
        m_dates = re.search(r"Campaign:\s*\|\s*(\d{4}/\d{2}/\d{2})\s*-\s*(\d{4}/\d{2}/\d{2})", flat_text)
        launch_date = m_dates.group(1).replace("/", "-") if m_dates else ""
        end_date = m_dates.group(2).replace("/", "-") if m_dates else ""

        m_amt = re.search(r"([\d,]+)\s+(USD|EUR|GBP|CAD|AUD|SEK|PLN|JPY|CNY)\s*\|\s*of\b", flat_text)
        m_bck = re.search(r"([\d,]+)\s*\|\s*Backers", flat_text)
        amount = float(m_amt.group(1).replace(",", "")) if m_amt else 0.0
        currency = m_amt.group(2) if m_amt else "USD"
        backers = int(m_bck.group(1).replace(",", "")) if m_bck else 0

        is_live = ("Ending:" in flat_text) or (
            ("/topgrossing?" in url or "topgrossingtrending" in url or url.endswith("/topgrossing"))
            and bool(end_date)
            and end_date >= today_iso
        )

        items.append(
            {
                "canonical_game_id": canonical_id,
                "title": title,
                "creator": creator,
                "region": region,
                "platform": platform,
                "channel_type": "crowdfunding",
                "product_status": "live_crowdfunding" if is_live else "ended",
                "launch_date": launch_date,
                "end_date": end_date,
                "metric_basis": "pledge_exact",
                "units_or_backers": backers,
                "units_label": "支持人数",
                "revenue_orig": amount,
                "currency_orig": currency,
                "includes_late_pledge": False,
                "rule_category": " / ".join(([tta_cat] if tta_cat else []) + tags[:3]),
                "source_url": proj_url or tta_href,
                "_tta_category": tta_cat,
            }
        )
    return items


def collect_tta_crowdfunding(today_iso: str) -> list[dict[str, Any]]:
    """Fetch Kickstarter/Gamefound/BackerKit live + archive projects from Tabletop Analytics."""
    urls = [
        "https://www.tabletopanalytics.com/topgrossing?ps=3&edCategoryFilter=-1&o=1",
        "https://www.tabletopanalytics.com/topgrossing?ps=4&edCategoryFilter=-1&o=1",
        "https://www.tabletopanalytics.com/topgrossing?ps=6&edCategoryFilter=-1&o=1",
        *[f"https://www.tabletopanalytics.com/topgrossingarchive?ps=3&edCategoryFilter=-1&o={o}" for o in range(1, 11)],
        *[f"https://www.tabletopanalytics.com/topgrossingarchive?ps=4&edCategoryFilter=-1&o={o}" for o in range(1, 7)],
    ]
    all_rows: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda u: _safe_fetch(_parse_tta_page, u, today_iso), urls))
    for batch in results:
        if batch:
            all_rows.extend(batch)
    return all_rows


def _parse_gamefound_page(url: str) -> list[dict[str, Any]]:
    html = _fetch_html(url, english=True)
    match = re.search(
        r"App\.registerComponent\([^,]+,\s*'App\.Components\.Search\.SearchProjectsResults',[^,]+,\s*(\{.*?\})\);",
        html,
    )
    if not match:
        return []
    data = json.loads(match.group(1))
    paged = data.get("props", {}).get("result", {}).get("projects", {}).get("pagedItems", [])
    out: list[dict[str, Any]] = []
    for p in paged:
        cat_name = ((p.get("catalogCategory") or {}).get("name") or "").strip()
        if any(bad in cat_name.lower() for bad in ("accessor", "book", "apparel", "merch")):
            continue
        phase_label = str(p.get("phaseLabel") or "")
        late = ("pledge manager" in phase_label.lower()) or bool(p.get("pledgeManagerAvailability"))
        is_live = phase_label.lower() == "crowdfunding"
        cur_id = int(p.get("currencyID") or 1)
        currency = GAMEFOUND_CURRENCY_MAP.get(cur_id) or str(p.get("currencySymbol") or "USD")
        tags = [t.get("name") for t in (p.get("projectTags") or []) if t.get("name")]
        launch_iso = str(p.get("campaignStart") or "")[:10]
        end_iso = str(p.get("campaignEnd") or "")[:10]
        creator = ((p.get("creator") or {}).get("name") or "").strip()
        rel_url = str(p.get("relativeUrl") or "").strip()
        raw_url = str(p.get("url") or "").strip()
        if rel_url:
            proj_url = "https://gamefound.com" + re.sub(r"^/(?:zh|de|fr|es|it|pl|pt)/", "/en/", rel_url)
        else:
            proj_url = re.sub(r"gamefound\.com(?::443)?/(?:zh|de|fr|es|it|pl|pt)/", "gamefound.com/en/", raw_url)
        out.append(
            {
                "canonical_game_id": "",
                "title": str(p.get("name") or "").strip(),
                "creator": creator,
                "region": "EU/Global",
                "platform": "Gamefound",
                "channel_type": "crowdfunding",
                "product_status": "live_crowdfunding" if is_live else ("pledge_manager" if late else "ended"),
                "launch_date": launch_iso,
                "end_date": end_iso,
                "metric_basis": "pledge_exact",
                "units_or_backers": int(p.get("backersCount") or 0),
                "units_label": "支持人数",
                "revenue_orig": float(p.get("fundsGathered") or 0),
                "currency_orig": currency,
                "includes_late_pledge": late,
                "rule_category": " / ".join(([cat_name] if cat_name else []) + tags[:3]),
                "source_url": proj_url,
            }
        )
    return out


def collect_gamefound_crowdfunding() -> list[dict[str, Any]]:
    """Fetch top-funded & live projects directly from Gamefound search SSR JSON."""
    urls = [
        "https://gamefound.com/en/projects/search?SortType=MostFunded&IncludeClosedProjects=true&PageIndex=0",
        "https://gamefound.com/en/projects/search?SortType=MostFunded&IncludeClosedProjects=true&PageIndex=1",
        "https://gamefound.com/en/projects/search?SortType=6&IncludeClosedProjects=true&PageIndex=0",
        "https://gamefound.com/en/projects/search?ProjectPhaseSearchTypes=Crowdfunding&SortType=MostFunded&PageIndex=0",
    ]
    out: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch in pool.map(lambda u: _safe_fetch(_parse_gamefound_page, u), urls):
            if batch:
                out.extend(batch)
    return out


def _parse_modian_list_page(url: str) -> list[dict[str, Any]]:
    html = _fetch_html(url)
    soup = BeautifulSoup(html, "html.parser")
    seen_hrefs: set[str] = set()
    rows: list[dict[str, Any]] = []
    is_going_list = "/going" in url

    for a in soup.find_all("a", href=re.compile(r"/item/\d+\.html")):
        href = a.get("href", "").strip()
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://zhongchou.modian.com" + href
        if href in seen_hrefs:
            continue
        seen_hrefs.add(href)

        box = a.find_parent("li") or a.find_parent("div")
        if not box:
            continue
        parts = [p.strip() for p in box.stripped_strings if p.strip()]
        flat = " | ".join(parts)
        if "人已看好" in flat and "支持者" not in flat:
            continue  # Skip upcoming unlaunched previews with 0 pledges

        m_amt = re.search(r"[¥￥]\s*\|\s*([\d,]+(?:\.\d+)?)", flat)
        m_bck = re.search(r"(\d+)\s*\|\s*支持者", flat)
        amount = float(m_amt.group(1).replace(",", "")) if m_amt else 0.0
        backers = int(m_bck.group(1)) if m_bck else 0
        if amount <= 0 and backers <= 0:
            continue

        title = parts[0] if parts else a.get_text(strip=True)
        creator = parts[1] if len(parts) > 1 and not parts[1].startswith(("¥", "￥")) else ""
        if is_excluded_tabletop_record({"title": title}):
            continue

        rows.append(
            {
                "canonical_game_id": "",
                "title": title,
                "creator": creator,
                "region": "CN",
                "platform": "Modian",
                "channel_type": "crowdfunding",
                "product_status": "live_crowdfunding" if is_going_list else "ended",
                "launch_date": "",
                "end_date": "",
                "metric_basis": "pledge_exact",
                "units_or_backers": backers,
                "units_label": "支持人数",
                "revenue_orig": amount,
                "currency_orig": "CNY",
                "includes_late_pledge": False,
                "rule_category": "中国大陆众筹桌游",
                "source_url": href,
            }
        )
    return rows


def _enrich_modian_detail(item: dict[str, Any]) -> dict[str, Any]:
    url = item.get("source_url", "")
    if not url:
        return item
    try:
        html = _fetch_html(url, timeout=12)
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        is_live = ("此项目须在" in text) or ("剩余时间" in text and "众筹成功" not in text[:1800])
        m_goal_end = re.search(r"此项目须在\s*(\d{4}-\d{2}-\d{2})", text)
        m_succ_end = re.search(r"(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}\s*此项目在摩点", text)
        m_any = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
        found_date = (m_goal_end or m_succ_end or m_any).group(1) if (m_goal_end or m_succ_end or m_any) else ""
        if found_date:
            item["end_date"] = found_date
            if not item.get("launch_date"):
                item["launch_date"] = found_date
        if is_live:
            item["product_status"] = "live_crowdfunding"
    except Exception:
        pass
    return item


def collect_modian_crowdfunding() -> list[dict[str, Any]]:
    """Fetch top-funded, ongoing, and newest Chinese tabletop campaigns from Modian."""
    urls = [
        *[f"https://zhongchou.modian.com/tablegames/top_money/all/{p}" if p > 1 else "https://zhongchou.modian.com/tablegames/top_money/all" for p in range(1, 5)],
        "https://zhongchou.modian.com/tablegames/top_money/going",
        *[f"https://zhongchou.modian.com/tablegames/top_time/all/{p}" if p > 1 else "https://zhongchou.modian.com/tablegames/top_time/all" for p in range(1, 4)],
    ]
    by_url: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for batch in pool.map(lambda u: _safe_fetch(_parse_modian_list_page, u), urls):
            if not batch:
                continue
            for item in batch:
                key = item["source_url"]
                prev = by_url.get(key)
                if prev is None or item["product_status"] == "live_crowdfunding" or item["revenue_orig"] > prev["revenue_orig"]:
                    by_url[key] = item

    candidates = list(by_url.values())
    with ThreadPoolExecutor(max_workers=8) as pool:
        enriched = list(pool.map(_enrich_modian_detail, candidates))
    return enriched


def collect_aiwanlands_cn_2026() -> list[dict[str, Any]]:
    """Fetch 2026 China tabletop crowdfunding data (Xinwuji + Modian) from BoardGameRead almanac JSON."""
    try:
        resp = requests.get("https://aiwanlands.com/cf/2026/data.json", headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []

    out: list[dict[str, Any]] = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        status = str(item.get("s") or "").strip().lower()
        cg = str(item.get("cg") or "g").strip().lower()
        if status == "upcoming" or cg == "a":
            continue  # Skip unlaunched previews and accessories/organizers/upgrades

        raw_k = str(item.get("k") or "").strip()
        plat_code = str(item.get("p") or "").strip().lower()
        item_id = raw_k.split(":", 1)[1] if ":" in raw_k else ""
        if plat_code == "xinwuji":
            platform = "新物集"
            default_url = f"https://shop.zhuoyou.com/pc/#/detail?id={item_id}" if item_id else f"https://aiwanlands.com/cf/p/xinwuji/{item_id}"
        elif plat_code == "modian":
            platform = "Modian"
            default_url = f"https://zhongchou.modian.com/item/{item_id}.html" if item_id else ""
        else:
            continue

        title = str(item.get("t") or "").strip()
        amount = float(item.get("r") or 0)
        backers = int(item.get("b") or 0)
        if not title or (amount <= 0 and backers <= 0):
            continue

        raw_url = str(item.get("u") or "").strip()
        source_url = default_url if plat_code == "modian" and item_id else (raw_url or default_url)
        bgg = item.get("bgg")
        canonical_id = f"bgg-{int(bgg)}" if bgg else ""
        tags = [str(t).strip() for t in (item.get("tg") or []) if str(t).strip()]
        cat_label = "TRPG" if cg == "t" else "桌游"

        row = {
            "canonical_game_id": canonical_id,
            "title": title,
            "creator": str(item.get("c") or "").strip(),
            "region": "CN",
            "platform": platform,
            "channel_type": "crowdfunding",
            "product_status": "live_crowdfunding" if status == "live" else "ended",
            "launch_date": str(item.get("st") or "").strip()[:10],
            "end_date": str(item.get("en") or "").strip()[:10],
            "metric_basis": "pledge_exact",
            "units_or_backers": backers,
            "units_label": "支持人数",
            "revenue_orig": amount,
            "currency_orig": "CNY",
            "includes_late_pledge": False,
            "rule_category": " / ".join([cat_label, *tags[:3]]),
            "source_url": source_url,
            "_cf_key": raw_k,
        }
        if not is_excluded_tabletop_record(row):
            out.append(row)
    return out


def _collect_philibert_best_sales() -> dict[str, Any]:
    try:
        html = _fetch_html("https://www.philibertnet.com/en/best-sales")
        soup = BeautifulSoup(html, "html.parser")
        items: list[dict[str, Any]] = []
        for idx, card in enumerate(soup.select(".product-card")[:20], start=1):
            raw_meta = card.get("data-datalayer-event") or "{}"
            try:
                meta = json.loads(raw_meta)
            except Exception:
                meta = {}
            link = card.select_one("a[href*='/en/'][href$='.html']")
            href = link.get("href", "") if link else ""
            if href.startswith("/"):
                href = "https://www.philibertnet.com" + href
            name = str(meta.get("item_name") or (link.get_text(strip=True) if link else "")).strip()
            brand = str(meta.get("item_brand") or "").strip()
            price = meta.get("price")
            price_text = f"€{float(price):.2f}" if price else ""
            if name:
                items.append(
                    {
                        "rank": idx,
                        "name": name,
                        "name_zh": "",
                        "meta": " · ".join(x for x in (brand, price_text) if x),
                        "url": href,
                    }
                )
        return {
            "id": "philibert_eu",
            "title": "法国专营热销 · Philibert TOP20",
            "region": "法国 · 专营店官网",
            "note": "Philibert 官网 best-sales 实时排位 · 元信息为出版社与含税零售价（€），无累计销量 · 仅代表该法国专营店样本",
            "source_url": "https://www.philibertnet.com/en/best-sales",
            "items": items,
        }
    except Exception as exc:
        return {
            "id": "philibert_eu",
            "title": "法国专营热销 · Philibert TOP20",
            "region": "法国 · 专营店官网",
            "note": f"实时抓取暂不可用（{exc}）",
            "source_url": "https://www.philibertnet.com/en/best-sales",
            "items": [],
        }


BGG_XMLAPI2_ROOT = "https://boardgamegeek.com/xmlapi2/"


def _bgg_api_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "application/xml,text/xml;q=0.9,*/*;q=0.8",
    }


def _fetch_bgg_xmlapi2_stats(game_ids: list[str], token: str) -> dict[str, dict[str, str]]:
    """Fetch official numowned, average rating, and overall BGG rank via BGG XML API2."""
    clean_ids = [str(gid).strip() for gid in game_ids if str(gid).strip().isdigit()][:20]
    if not clean_ids or not token:
        return {}
    try:
        resp = requests.get(
            f"{BGG_XMLAPI2_ROOT}thing",
            params={"id": ",".join(clean_ids), "stats": "1"},
            headers=_bgg_api_headers(token),
            timeout=15,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
    except Exception:
        return {}

    stats: dict[str, dict[str, str]] = {}
    for item in root.findall("item"):
        gid = str(item.attrib.get("id") or "").strip()
        if not gid:
            continue
        ratings = item.find("statistics/ratings")
        if ratings is None:
            continue
        owned_el = ratings.find("owned")
        avg_el = ratings.find("average")
        owned_val = str(owned_el.attrib.get("value") or "").strip() if owned_el is not None else ""
        avg_val = str(avg_el.attrib.get("value") or "").strip() if avg_el is not None else ""
        bgg_rank = ""
        for rank_el in ratings.findall("ranks/rank"):
            if rank_el.attrib.get("name") == "boardgame":
                rv = str(rank_el.attrib.get("value") or "").strip()
                if rv.isdigit():
                    bgg_rank = rv
                break
        stats[gid] = {"owned": owned_val, "average": avg_val, "rank": bgg_rank}
    return stats


def _collect_bgg_hotness_xmlapi2(token: str) -> dict[str, Any] | None:
    """Fetch BGG Hotness TOP20 + official numowned stats using BGG_API_TOKEN (XML API2)."""
    resp = requests.get(
        f"{BGG_XMLAPI2_ROOT}hot",
        params={"type": "boardgame"},
        headers=_bgg_api_headers(token),
        timeout=15,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    raw_items: list[dict[str, str]] = []
    for el in root.findall("item")[:20]:
        gid = str(el.attrib.get("id") or "").strip()
        name_el = el.find("name")
        yr_el = el.find("yearpublished")
        name = str(name_el.attrib.get("value") or "").strip() if name_el is not None else ""
        yr = str(yr_el.attrib.get("value") or "").strip() if yr_el is not None else ""
        if gid and name:
            raw_items.append({"id": gid, "name": name, "year": yr})
    if not raw_items:
        return None

    time.sleep(1.0)
    stats_map = _fetch_bgg_xmlapi2_stats([r["id"] for r in raw_items], token)
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_items, start=1):
        gid = row["id"]
        st = stats_map.get(gid) or {}
        owned_str = ""
        if st.get("owned", "").isdigit() and int(st["owned"]) > 0:
            owned_str = f"拥有 {int(st['owned']):,}"
        avg_str = ""
        try:
            avg_f = float(st.get("average") or 0)
            if avg_f > 0:
                avg_str = f"★{avg_f:.1f}"
        except ValueError:
            pass
        rank_str = f"BGG综合#{st['rank']}" if st.get("rank") else ""
        meta_parts = [f"{row['year']}年" if row["year"] else "", owned_str, avg_str, rank_str]
        items.append(
            {
                "rank": idx,
                "name": row["name"],
                "name_zh": "",
                "canonical_game_id": f"bgg-{gid}",
                "meta": " · ".join(x for x in meta_parts if x),
                "url": f"https://boardgamegeek.com/boardgame/{gid}",
            }
        )
    return {
        "id": "bgg_hotness",
        "title": "全球社区热度 · BGG Hotness TOP20",
        "region": "全球 · BGG 玩家社区（XML API2）",
        "note": "BoardGameGeek 官方 XML API2 实时热度排位（含官方 numowned 拥有量、评分与 BGG 综合排名）· 仅代表核心玩家社区风向",
        "source_url": "https://boardgamegeek.com/",
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "bgg_api_authenticated": True,
        "items": items,
    }


def _collect_bgg_hotness() -> dict[str, Any]:
    token = os.environ.get("BGG_API_TOKEN", "").strip()
    if token:
        try:
            authed = _collect_bgg_hotness_xmlapi2(token)
            if authed and authed.get("items"):
                return authed
        except Exception:
            pass  # Fall back cleanly to public hotness endpoint if token is pending/invalid
    try:
        resp = requests.get(
            "https://api.geekdo.com/api/hotness?nosession=1&objecttype=thing&showcount=20",
            headers=HEADERS,
            timeout=12,
        )
        resp.raise_for_status()
        data = resp.json()
        items: list[dict[str, Any]] = []
        for idx, row in enumerate((data.get("items") or [])[:20], start=1):
            href = str(row.get("href") or "")
            url = f"https://boardgamegeek.com{href}" if href.startswith("/") else href
            yr = str(row.get("yearpublished") or "").strip()
            bgg_rank = str(row.get("rank") or "").strip()
            meta_parts = [f"{yr}年" if yr else "", f"BGG综合#{bgg_rank}" if bgg_rank and bgg_rank != "0" else ""]
            items.append(
                {
                    "rank": idx,
                    "name": str(row.get("name") or "").strip(),
                    "name_zh": "",
                    "canonical_game_id": f"bgg-{row.get('objectid')}",
                    "meta": " · ".join(x for x in meta_parts if x),
                    "url": url,
                }
            )
        return {
            "id": "bgg_hotness",
            "title": "全球社区热度 · BGG Hotness TOP20",
            "region": "全球 · BGG 玩家社区",
            "note": "BoardGameGeek 实时热度排位（近期页面关注度，非销量、非销量排名）· 元信息为发行年与 BGG 综合排名 · 仅代表核心玩家社区风向",
            "source_url": "https://boardgamegeek.com/",
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "items": items,
        }
    except Exception as exc:
        return {
            "id": "bgg_hotness",
            "title": "全球社区热度 · BGG Hotness TOP20",
            "region": "全球 · BGG 玩家社区",
            "note": f"实时抓取暂不可用（{exc}）",
            "source_url": "https://boardgamegeek.com/",
            "items": [],
        }


def _build_amazon_review_momentum_block(
    source_blocks: list[dict[str, Any]],
    *,
    block_id: str,
    title: str,
    region: str,
    source_url: str,
) -> dict[str, Any] | None:
    """Derive a free cumulative-reviews ranking block from already-fetched Amazon bestseller cards."""
    seen_urls: set[str] = set()
    scored: list[tuple[int, dict[str, Any]]] = []
    for block in source_blocks:
        for item in block.get("items") or []:
            meta = str(item.get("meta") or "")
            m = re.search(r"([\d,]+)\s*评", meta)
            if not m:
                continue
            reviews = int(m.group(1).replace(",", ""))
            url = str(item.get("url") or "").strip()
            dedup_key = url or str(item.get("name") or "")
            if reviews <= 0 or dedup_key in seen_urls:
                continue
            seen_urls.add(dedup_key)
            scored.append((reviews, item))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    rows: list[dict[str, Any]] = []
    for idx, (_reviews, orig) in enumerate(scored[:20], start=1):
        rows.append(
            {
                "rank": idx,
                "name": orig.get("name", ""),
                "name_zh": orig.get("name_zh", ""),
                "meta": orig.get("meta", ""),
                "url": orig.get("url", ""),
            }
        )
    return {
        "id": block_id,
        "title": title,
        "region": region,
        "note": "按 Amazon Best Sellers 公开累计评论数降序重排（口碑存量热度信号，不等于当期销量）",
        "source_url": source_url,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": rows,
    }


def collect_retail_trends() -> list[dict[str, Any]]:
    """Collect live non-monetary European retail, BGG community & Amazon US/JP trend lists."""
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_phil = pool.submit(_collect_philibert_best_sales)
        f_bgg = pool.submit(_collect_bgg_hotness)
        f_amz_us = pool.submit(_collect_amazon_bestsellers, "amazon_us")
        f_amz_us_new = pool.submit(_collect_amazon_bestsellers, "amazon_us_new")
        f_amz_jp = pool.submit(_collect_amazon_bestsellers, "amazon_jp")
        phil_b = f_phil.result()
        bgg_b = f_bgg.result()
        amz_us_b = f_amz_us.result()
        amz_us_new_b = f_amz_us_new.result()
        amz_jp_b = f_amz_jp.result()

    trends = [phil_b, bgg_b, amz_us_b, amz_us_new_b, amz_jp_b]
    review_block = _build_amazon_review_momentum_block(
        [amz_us_b],
        block_id="amazon_boardgame_reviews",
        title="评论存量热度 · Amazon 桌游评论量 TOP20",
        region="美国 · 评论存量",
        source_url="https://www.amazon.com/Best-Sellers-Toys-Games-Board-Games/zgbs/toys-and-games/166225011",
    )
    if review_block:
        trends.append(review_block)
    bgg_authed = bool(bgg_b.get("bgg_api_authenticated"))
    bgg_status = (
        "已接入 BGG XML API2 Token（含官方 `numowned` 拥有量与评分）；"
        if bgg_authed
        else "未接入：BGG `numowned` 拥有量需在 `.env` 配置审核通过的 `BGG_API_TOKEN`；"
    )
    trends.append(
        {
            "id": "retail_blindspots",
            "title": "口径说明 · 未接入源与市场总量边界",
            "region": "口径说明",
            "note": (
                "以上四榜均为渠道样本，量纲是排位或热度，只作风向对照，不可加总为市场份额或市场总量；"
                "年度规模锚点参考 ICv2 白皮书估算（2025 北美爱好游戏市场约 $3.66B，TCG 约占 2/3）。"
                + bgg_status
                + "ICv2 季度 Board Games 榜已转入付费 Pro 订阅；日本ボドゲーマ（bodoge.hoobby.net）对本机返回 HTTP 403。"
                "支持人工整理后通过 `import-rankings` 补充。"
            ),
            "source_url": "https://icv2.com/articles/markets",
            "items": [],
        }
    )
    return trends


def _parse_amazon_bestseller_items(html: str, base_url: str, limit: int = 20) -> list[dict[str, Any]]:
    """Parse Amazon category bestseller cards (`div[id^=gridItemRoot]`) into ranked items."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict[str, Any]] = []
    for card in soup.select('div[id^="gridItemRoot"]'):
        rank_el = card.select_one(".zg-bdg-text")
        rank_match = re.search(r"\d+", rank_el.get_text() if rank_el else "")
        rank = int(rank_match.group()) if rank_match else len(items) + 1

        title_links = [a for a in card.select("a.a-link-normal.aok-block") if a.get_text(strip=True)]
        name = max((a.get_text(" ", strip=True) for a in title_links), key=len, default="").strip()
        if not name:
            img = card.select_one("img")
            if img and img.get("alt"):
                name = str(img.get("alt")).strip()
        if not name:
            clamp = card.select_one('[class*="line-clamp"]')
            if clamp:
                name = clamp.get_text(" ", strip=True)
        if not name:
            continue

        asin = ""
        for a in card.select("a[href]"):
            m = re.search(r"/(?:dp|product-reviews)/([A-Z0-9]{10})", a.get("href", ""))
            if m:
                asin = m.group(1)
                break

        rating_el = card.select_one("span.a-icon-alt")
        rating = ""
        if rating_el:
            rating_txt = rating_el.get_text(" ", strip=True)
            rm = (
                re.search(r"うち\s*([\d.]+)", rating_txt)
                or re.search(r"([\d.]+)\s*out of", rating_txt, re.I)
                or re.search(r"([\d.]+)", rating_txt)
            )
            rating = rm.group(1) if rm else ""
        count_el = card.select_one("span.a-size-small")
        count_txt = count_el.get_text(strip=True) if count_el else ""
        meta = " · ".join(x for x in ((f"★{rating}" if rating else ""), (f"{count_txt}评" if count_txt else "")) if x)

        items.append(
            {
                "rank": rank,
                "name": name,
                "name_zh": "",
                "meta": meta,
                "url": (base_url + asin) if asin else "",
            }
        )
        if len(items) >= limit:
            break
    return items


def _normalize_amazon_url(url: str) -> str:
    """Normalize invalid legacy `.cdn.amazon.` hostnames to canonical `www.amazon.`."""
    return url.replace("www.cdn.amazon.", "www.amazon.")


def _http_get_amazon(url: str, headers: dict[str, str], timeout: int = 20) -> str:
    """Fetch Amazon page using curl_cffi Chrome TLS impersonation if installed, else requests."""
    clean_url = _normalize_amazon_url(url)
    if cffi_requests is not None:
        resp = cffi_requests.get(clean_url, headers=headers, timeout=timeout, impersonate="chrome")
        resp.raise_for_status()
        return resp.text
    resp = requests.get(clean_url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def _collect_amazon_bestsellers(source_id: str) -> dict[str, Any]:
    cfg = AMAZON_BESTSELLER_SOURCES[source_id]
    clean_url = _normalize_amazon_url(cfg["url"])
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            html_text = _http_get_amazon(
                clean_url,
                headers=HEADERS_EN if cfg["english"] else HEADERS_JA,
                timeout=20,
            )
            items = _parse_amazon_bestseller_items(html_text, cfg["base_url"], limit=20)
            if not items:
                raise ValueError("未解析到榜单条目（可能触发验证码）")
            return {
                "id": source_id,
                "title": cfg["title"],
                "region": cfg["region"],
                "note": cfg["note"],
                "source_url": clean_url,
                "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "items": items,
            }
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < 2:
                time.sleep(1.5)
    return {
        "id": source_id,
        "title": cfg["title"],
        "region": cfg["region"],
        "note": f"实时抓取暂不可用（{last_err}）",
        "source_url": clean_url,
        "items": [],
    }


def merge_retail_trends_with_fallback(
    fresh_trends: list[dict[str, Any]],
    previous_trends: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Carry forward previous successful retail trend items when a live fetch fails or hits CAPTCHA."""
    prev_by_id = {
        str(b.get("id") or ""): b
        for b in (previous_trends or [])
        if isinstance(b, dict) and b.get("id") and b.get("items")
    }
    merged: list[dict[str, Any]] = []
    for block in fresh_trends:
        bid = str(block.get("id") or "")
        if block.get("items") or bid not in prev_by_id:
            merged.append(block)
            continue
        prev = prev_by_id[bid]
        carried = dict(prev)
        stamp = prev.get("fetched_at") or "上次成功"
        base_note = str(prev.get("note") or "").split("｜本次抓取受限")[0].strip()
        carried["note"] = f"{base_note}｜本次抓取受限，已沿用上次成功快照（{stamp}）"
        carried["carried_forward"] = True
        merged.append(carried)
    return merged


def collect_furniture_retail_trends() -> list[dict[str, Any]]:
    """Collect free live Amazon US furniture & bedding bestsellers/new-releases as high-frequency signals."""
    source_ids = [
        "amazon_us_bedding",
        "amazon_us_furniture",
        "amazon_us_bedding_new",
        "amazon_us_furniture_new",
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_collect_amazon_bestsellers, sid) for sid in source_ids]
        trends = [f.result() for f in futures]
    review_block = _build_amazon_review_momentum_block(
        trends[:2],
        block_id="amazon_furniture_reviews",
        title="评论存量热度 · Amazon 家居寝具评论量 TOP20",
        region="美国 · 评论存量",
        source_url="https://www.amazon.com/Best-Sellers-Home-Kitchen-Bedding/zgbs/home-garden/1063252",
    )
    if review_block:
        trends.append(review_block)
    trends.append(
        {
            "id": "furniture_caliber_note",
            "title": "口径说明 · 国内情报通月度表 vs 海外免费实时风向",
            "region": "口径说明",
            "note": (
                "上方 TOP20 销额/销量榜来自每月手动拉取的情报通（天猫/京东/抖音）商业数据；"
                "本区为免费公开的 Amazon US 家具/寝具实时排位与新品风向，仅反映美国线上热度，不与国内人民币销额混排。"
            ),
            "source_url": "https://www.amazon.com/Best-Sellers-Home-Kitchen-Bedding/zgbs/home-garden/1063252",
            "items": [],
        }
    )
    return trends


def _safe_fetch(fn: Any, *args: Any) -> Any:
    try:
        return fn(*args)
    except Exception:
        return None


def _merge_crowdfunding_sources(
    tta_rows: list[dict[str, Any]],
    gf_rows: list[dict[str, Any]],
    modian_rows: list[dict[str, Any]],
    aiwan_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Combine TTA, Gamefound direct (including KS->GF late-pledge PM), Modian, and Xinwuji without duplicates."""
    merged_by_key: dict[str, dict[str, Any]] = {}
    key_by_title: dict[str, str] = {}

    for row in tta_rows:
        if is_excluded_tabletop_record(row):
            continue
        key = _slug_from_project_url(row.get("source_url", "")) or _norm_title(row["title"])
        prev = merged_by_key.get(key)
        if prev is None or row["revenue_orig"] > prev["revenue_orig"]:
            merged_by_key[key] = row
            tkey = _norm_title(row["title"])
            if tkey:
                key_by_title[tkey] = key

    for row in gf_rows:
        if is_excluded_tabletop_record(row):
            continue
        key = _slug_from_project_url(row.get("source_url", "")) or _norm_title(row["title"])
        tkey = _norm_title(row["title"])
        if key not in merged_by_key and (row.get("includes_late_pledge") or not row.get("launch_date")) and tkey in key_by_title:
            # Gamefound PM migrated from Kickstarter/BackerKit shares the exact campaign title.
            key = key_by_title[tkey]
        prev = merged_by_key.get(key)
        if prev is None:
            merged_by_key[key] = row
            if tkey:
                key_by_title[tkey] = key
        else:
            prev_plat = prev.get("platform", "")
            next_plat = prev_plat if prev_plat in ("Gamefound", "") else f"{prev_plat} / Gamefound PM"
            merged_by_key[key] = {
                **prev,
                "canonical_game_id": prev.get("canonical_game_id") or row.get("canonical_game_id", ""),
                "platform": next_plat or row["platform"],
                "product_status": row["product_status"],
                "includes_late_pledge": bool(prev.get("includes_late_pledge") or row.get("includes_late_pledge") or not row.get("launch_date")),
                "units_or_backers": max(prev["units_or_backers"], row["units_or_backers"]),
                "revenue_orig": max(prev["revenue_orig"], row["revenue_orig"]),
                "currency_orig": row["currency_orig"] if row["revenue_orig"] >= prev["revenue_orig"] else prev["currency_orig"],
                "launch_date": prev.get("launch_date") or row.get("launch_date", ""),
                "end_date": prev.get("end_date") or row.get("end_date", ""),
                "rule_category": prev.get("rule_category") or row.get("rule_category", ""),
            }

    for row in [*modian_rows, *(aiwan_rows or [])]:
        if is_excluded_tabletop_record(row):
            continue
        key = row.get("_cf_key") or _slug_from_project_url(row.get("source_url", "")) or f"cn:{row['title']}"
        if row.get("platform") == "Modian":
            key = _slug_from_project_url(row.get("source_url", "")) or key
        prev = merged_by_key.get(key)
        if prev is None:
            merged_by_key[key] = row
        else:
            is_live = prev.get("product_status") == "live_crowdfunding" or row.get("product_status") == "live_crowdfunding"
            merged_by_key[key] = {
                **prev,
                "canonical_game_id": prev.get("canonical_game_id") or row.get("canonical_game_id", ""),
                "creator": prev.get("creator") or row.get("creator", ""),
                "product_status": "live_crowdfunding" if is_live else row.get("product_status", prev.get("product_status", "ended")),
                "units_or_backers": max(prev["units_or_backers"], row["units_or_backers"]),
                "revenue_orig": max(prev["revenue_orig"], row["revenue_orig"]),
                "launch_date": row.get("launch_date") or prev.get("launch_date", ""),
                "end_date": row.get("end_date") or prev.get("end_date", ""),
                "rule_category": row.get("rule_category") or prev.get("rule_category", ""),
            }

    return list(merged_by_key.values())


def _apply_cached_title_translations(records: list[dict[str, Any]], retail_trends: list[dict[str, Any]]) -> None:
    """Populate `name_zh` from cache, then batch-translate any remaining non-Chinese titles zero-key."""
    cache = load_translation_cache()
    missing_titles: list[str] = []

    def _collect_item(title: str, existing_zh: str) -> str:
        clean = str(title or "").strip()
        if existing_zh:
            return existing_zh
        if not clean or is_mostly_chinese(clean):
            return ""
        hit = cache.get(make_translation_key(clean, "")) or cache.get(f"title:{clean.lower()}")
        if hit and hit.get("title_zh"):
            return str(hit["title_zh"])
        if clean not in missing_titles:
            missing_titles.append(clean)
        return ""

    for row in records:
        zh = _collect_item(row.get("title") or row.get("name") or "", str(row.get("name_zh") or ""))
        if zh:
            row["name_zh"] = zh
    for block in retail_trends:
        for item in block.get("items") or []:
            zh = _collect_item(item.get("name") or "", str(item.get("name_zh") or ""))
            if zh:
                item["name_zh"] = zh

    if not missing_titles:
        return

    translated = translate_texts_zero_key(missing_titles)
    new_map: dict[str, str] = {}
    cache_dirty = False
    for src, zh_raw in zip(missing_titles, translated):
        zh = polish_translation(zh_raw, src)
        if zh:
            new_map[src] = zh
            cache[make_translation_key(src, "")] = {"title_zh": zh, "summary_zh": ""}
            cache_dirty = True
    if cache_dirty:
        save_translation_cache(cache)

    if new_map:
        for row in records:
            if not row.get("name_zh"):
                title = str(row.get("title") or row.get("name") or "").strip()
                if title in new_map:
                    row["name_zh"] = new_map[title]
        for block in retail_trends:
            for item in block.get("items") or []:
                if not item.get("name_zh"):
                    title = str(item.get("name") or "").strip()
                    if title in new_map:
                        item["name_zh"] = new_map[title]


def build_live_boards(
    live_rows: list[dict[str, Any]],
    *,
    ref_date: date | None = None,
    fx_rates: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Build the live-crowdfunding scope: only 2 boards (sales / revenue).

    Every live campaign launched within the past year, so `total` and `New` boards were
    identical — keep just one sales board and one revenue board.
    """
    base = compute_top20_boards(
        live_rows,
        ref_date=ref_date,
        fx_rates=fx_rates,
        exclude_non_rule=True,
        channel_scope="正在众筹中",
    )
    by_id = {b["id"]: b for b in base.get("boards") or []}
    specs = [
        ("total_sales", "live_sales", "正在众筹 · 销量排行", "当前正在众筹项目 TOP20 · 支持人数（近似销量）｜多币种折算CNY"),
        ("total_revenue", "live_revenue", "正在众筹 · 销额排行", "当前正在众筹项目 TOP20 · 认缴金额（折合 CNY）｜多币种折算CNY"),
    ]
    out: list[dict[str, Any]] = []
    for src_id, new_id, title, subtitle in specs:
        src = by_id.get(src_id)
        if not src:
            continue
        board = dict(src)
        board["id"] = new_id
        board["title"] = title
        board["subtitle"] = subtitle
        board.pop("live_best", None)
        out.append(board)
    return out


def refresh_boardgame_rankings(ref_date: date | None = None) -> tuple[Path, dict[str, Any]]:
    """Fetch live boardgame crowdfunding TOP20 & retail trends and persist `boardgame.json`."""
    anchor = ref_date or date.today()
    today_iso = anchor.isoformat()

    with ThreadPoolExecutor(max_workers=6) as pool:
        f_fx = pool.submit(fetch_fx_rates_to_cny)
        f_tta = pool.submit(collect_tta_crowdfunding, today_iso)
        f_gf = pool.submit(collect_gamefound_crowdfunding)
        f_md = pool.submit(collect_modian_crowdfunding)
        f_aw = pool.submit(collect_aiwanlands_cn_2026)
        f_retail = pool.submit(collect_retail_trends)

        fx_rates, fx_stamp = f_fx.result()
        tta_rows = f_tta.result()
        gf_rows = f_gf.result()
        modian_rows = f_md.result()
        aiwan_rows = f_aw.result()
        retail_trends = f_retail.result()

    prev_bg = load_rankings("boardgame") or {}
    retail_trends = merge_retail_trends_with_fallback(retail_trends, prev_bg.get("retail_trends"))
    if not any(b.get("id") == "amazon_boardgame_reviews" and b.get("items") for b in retail_trends):
        amz_us_merged = [b for b in retail_trends if b.get("id") == "amazon_us" and b.get("items")]
        rev_fallback = _build_amazon_review_momentum_block(
            amz_us_merged,
            block_id="amazon_boardgame_reviews",
            title="评论存量热度 · Amazon 桌游评论量 TOP20",
            region="美国 · 评论存量",
            source_url="https://www.amazon.com/Best-Sellers-Toys-Games-Board-Games/zgbs/toys-and-games/166225011",
        )
        if rev_fallback:
            retail_trends.insert(-1 if retail_trends and retail_trends[-1].get("id") == "retail_blindspots" else len(retail_trends), rev_fallback)
    combined = _merge_crowdfunding_sources(tta_rows, gf_rows, modian_rows, aiwan_rows)
    _apply_cached_title_translations(combined, retail_trends)

    source_note = (
        f"全球众筹 / 预售硬数榜（TTA + Gamefound + 摩点 + 新物集[2026年鉴]，{datetime.now().strftime('%Y-%m-%d %H:%M')}，"
        f"FX={fx_stamp}；支持人数近似销量，不含配件/升级包）"
    )
    payload = compute_top20_boards(
        combined,
        ref_date=anchor,
        source_note=source_note,
        fx_rates=fx_rates,
        exclude_non_rule=True,
        channel_scope="全球众筹 / 预售硬数榜",
        retail_trends=retail_trends,
    )
    cn_rows = [r for r in combined if r.get("region") == "CN" or r.get("platform") in ("Modian", "新物集")]
    live_rows = [r for r in combined if r.get("product_status") == "live_crowdfunding"]
    if cn_rows:
        payload["boards_cn"] = compute_top20_boards(
            cn_rows,
            ref_date=anchor,
            fx_rates=fx_rates,
            exclude_non_rule=True,
        )["boards"]
    if live_rows:
        payload["boards_live"] = build_live_boards(live_rows, ref_date=anchor, fx_rates=fx_rates)
    payload["fx_to_cny"] = fx_rates
    saved_path = save_rankings("boardgame", payload)
    return saved_path, payload


def refresh_furniture_retail_trends() -> tuple[Path, dict[str, Any]]:
    """Refresh free Amazon US furniture/bedding retail trends while preserving monthly Qingtong TOP20 boards."""
    existing = load_rankings("furniture") or compute_top20_boards(
        [],
        source_note="情报通月度床垫榜单（待每月手动导入）",
    )
    fresh_trends = collect_furniture_retail_trends()
    merged_trends = merge_retail_trends_with_fallback(fresh_trends, existing.get("retail_trends"))
    _apply_cached_title_translations([], merged_trends)
    existing["retail_trends"] = merged_trends
    existing["retail_trends_updated_at"] = datetime.now().isoformat(timespec="seconds")
    saved_path = save_rankings("furniture", existing)
    return saved_path, existing


def save_boardgame_title_translations(mapping: dict[str, str], rankings_payload: dict[str, Any] | None = None) -> None:
    """Safely merge `{english_title: chinese_title}` into `translation_cache.json` and active `boardgame.json`."""
    cache = load_translation_cache()
    for en_title, zh_title in mapping.items():
        clean_en = en_title.strip()
        clean_zh = zh_title.strip()
        if not clean_en or not clean_zh:
            continue
        cache[make_translation_key(clean_en, "")] = {"title_zh": clean_zh, "summary_zh": ""}
    save_translation_cache(cache)

    if rankings_payload:
        for board_group_key in ("boards", "boards_canonical"):
            for board in rankings_payload.get(board_group_key) or []:
                for item in board.get("items") or []:
                    en = str(item.get("name") or "").strip()
                    if en in mapping and mapping[en]:
                        item["name_zh"] = mapping[en]
        for block in rankings_payload.get("retail_trends") or []:
            for item in block.get("items") or []:
                en = str(item.get("name") or "").strip()
                if en in mapping and mapping[en]:
                    item["name_zh"] = mapping[en]
        save_rankings("boardgame", rankings_payload)
