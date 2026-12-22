"""Public retail and crowdfunding ranking collectors."""

from __future__ import annotations

import gzip
import json
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

UTC = timezone.utc
AMAZON_BASE = "https://www.amazon.com"

AMAZON_URLS = {
    "boardgame": {
        "best": [
            (
                "Amazon 桌游畅销榜",
                "https://www.amazon.com/Best-Sellers-Toys-Games-Board-Games/zgbs/toys-and-games/166225011",
            )
        ],
        "new": [
            (
                "Amazon 桌游新品榜",
                "https://www.amazon.com/gp/new-releases/toys-and-games/166225011",
            )
        ],
    },
    "furniture": {
        "best": [
            (
                "Amazon 家具畅销榜",
                "https://www.amazon.com/Best-Sellers-Home-Kitchen-Furniture/zgbs/home-garden/1063306",
            ),
            (
                "Amazon 寝具畅销榜",
                "https://www.amazon.com/Best-Sellers-Home-Kitchen-Bedding/zgbs/home-garden/1063252",
            ),
        ],
        "new": [
            (
                "Amazon 家具新品榜",
                "https://www.amazon.com/gp/new-releases/home-garden/1063306",
            ),
            (
                "Amazon 寝具新品榜",
                "https://www.amazon.com/gp/new-releases/home-garden/1063252",
            ),
        ],
    },
}

KICKSTARTER_INDEX = "https://webrobots.io/kickstarter-datasets/"
FURNITURE_INCLUDE = re.compile(
    r"\b(?:sofa|couch|sectional|mattress|bed frame|bedding|sheet set|pillow|"
    r"office chair|ergonomic chair|armchair|dining chair|wardrobe|cabinet|"
    r"bookshelf|bookcase|side table|coffee table|dining table|nightstand|"
    r"dresser|storage cabinet|shoe rack|rug|home decor|table lamp|floor lamp|"
    r"modular sofa|recliner|headboard)\b",
    re.I,
)
FURNITURE_EXCLUDE = re.compile(
    r"\b(?:toy|fan|scooter|player|toolbox|torch|grip|charger|keyboard|mouse|"
    r"phone|laptop|audio|camera|watch|gimbal|projector|vacuum|garden|garage|"
    r"model car|camping|flashlight|edc|plush|pet|dog|cat|baby|stroller|"
    r"power bank|speaker|microphone|drone|puppy|puppies|calming pillow|"
    r"foam pit|playroom|card display|cards|garage kit)\b",
    re.I,
)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_number(value: str) -> Optional[int]:
    match = re.search(r"([\d,]+)", value or "")
    if not match:
        return None
    try:
        return int(match.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_float(value: str) -> Optional[float]:
    match = re.search(r"([\d,]+(?:\.\d+)?)", value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def fetch_fx(session: requests.Session) -> Dict[str, Any]:
    default: Dict[str, Any] = {"base": "USD", "rates": {}, "updatedAt": None, "ok": False, "error": ""}
    try:
        response = session.get("https://open.er-api.com/v6/latest/USD", timeout=(6, 15))
        response.raise_for_status()
        payload = response.json()
        if payload.get("result") != "success":
            raise ValueError("FX provider returned non-success")
        default.update(
            {
                "rates": payload.get("rates", {}),
                "updatedAt": payload.get("time_last_update_utc"),
                "ok": True,
            }
        )
    except Exception as exc:
        default["error"] = f"{type(exc).__name__}: {exc}"[:200]
    return default


def parse_price(price_text: str) -> Tuple[Optional[float], Optional[str]]:
    cleaned = re.sub(r"\s+", " ", price_text or "").strip()
    match = re.search(r"\b([A-Z]{3})\s*([\d,]+(?:\.\d+)?)", cleaned)
    if match:
        return parse_float(match.group(2)), match.group(1)
    symbol_map = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY", "￥": "CNY"}
    for symbol, code in symbol_map.items():
        if symbol in cleaned:
            return parse_float(cleaned.replace(symbol, "")), code
    return None, None


def convert_to_cny(amount: Optional[float], currency: Optional[str], fx: Dict[str, Any]) -> Optional[float]:
    if amount is None or not currency or not fx.get("ok"):
        return None
    rates = fx.get("rates", {})
    cny_rate = rates.get("CNY")
    unit_rate = rates.get(currency)
    if not cny_rate or not unit_rate:
        return None
    return round(amount / float(unit_rate) * float(cny_rate), 1)


def parse_amazon_html(
    html: str,
    page_url: str,
    list_key: str,
    list_label: str,
    fetched_at: datetime,
) -> List[Dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    rows: List[Dict[str, Any]] = []
    for card in soup.select('[id^="gridItemRoot"]'):
        rank_text = card.select_one(".zg-bdg-text").get_text(" ", strip=True) if card.select_one(".zg-bdg-text") else ""
        platform_rank = parse_number(rank_text)
        anchor = card.select_one('a[href*="/dp/"]')
        if not anchor:
            continue
        source_url = urljoin(AMAZON_BASE, anchor.get("href", ""))
        image = card.select_one("img")
        title = ""
        if image and image.get("alt"):
            title = image["alt"].strip()
        if not title:
            title_node = card.select_one('[class*="line-clamp"]')
            title = title_node.get_text(" ", strip=True) if title_node else ""
        if not title:
            continue
        anchor_label = card.select_one('a[href*="/product-reviews/"]')
        rating = None
        ratings_count = None
        if anchor_label:
            aria = anchor_label.get("aria-label", "")
            rating_match = re.search(r"([\d.]+) out of 5 stars", aria)
            count_match = re.search(r"([\d,]+) ratings?", aria)
            if rating_match:
                rating = float(rating_match.group(1))
            if count_match:
                ratings_count = int(count_match.group(1).replace(",", ""))
        price_node = card.select_one('[class*="a-color-price"]')
        price_text = " ".join(price_node.get_text(" ", strip=True).split()) if price_node else ""
        price_amount, price_currency = parse_price(price_text)
        image_url = ""
        if image and image.get("src"):
            image_url = urljoin(AMAZON_BASE, image["src"])
        rows.append(
            {
                "listKey": list_key,
                "platformRank": platform_rank,
                "rankText": f"{list_label} #{platform_rank}" if platform_rank else list_label,
                "title": title,
                "titleOriginal": title,
                "titleZh": "",
                "summaryOriginal": "",
                "summaryZh": "",
                "brand": "",
                "priceText": price_text,
                "priceAmount": price_amount,
                "priceCurrency": price_currency,
                "priceCny": None,
                "rating": rating,
                "ratingsCount": ratings_count,
                "pledgedUsd": None,
                "pledgedOriginal": "",
                "backersCount": None,
                "goalUsd": None,
                "percentFunded": None,
                "deadline": None,
                "launchedAt": None,
                "imageUrl": image_url,
                "sourceName": list_label,
                "sourceNameZh": list_label,
                "sourceTier": "primary",
                "sourceUrl": source_url,
                "fetchedAt": iso(fetched_at),
                "basis": "",
            }
        )
    return rows


def fetch_amazon_lists(
    board: str,
    kind: str,
    session: requests.Session,
    fetched_at: datetime,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    statuses: List[Dict[str, Any]] = []
    list_key = "retail_rank" if kind == "best" else "new_release"
    for label, url in AMAZON_URLS[board][kind]:
        status: Dict[str, Any] = {
            "name": label,
            "nameZh": label,
            "url": url,
            "ok": False,
            "rows": 0,
            "error": "",
        }
        try:
            response = session.get(
                url,
                timeout=(8, 25),
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            response.raise_for_status()
            parsed = parse_amazon_html(response.text, url, list_key, label, fetched_at)
            if not parsed:
                raise ValueError("页面中未解析到商品卡片")
            rows.extend(parsed)
            status["rows"] = len(parsed)
            status["ok"] = True
        except Exception as exc:
            status["error"] = f"{type(exc).__name__}: {exc}"[:240]
        statuses.append(status)
    return rows, statuses


def latest_kickstarter_dataset_url(session: requests.Session) -> str:
    response = session.get(KICKSTARTER_INDEX, timeout=(8, 25))
    response.raise_for_status()
    urls = re.findall(
        r"https://s3\.amazonaws\.com/weruns/forfun/Kickstarter/Kickstarter_[^\"'<>\s]+?\.json\.gz",
        response.text,
    )
    if not urls:
        raise ValueError("未在 Web Robots 页面找到 Kickstarter JSON 数据集")
    return sorted(set(urls), reverse=True)[0]


def fetch_kickstarter_rankings(
    session: requests.Session,
    now: datetime,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    status: Dict[str, Any] = {
        "name": "Kickstarter 公开众筹数据集",
        "nameZh": "Kickstarter 公开众筹数据集",
        "url": KICKSTARTER_INDEX,
        "ok": False,
        "rows": 0,
        "error": "",
        "datasetUrl": "",
        "datasetRunAt": None,
    }
    result: Dict[str, List[Dict[str, Any]]] = {"boardgame": [], "furniture": []}
    try:
        dataset_url = latest_kickstarter_dataset_url(session)
        status["datasetUrl"] = dataset_url
        date_match = re.search(r"Kickstarter_(\d{4}-\d{2}-\d{2})", dataset_url)
        if date_match:
            status["datasetRunAt"] = f"{date_match.group(1)}T00:00:00Z"
        cutoff = time.time() - 365 * 86400
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "kickstarter.json.gz"
            with session.get(dataset_url, stream=True, timeout=(10, 120)) as response:
                response.raise_for_status()
                with archive.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            handle.write(chunk)
            with gzip.open(archive, "rt", encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    try:
                        data = json.loads(line).get("data", {})
                    except Exception:
                        continue
                    if data.get("state") != "successful":
                        continue
                    launched_at = data.get("launched_at") or 0
                    if launched_at < cutoff:
                        continue
                    name = str(data.get("name", "")).strip()
                    blurb = str(data.get("blurb", "")).strip()
                    if not name:
                        continue
                    category_name = str((data.get("category") or {}).get("name", ""))
                    text = f"{name} {blurb}"
                    target = None
                    if category_name == "Tabletop Games":
                        target = "boardgame"
                    elif category_name in ("Design", "Product Design", "Home"):
                        if FURNITURE_INCLUDE.search(text) and not FURNITURE_EXCLUDE.search(text):
                            target = "furniture"
                    if target is None:
                        continue
                    pledged_usd = float(data.get("usd_pledged") or 0)
                    if pledged_usd <= 0:
                        continue
                    creator = data.get("creator") or {}
                    photo = data.get("photo") or {}
                    image_url = photo.get("full") or photo.get("small") or photo.get("med") or ""
                    source_url = ((data.get("urls") or {}).get("web") or {}).get("project") or ""
                    if not source_url:
                        slug = data.get("slug")
                        creator_slug = creator.get("slug")
                        if slug and creator_slug:
                            source_url = f"https://www.kickstarter.com/projects/{creator_slug}/{slug}"
                    goal = float(data.get("goal") or 0)
                    static_rate = float(data.get("static_usd_rate") or 1)
                    deadline = data.get("deadline")
                    result[target].append(
                        {
                            "listKey": "crowdfunding",
                            "platformRank": None,
                            "rankText": "",
                            "title": name,
                            "titleOriginal": name,
                            "titleZh": "",
                            "summaryOriginal": blurb,
                            "summaryZh": "",
                            "brand": str(creator.get("name", "")),
                            "priceText": "",
                            "priceAmount": None,
                            "priceCurrency": None,
                            "priceCny": None,
                            "rating": None,
                            "ratingsCount": None,
                            "pledgedUsd": pledged_usd,
                            "pledgedOriginal": f"{data.get('currency_symbol', '')}{int(data.get('pledged') or 0):,}",
                            "backersCount": data.get("backers_count"),
                            "goalUsd": round(goal * static_rate, 2) if goal else None,
                            "percentFunded": round(float(data.get("percent_funded") or 0), 1),
                            "deadline": iso(datetime.fromtimestamp(deadline, tz=UTC)) if deadline else None,
                            "launchedAt": iso(datetime.fromtimestamp(launched_at, tz=UTC)),
                            "imageUrl": image_url,
                            "sourceName": "Kickstarter / Web Robots",
                            "sourceNameZh": "Kickstarter 众筹平台 / Web Robots 月度快照",
                            "sourceTier": "primary",
                            "sourceUrl": source_url,
                            "fetchedAt": iso(now),
                            "datasetUrl": dataset_url,
                            "basis": "",
                        }
                    )
        for board in ("boardgame", "furniture"):
            result[board].sort(key=lambda row: row.get("pledgedUsd") or 0, reverse=True)
        status["rows"] = len(result["boardgame"]) + len(result["furniture"])
        status["ok"] = True
    except Exception as exc:
        status["error"] = f"{type(exc).__name__}: {exc}"[:240]
    return result, status


def enrich_ranking_rows(rows: List[Dict[str, Any]], fx: Dict[str, Any], now: datetime) -> None:
    for row in rows:
        if row.get("priceAmount") is not None:
            row["priceCny"] = convert_to_cny(row["priceAmount"], row.get("priceCurrency"), fx)
        if row.get("pledgedUsd") is not None:
            row["pledgedCny"] = convert_to_cny(row["pledgedUsd"], "USD", fx)
        if row.get("goalUsd") is not None:
            row["goalCny"] = convert_to_cny(row["goalUsd"], "USD", fx)


def build_rankings(
    board: str,
    session: requests.Session,
    now: datetime,
    translate_fn: Callable[[str], str],
    translate_many_fn: Optional[Callable[[List[str]], List[str]]] = None,
) -> Dict[str, Any]:
    fx = fetch_fx(session)
    best_rows, best_statuses = fetch_amazon_lists(board, "best", session, now)
    new_rows, new_statuses = fetch_amazon_lists(board, "new", session, now)
    kickstarter_rows, kickstarter_status = fetch_kickstarter_rankings(session, now)

    def assign_rows(source_rows: List[Dict[str, Any]], limit_per_list: int) -> List[Dict[str, Any]]:
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for row in source_rows:
            grouped.setdefault(row["sourceName"], []).append(row)
        output: List[Dict[str, Any]] = []
        for label, items in grouped.items():
            items.sort(key=lambda row: row.get("platformRank") or 9999)
            output.extend(items[:limit_per_list])
        for index, row in enumerate(output, 1):
            row["rank"] = index
            row["listLabel"] = row["sourceName"]
        return output

    retail = assign_rows(best_rows, 20 if board == "boardgame" else 10)
    new_releases = assign_rows(new_rows, 20 if board == "boardgame" else 10)
    review_pool = []
    for row in best_rows:
        if row.get("ratingsCount") is not None:
            review_pool.append({**row, "listKey": "review_momentum"})
    review_pool.sort(key=lambda row: row.get("ratingsCount") or 0, reverse=True)
    review = review_pool[:20]
    for index, row in enumerate(review, 1):
        row["rank"] = index
        row["rankText"] = f"评论量 #{index}"
        row["listLabel"] = "Amazon 评论量排序"

    crowdfunding = kickstarter_rows.get(board, [])
    crowdfunding = crowdfunding[: (20 if board == "boardgame" else 12)]
    for index, row in enumerate(crowdfunding, 1):
        row["rank"] = index
        row["rankText"] = f"众筹金额 #{index}"
        row["listLabel"] = "Kickstarter 过去 365 天成功项目"

    all_groups = (retail, new_releases, review, crowdfunding)
    translation_map: Dict[str, str] = {}
    texts_to_translate: List[str] = []
    for group in all_groups:
        for row in group:
            title = row.get("titleOriginal") or row.get("title") or ""
            summary = row.get("summaryOriginal") or ""
            if title and title not in texts_to_translate:
                texts_to_translate.append(title)
            if summary and summary not in texts_to_translate:
                texts_to_translate.append(summary)
    if translate_many_fn and texts_to_translate:
        translated_values = translate_many_fn(texts_to_translate)
        translation_map.update(dict(zip(texts_to_translate, translated_values)))
    for group in all_groups:
        enrich_ranking_rows(group, fx, now)
        for row in group:
            if not row.get("titleZh"):
                title = row.get("titleOriginal") or row.get("title") or ""
                row["titleZh"] = translation_map.get(title) or translate_fn(title)
            if row.get("summaryOriginal") and not row.get("summaryZh"):
                summary = row.get("summaryOriginal") or ""
                row["summaryZh"] = translation_map.get(summary) or translate_fn(summary)
            if row.get("listKey") == "crowdfunding":
                pledged = row.get("pledgedUsd") or 0
                cny = row.get("pledgedCny")
                cny_text = f"，约 ¥{cny:,.1f}" if cny is not None else ""
                row["basis"] = (
                    f"Kickstarter 过去 365 天成功项目：募资 US${pledged:,.0f}{cny_text}，"
                    f"支持者 {row.get('backersCount') or 0:,} 人，目标达成率 {row.get('percentFunded') or 0:.1f}%。"
                )
            elif row.get("listKey") == "review_momentum":
                row["basis"] = (
                    f"Amazon 公开评论量 {row.get('ratingsCount') or 0:,} 条，评分 {row.get('rating') or '—'}；"
                    "评论量是累计销量/热度信号，不等于当期销量。"
                )
            else:
                pieces = []
                if row.get("rankText"):
                    pieces.append(f"{row['rankText']}（平台公开排名）")
                if row.get("priceText"):
                    price_cny = row.get("priceCny")
                    pieces.append(
                        f"展示价 {row['priceText']}" + (f"（约 ¥{price_cny:,.1f}）" if price_cny is not None else "")
                    )
                if row.get("rating") is not None:
                    pieces.append(f"评分 {row['rating']}，评论量 {row.get('ratingsCount') or 0:,}")
                pieces.append("榜单单品排名不是全市场销量或 GMV")
                row["basis"] = "；".join(pieces) + "。"

    statuses = best_statuses + new_statuses + [kickstarter_status]
    ok_sources = sum(1 for status in statuses if status.get("ok"))
    total_rows = len(retail) + len(new_releases) + len(review) + len(crowdfunding)
    return {
        "status": "ok" if ok_sources == len(statuses) and total_rows > 0 else "degraded",
        "updatedAt": iso(now),
        "fx": fx,
        "sources": statuses,
        "methodology": (
            "榜单只使用可公开复核的数据：Amazon Best Sellers / New Releases 平台实时榜，"
            "以及 Web Robots 月度抓取的 Kickstarter 公开项目数据（过去 365 天成功项目）。"
            "平台榜排名是公开销售热度信号，不是全市场销量或 GMV；众筹金额按平台公开的 USD 募资额统计。"
        ),
        "rows": retail + new_releases + crowdfunding + review,
    }
