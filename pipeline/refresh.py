#!/usr/bin/env python3
"""Collect public RSS/Atom feeds into the static daily-info dataset."""

from __future__ import annotations

import argparse
import calendar
import copy
import hashlib
import html
import json
import math
import os
import re
import sys
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import feedparser
import ftfy
import requests
import yaml
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from .gtm import build_gtm as build_gtm_analysis
    from .market_data import build_rankings
    from .translation import has_chinese, translate_many, translate_text, translator_available
except ImportError:  # Running as ``python pipeline/refresh.py``.
    from gtm import build_gtm as build_gtm_analysis
    from market_data import build_rankings
    from translation import has_chinese, translate_many, translate_text, translator_available

try:
    from zoneinfo import ZoneInfo

    SHANGHAI = ZoneInfo("Asia/Shanghai")
except Exception:  # pragma: no cover - tzdata fallback
    SHANGHAI = timezone(timedelta(hours=8))

UTC = timezone.utc
ROOT = Path(__file__).resolve().parent.parent

BOARD_LABELS = {"ai": "AI资讯", "furniture": "家具资讯", "boardgame": "桌游资讯"}
CATEGORY_LABELS = {
    "model": "模型",
    "harness": "Harness",
    "breakthrough": "能力突破",
    "deal": "订阅优惠",
    "vps": "VPS/机场",
    "brand": "品牌动态",
    "product": "新品/单品",
    "crowdfunding": "众筹",
    "market": "市场/行业",
    "expo": "展会",
    "regulation": "法规/政策",
    "report": "报告/研报",
    "review": "评论/口碑",
    "submission": "个人工作室投稿",
}
SCOPE_LABELS = {
    "uk": "英国市场口径",
    "north_america": "北美口径",
    "europe": "欧洲口径",
    "china": "中国口径",
    "global": "全球口径",
}
TIER_LABELS = {
    "primary": "一手官方",
    "industry": "行业媒体",
    "deep": "深度媒体",
    "design": "设计媒体",
    "review": "评测拆解",
    "aggregator": "聚合发现",
    "compiled": "编译线索",
    "community": "社群舆情",
}
TIER_WEIGHTS = {
    "primary": 100,
    "industry": 82,
    "deep": 86,
    "design": 72,
    "review": 68,
    "aggregator": 45,
    "compiled": 42,
    "community": 32,
}
SOURCE_NAME_ZH = {
    "openai_news": "OpenAI 新闻",
    "google_ai_blog": "Google AI 官方博客",
    "deepmind_blog": "Google DeepMind 官方博客",
    "huggingface_blog": "Hugging Face 官方博客",
    "github_codex_releases": "OpenAI Codex 版本发布",
    "github_claude_code_releases": "Claude Code 版本发布",
    "github_gemini_cli_releases": "Gemini CLI 版本发布",
    "qbitai": "量子位",
    "techcrunch_ai": "TechCrunch AI 频道",
    "theverge_ai": "The Verge AI 频道",
    "ars_ai": "Ars Technica AI 频道",
    "mit_technology_review_ai": "MIT 科技评论 AI",
    "github_blog_ai": "GitHub 博客 AI 与机器学习",
    "bedding_news_now": "Bedding News Now 寝具新闻",
    "bedtimes": "BedTimes 床品时代",
    "home_news_now": "Home News Now 家居新闻",
    "dezeen": "Dezeen 设计杂志",
    "design_milk": "Design Milk 设计媒体",
    "designboom": "Designboom 设计邦",
    "boardgamewire": "BoardGameWire 桌游行业媒体",
    "icv2": "ICv2 收藏与游戏零售媒体",
    "rascal_news": "Rascal News 桌游深度媒体",
    "tabletop_gaming": "Tabletop Gaming 桌游杂志",
    "geeknative": "Geek Native 极客文化媒体",
    "boardgamequest": "Board Game Quest 桌游评测",
    "meeple_mountain": "Meeple Mountain 桌游评测",
}
SOURCE_NAME_TO_ZH: Dict[str, str] = {}

TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "source",
}
MUST_WORDS = (
    "launch",
    "launches",
    "launched",
    "release",
    "releases",
    "released",
    "unveil",
    "unveils",
    "announces",
    "announced",
    "acquires",
    "acquisition",
    "recall",
    "recalls",
    "bans",
    "banned",
    "lawsuit",
    "security",
    "benchmark",
    "state-of-the-art",
    "raises",
    "funding",
    "earnings",
    "revenue",
    "tariff",
    "regulation",
    "breach",
    "发布",
    "推出",
    "收购",
    "召回",
    "禁令",
    "融资",
    "财报",
    "营收",
    "开源",
)
CJK_RE = re.compile(r"[\u3400-\u9fff]")
SPACE_RE = re.compile(r"\s+")


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def compute_publish_at(local_now: datetime, scheduled: bool) -> datetime:
    local_now = local_now.astimezone(SHANGHAI)
    if scheduled:
        return local_now.replace(hour=6, minute=0, second=0, microsecond=0).astimezone(UTC)
    return local_now.astimezone(UTC)


def canonicalize_url(value: str) -> str:
    if not value:
        return ""
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https"):
        return ""
    query = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered.startswith("utm_") or lowered in TRACKING_PARAMS:
            continue
        query.append((key, val))
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urlunparse(
        (
            "https",
            parsed.netloc.lower(),
            path,
            "",
            urlencode(sorted(query)),
            "",
        )
    )


def strip_html(value: str, limit: int = 900) -> str:
    if not value:
        return ""
    decoded = html.unescape(value)
    if "<" in decoded and ">" in decoded:
        soup = BeautifulSoup(decoded, "html.parser")
        for bad in soup(["script", "style", "noscript"]):
            bad.decompose()
        text = soup.get_text(" ", strip=True)
    else:
        text = decoded
    text = ftfy.fix_text(SPACE_RE.sub(" ", text).strip())
    text = re.sub(
        r"\s*(The post .+? appeared first on .+?\.|Continue reading\.{0,3}|Read more\.{0,3})\s*$",
        "",
        text,
        flags=re.I,
    )
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def clean_summary(title: str, value: str) -> str:
    text = strip_html(value, limit=1200)
    if not text:
        return ""
    title_norm = title_key(title)
    parts = re.split(r"(?<=[.!?。！？])\s+|\s+[|•]\s+", text)
    kept: List[str] = []
    seen = set()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        key = title_key(part)
        if not key or key == title_norm or key in seen:
            continue
        seen.add(key)
        kept.append(part)
    text = " ".join(kept) if kept else text
    # Some feeds repeat a headline-like clause without punctuation.
    text = re.sub(r"(.{24,140}?)(?:\s+\1)+", r"\1", text)
    if len(text) > 900:
        text = text[:899].rstrip() + "…"
    return text


def clip_text(value: str, limit: int = 140) -> str:
    text = SPACE_RE.sub(" ", value or "").strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    cut = max(window.rfind("。"), window.rfind("！"), window.rfind("？"), window.rfind(". "))
    if cut >= int(limit * 0.55):
        return window[: cut + 1].strip()
    if " " in window:
        window = window.rsplit(" ", 1)[0]
    return window.rstrip("，,；;: ") + "…"


def entry_datetime(entry: Any) -> Optional[datetime]:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime.fromtimestamp(calendar.timegm(parsed[:9]), tz=UTC)
            except (ValueError, OverflowError):
                continue
    return None


def entry_image(entry: Any) -> str:
    candidates: List[str] = []
    for media in entry.get("media_content", []) or []:
        if media.get("url"):
            candidates.append(media["url"])
    for thumb in entry.get("media_thumbnail", []) or []:
        if thumb.get("url"):
            candidates.append(thumb["url"])
    for enclosure in entry.get("enclosures", []) or []:
        mime = str(enclosure.get("type", "")).lower()
        if enclosure.get("href") and (mime.startswith("image/") or not mime):
            candidates.append(enclosure["href"])
    for link in entry.get("links", []) or []:
        mime = str(link.get("type", "")).lower()
        if link.get("rel") == "enclosure" and link.get("href") and mime.startswith("image/"):
            candidates.append(link["href"])
    for candidate in candidates:
        if str(candidate).startswith(("http://", "https://")):
            return str(candidate)
    return ""


def classify_category(board: str, source: Dict[str, Any], title: str, summary: str) -> str:
    if source.get("default_category"):
        return str(source["default_category"])
    text = title.lower()
    full_text = f"{title} {summary}".lower()
    if board == "ai":
        if re.search(r"\bvps\b|机场|hosting|cloud server", text):
            return "vps"
        if re.search(
            r"(?:subscription|plan|deal|discount|promo|promotion|coupon).{0,35}(?:off|free|discount|优惠|折扣)|"
            r"(?:折扣|优惠|促销|限免|首年.{0,8}折|年付.{0,10}折)",
            text,
        ):
            return "deal"
        if re.search(
            r"coding agent|ai agent|claude code|codex|gemini cli|cursor|copilot|"
            r"ide\b|sdk\b|agent harness|智能体|编程助手|编程智能体",
            text,
        ):
            return "harness"
        if re.search(
            r"benchmark|state-of-the-art|\bsota\b|record|reasoning|research|paper|"
            r"open[- ]weight|new model|突破|基准|论文|推理|开源模型",
            text,
        ):
            return "breakthrough"
        return "model"

    if board == "furniture":
        if re.search(
            r"recall|banned?|compliance|lawsuit|regulat|tariff|"
            r"召回|禁令|监管|合规|标准|关税|诉讼",
            text,
        ):
            return "regulation"
        if re.search(
            r"furniture fair|salone|milan design week|trade show|exhibition|"
            r"\bexpo\b|conference|summit|showroom opening|high point market|"
            r"las vegas market|展会|家具展|设计周|峰会|会议",
            text,
        ):
            return "expo"
        if re.search(
            r"\breport\b|\bsurvey\b|forecast|market size|index|association|"
            r"earnings|quarterly|sales (?:rose|grew|fell|up|down)|"
            r"insights?|lessons?|outlook|trends?|reflect|"
            r"报告|研报|调查|同比|环比|营收|增长|出口|趋势|洞察",
            text,
        ):
            return "report"
        if re.search(r"\breview\b|hands-on|tested|best .{0,20}(?:mattress|sofa|chair)|评测|测评|口碑", text):
            return "review"
        if re.search(
            r"(?:launch|unveil|introduc|debuts?|new|collection|showroom|design(?:ed)?).{0,60}"
            r"(?:sofa|chair|table|bed|mattress|bedding|pillow|cabinet|shelf|wardrobe|sideboard|"
            r"lamp|lighting|furniture|seating|upholstery|products?)|"
            r"(?:sofa|chair|table|bed|mattress|bedding|pillow|cabinet|shelf|wardrobe|sideboard|"
            r"lamp|lighting|furniture|seating|upholstery).{0,45}(?:launch|unveil|introduc|debut|collection)|"
            r"新品|发布|推出|亮相|首发.{0,16}(?:家具|床垫|沙发|桌椅|柜)|"
            r"(?:家具|床垫|沙发|桌椅|柜).{0,12}(?:新品|发布|推出|亮相|首发)",
            text,
        ):
            return "product"
        if re.search(
            r"acquire|merger|partnership|appoint|expand|opens|collaborat|"
            r"品牌|收购|合作|任命|扩张|开店",
            text,
        ):
            return "brand"
        return "market"

    if re.search(
        r"submission deadline|submissions? (?:are )?open|open call for|design contest|pitch your|投稿|征集|"
        r"dice con|bgm.{0,12}(?:展|游戏展)|原创游戏展",
        full_text,
    ):
        return "submission"
    if re.search(r"kickstarter|gamefound|backerkit|crowdfund|众筹|摩点", full_text):
        return "crowdfunding"
    if re.search(r"\breview\b|hands-on|impressions|preview|first look|评测|测评|口碑", text):
        return "review"
    if re.search(
        r"essen spiel|spiel essen|gen con|origins game fair|\bpax\b|"
        r"dice con|convention|board game expo|tabletop expo|展会|游戏展",
        text,
    ):
        return "expo"
    if re.search(r"recall|banned?|regulat|lawsuit|cpsc|召回|法规|禁令|诉讼", text):
        return "regulation"
    if re.search(
        r"\breport\b|\bsurvey\b|market|sales|revenue|earnings|data|"
        r"insights?|outlook|trends?|报告|营收|销售|趋势|洞察",
        text,
    ):
        return "report"
    if re.search(
        r"announce|reveal|unveil|launch|new (?:game|expansion|edition)|expansion|"
        r"edition|preorder|release|booster|card game|board game|tabletop game|"
        r"miniatures?|dice|pack|tins?|collect(?:ion|ible)|playtest|"
        r"首发|新品|发布|扩充|新版|卡牌|桌游|模型|骰子",
        text,
    ):
        return "product"
    if re.search(
        r"acquir|merger|partner|studio|publisher|appoint|layoff|"
        r"品牌|收购|合作|工作室|出版社|裁员",
        text,
    ):
        return "brand"
    return "market"


def title_key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "").lower()
    return "".join(ch for ch in text if ch.isalnum())


def title_tokens(value: str) -> set:
    text = unicodedata.normalize("NFKC", value or "").lower()
    words = set(re.findall(r"[a-z0-9]{2,}", text))
    cjk = re.findall(r"[\u3400-\u9fff]", text)
    words.update("".join(cjk[i : i + 2]) for i in range(max(0, len(cjk) - 1)))
    return words


def jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def infer_importance(source: Dict[str, Any], title: str) -> str:
    lowered = title.lower()
    if any(word in lowered for word in MUST_WORDS):
        return "must"
    if source.get("tier") == "primary" and int(source.get("weight", 0)) >= 96:
        return "must"
    return "worth"


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=1,
        connect=1,
        read=1,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": "daily-info/1.0 (+https://github.com/ChenJJ-DZL/daily-info)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html, */*",
        }
    )
    return session


def fetch_source(
    board: str,
    source: Dict[str, Any],
    session: requests.Session,
    now: datetime,
    max_age_days: int,
    timeout: Tuple[int, int],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    started = time.monotonic()
    status: Dict[str, Any] = {
        "id": source["id"],
        "board": board,
        "name": source["name"],
        "nameZh": SOURCE_NAME_ZH.get(source["id"], source["name"]),
        "url": source["url"],
        "tier": source.get("tier", "industry"),
        "weight": int(source.get("weight", 0)),
        "ok": False,
        "httpStatus": None,
        "error": "",
        "durationMs": 0,
        "entries": 0,
        "kept": 0,
        "newestPublishedAt": None,
        "oldestPublishedAt": None,
    }
    items: List[Dict[str, Any]] = []
    try:
        response = session.get(source["url"], timeout=timeout)
        status["httpStatus"] = response.status_code
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        if parsed.bozo and not parsed.entries:
            raise ValueError(f"feed parse error: {parsed.bozo_exception}")
        entries = list(parsed.entries or [])[: int(source.get("max_entries", 40))]
        status["entries"] = len(entries)
        status["ok"] = True
        include_any = [str(x).lower() for x in source.get("include_any", [])]
        exclude_any = [str(x).lower() for x in source.get("exclude_any", [])]
        cutoff = now - timedelta(days=max_age_days)
        newest: Optional[datetime] = None
        oldest: Optional[datetime] = None

        for entry in entries:
            published = entry_datetime(entry)
            if published is None or published < cutoff or published > now + timedelta(hours=6):
                continue
            title = strip_html(str(entry.get("title", "")), limit=260)
            if str(source.get("id", "")).endswith("_releases") and title.startswith("rust-v"):
                title = title[5:]
            raw_summary = ""
            if entry.get("content"):
                raw_summary = entry["content"][0].get("value", "")
            if not raw_summary:
                raw_summary = entry.get("summary") or entry.get("description") or ""
            summary = clean_summary(title, str(raw_summary))
            link = canonicalize_url(str(entry.get("link") or ""))
            if not title or not link:
                continue
            haystack = (title if source.get("title_only") else f"{title} {summary}").lower()
            if include_any and not any(word in haystack for word in include_any):
                continue
            if exclude_any and any(word in haystack for word in exclude_any):
                continue

            category = classify_category(board, source, title, summary)
            image_url = entry_image(entry)
            item = {
                "board": board,
                "category": category,
                "categoryLabel": CATEGORY_LABELS.get(category, category),
                "title": title,
                "titleZh": "",
                "summary": summary[:360] + ("…" if len(summary) > 360 else ""),
                "details": summary,
                "sourceName": source["name"],
                "sourceNameZh": SOURCE_NAME_ZH.get(source["id"], source["name"]),
                "sourceId": source["id"],
                "sourceTier": source.get("tier", "industry"),
                "sourceTierLabel": TIER_LABELS.get(source.get("tier", "industry"), source.get("tier", "")),
                "sourceType": source.get("source_type", "reported"),
                "scope": source.get("scope", "global"),
                "scopeLabel": SCOPE_LABELS.get(source.get("scope", "global"), "全球口径"),
                "sourceUrl": link,
                "publishedAt": iso(published),
                "fetchedAt": iso(now),
                "importance": infer_importance(source, title),
                "imageUrl": image_url,
                "watchHits": [],
                "citations": [
                    {
                        "sourceName": source["name"],
                        "sourceNameZh": SOURCE_NAME_ZH.get(source["id"], source["name"]),
                        "sourceId": source["id"],
                        "sourceUrl": link,
                        "sourceTier": source.get("tier", "industry"),
                        "publishedAt": iso(published),
                    }
                ],
                "_weight": max(int(source.get("weight", 0)), TIER_WEIGHTS.get(source.get("tier", "industry"), 50)),
                "_published": published,
            }
            items.append(item)
            newest = published if newest is None else max(newest, published)
            oldest = published if oldest is None else min(oldest, published)

        status["kept"] = len(items)
        if newest:
            status["newestPublishedAt"] = iso(newest)
        if oldest:
            status["oldestPublishedAt"] = iso(oldest)
    except Exception as exc:
        status["error"] = f"{type(exc).__name__}: {exc}"[:280]
    finally:
        status["durationMs"] = int((time.monotonic() - started) * 1000)
    return status, items


def dedupe_items(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    raw_items.sort(key=lambda item: (-int(item["_weight"]), -item["_published"].timestamp()))
    by_url: Dict[str, Dict[str, Any]] = {}
    by_title: Dict[str, Dict[str, Any]] = {}
    token_index: List[Tuple[set, set, datetime, Dict[str, Any]]] = []
    kept: List[Dict[str, Any]] = []

    for item in raw_items:
        key = title_key(item["title"])
        tokens = title_tokens(item["title"])
        combined_tokens = title_tokens(f"{item['title']} {item.get('details', '')[:220]}")
        duplicate: Optional[Dict[str, Any]] = by_url.get(item["sourceUrl"]) or by_title.get(key)
        if duplicate is None and len(tokens) >= 4:
            for known_tokens, known_combined, known_published, candidate in token_index[-500:]:
                title_similar = jaccard(tokens, known_tokens) >= 0.82
                time_close = abs((item["_published"] - known_published).total_seconds()) <= 3 * 86400
                summary_similar = time_close and jaccard(combined_tokens, known_combined) >= 0.62
                if title_similar or summary_similar:
                    duplicate = candidate
                    break
        if duplicate is not None:
            known_urls = {entry["sourceUrl"] for entry in duplicate["citations"]}
            if item["sourceUrl"] not in known_urls:
                duplicate["citations"].append(item["citations"][0])
            continue
        kept.append(item)
        by_url[item["sourceUrl"]] = item
        by_title[key] = item
        token_index.append((tokens, combined_tokens, item["_published"], item))
    return kept


def enrich_item(item: Dict[str, Any], session: requests.Session) -> Dict[str, Any]:
    if len(item.get("details", "")) >= 150 and item.get("imageUrl"):
        return item
    try:
        response = session.get(item["sourceUrl"], timeout=(6, 12), allow_redirects=True)
        content_type = response.headers.get("content-type", "")
        if response.status_code >= 400 or "html" not in content_type.lower():
            return item
        soup = BeautifulSoup(response.text[:600000], "html.parser")
        candidates = []
        for selector, attr in (
            ('meta[property="og:description"]', "content"),
            ('meta[name="description"]', "content"),
            ('meta[name="twitter:description"]', "content"),
        ):
            tag = soup.select_one(selector)
            if tag and tag.get(attr):
                candidates.append(str(tag.get(attr)))
        description = clean_summary(item["title"], " ".join(candidates))
        if description and len(description) > len(item.get("details", "")):
            item["details"] = description
            item["summary"] = description[:360] + ("…" if len(description) > 360 else "")
        if not item.get("imageUrl"):
            for selector, attr in (
                ('meta[property="og:image"]', "content"),
                ('meta[name="twitter:image"]', "content"),
            ):
                tag = soup.select_one(selector)
                if tag and tag.get(attr):
                    candidate = urljoin(response.url, str(tag.get(attr)))
                    if candidate.startswith(("http://", "https://")):
                        item["imageUrl"] = candidate
                        break
    except Exception:
        return item
    return item


def maybe_llm_enrich(board: str, items: List[Dict[str, Any]]) -> bool:
    api_key = os.getenv("LLM_API_KEY", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()
    if not api_key or not model:
        return False
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    endpoint = f"{base_url}/chat/completions"
    max_items = min(len(items), int(os.getenv("LLM_MAX_ITEMS", "36")))
    changed = False
    for start in range(0, max_items, 12):
        batch = items[start : start + 12]
        payload_items = [
            {
                "id": item["id"],
                "title": item["title"],
                "summary": item.get("details", "")[:500],
            }
            for item in batch
        ]
        prompt = (
            f"你是中文资讯编辑。为下列 {BOARD_LABELS[board]} 条目生成中文标题 title_zh 和不超过80字的中文摘要 summary_zh。"
            "必须忠实于给定文本，不补充未出现的数字或事实；保留产品与公司英文名，中文名放括号内。"
            "只返回 JSON 对象：{\"items\":[{\"id\":\"...\",\"title_zh\":\"...\",\"summary_zh\":\"...\"}]}。\n"
            + json.dumps(payload_items, ensure_ascii=False)
        )
        try:
            response = requests.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": "只输出有效 JSON，不要 Markdown。"},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=(10, 90),
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, re.S)
            if not match:
                continue
            data = json.loads(match.group(0))
            by_id = {item["id"]: item for item in batch}
            for row in data.get("items", []):
                item = by_id.get(str(row.get("id", "")))
                if not item:
                    continue
                title_zh = str(row.get("title_zh", "")).strip()[:160]
                summary_zh = str(row.get("summary_zh", "")).strip()[:220]
                if title_zh:
                    item["titleZh"] = title_zh
                    changed = True
                if summary_zh:
                    item["summaryZh"] = summary_zh
                    changed = True
        except Exception as exc:
            print(f"[warn] optional LLM batch failed on {board}: {exc}", file=sys.stderr)
            break
    return changed


def translate_board_items(items: List[Dict[str, Any]]) -> Tuple[int, int]:
    required = 0
    missing = 0
    pending: List[Tuple[Dict[str, Any], str, str]] = []
    for item in items:
        if not item.get("sourceNameZh"):
            item["sourceNameZh"] = SOURCE_NAME_ZH.get(
                item.get("sourceId", ""),
                SOURCE_NAME_TO_ZH.get(item.get("sourceName", ""), item.get("sourceName", "")),
            )
        for citation in item.get("citations", []):
            if not citation.get("sourceNameZh"):
                citation["sourceNameZh"] = SOURCE_NAME_ZH.get(
                    citation.get("sourceId", ""),
                    SOURCE_NAME_TO_ZH.get(citation.get("sourceName", ""), citation.get("sourceName", "")),
                )
        title = item.get("title", "")
        if title and not has_chinese(title):
            required += 1
            if not item.get("titleZh"):
                item["titleZh"] = translate_text(title)
            if not item.get("titleZh"):
                missing += 1
        for source_field, target_field in (("summary", "summaryZh"), ("details", "detailsZh")):
            text = item.get(source_field, "")
            if not text or has_chinese(text):
                continue
            if source_field == "details" and item.get("summaryZh") and text.strip() == item.get("summary", "").strip():
                item["detailsZh"] = item["summaryZh"]
                continue
            required += 1
            if not item.get(target_field):
                pending.append((item, target_field, text))
    unique_texts = list(dict.fromkeys(text for _, _, text in pending))
    if unique_texts:
        translations = translate_many(unique_texts)
        by_text = dict(zip(unique_texts, translations))
        for item, target_field, text in pending:
            item[target_field] = by_text.get(text, "")
    for item in items:
        for source_field, target_field in (("title", "titleZh"), ("summary", "summaryZh"), ("details", "detailsZh")):
            source_text = item.get(source_field, "")
            if source_text and not has_chinese(source_text) and not item.get(target_field):
                missing += 1
    return required, missing


def apply_watch_terms(items: List[Dict[str, Any]], terms: Iterable[str]) -> None:
    normalized = [str(term).strip() for term in terms if str(term).strip()]
    for item in items:
        text = f"{item['title']} {item.get('titleZh', '')} {item.get('details', '')} {item.get('summaryZh', '')}".lower()
        item["watchHits"] = [term for term in normalized if term.lower() in text]


def make_conclusions(items: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    def published_at(item: Dict[str, Any]) -> datetime:
        value = item.get("_published")
        if isinstance(value, datetime):
            return value
        raw = item.get("publishedAt")
        if raw:
            try:
                return parse_iso(str(raw))
            except Exception:
                pass
        return now

    def freshness_bucket(item: Dict[str, Any]) -> int:
        age_hours = max(0.0, (now - published_at(item)).total_seconds() / 3600)
        if age_hours <= 72:
            return 0
        if age_hours <= 168:
            return 1
        return 2

    selected = sorted(
        items,
        key=lambda item: (
            freshness_bucket(item),
            0 if item.get("importance") == "must" else 1,
            -int(item.get("_weight", 0)),
            -published_at(item).timestamp(),
        ),
    )[:7]
    conclusions = []
    for item in selected:
        title = item.get("titleZh") or item["title"]
        summary = item.get("summaryZh") or item.get("summary", "")
        if summary and title_key(summary) != title_key(title):
            text = f"{title}：{clip_text(summary, 150)}"
        else:
            text = title
        conclusions.append(
            {
                "text": text,
                "citations": item["citations"][:2],
                "itemId": item["id"],
            }
        )
    return conclusions


def impact_for(item: Dict[str, Any]) -> str:
    if item.get("category") == "regulation" or item.get("importance") == "must":
        return "high"
    if item.get("category") in ("brand", "product", "crowdfunding", "expo"):
        return "medium"
    return "low"


def build_gtm(board: str, items: List[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    if board not in ("furniture", "boardgame"):
        return {}
    rows: List[Dict[str, Any]] = []
    demand_categories = {"market", "report"}
    competitor_categories = {"brand", "product", "crowdfunding"}
    channel_categories = {"market", "expo", "report"}
    for item in items[:45]:
        category = item.get("category")
        common = {
            "name": item.get("titleZh") or item["title"],
            "conclusion": item.get("summaryZh") or item.get("summary") or item["title"],
            "facts": "",
            "metric": "",
            "recentMove": "",
            "detail": "",
            "rank": None,
            "chinaTop3": False,
            "imageUrl": item.get("imageUrl") or "",
            "sourceName": item["sourceName"],
            "sourceUrl": item["sourceUrl"],
            "sourceTier": item["sourceTier"],
            "updatedAt": item["publishedAt"],
            "basis": f"公开资讯线索：{item['sourceName']}，{item['publishedAt'][:10]}",
            "impact": impact_for(item),
            "priceAmount": None,
            "priceCurrency": None,
        }
        if category in demand_categories:
            rows.append(
                {
                    **common,
                    "kind": "demand_heat",
                    "section": "demand",
                    "action": "用原始来源复核品类需求与价格带，再决定是否投入渠道测试。",
                }
            )
        if category in competitor_categories:
            rows.append(
                {
                    **common,
                    "kind": "competitor_launch",
                    "section": "competitor",
                    "action": "跟踪竞品后续定价、渠道与用户反馈，评估是否跟进。",
                }
            )
        if category in channel_categories:
            rows.append(
                {
                    **common,
                    "kind": "channel_landscape" if category != "expo" else "regulation_calendar",
                    "section": "channel",
                    "action": "核对渠道、供给、成本或活动时间表，并更新本周行动清单。",
                }
            )
        if category == "regulation":
            rows.append(
                {
                    **common,
                    "kind": "threat",
                    "section": "decision",
                    "impact": "high",
                    "action": "本周核对适用市场、生效时间与合规负责人，形成风险预案。",
                }
            )
        elif category in ("product", "crowdfunding"):
            rows.append(
                {
                    **common,
                    "kind": "opportunity",
                    "section": "decision",
                    "action": "判断该产品/众筹是否值得跟踪或试点，以原文数据复核后再决策。",
                }
            )

    def section_summary(section: str, title: str) -> Optional[Dict[str, Any]]:
        section_rows = [row for row in rows if row["section"] == section]
        if not section_rows:
            return None
        top = section_rows[:3]
        text = f"{title}：当前自动聚合到 {len(section_rows)} 条线索，优先复核“" + "；".join(
            row["name"][:42] for row in top
        ) + "”。以上为自动初筛，事实与判断请回到原始来源核对。"
        citations = [
            {"sourceName": row["sourceName"], "sourceUrl": row["sourceUrl"]}
            for row in top
        ]
        return {"text": text, "citations": citations, "updatedAt": iso(now)}

    return {
        "tier": "automatic_triage",
        "note": "当前为基于公开资讯的自动初筛，不是人工投研结论；TOP10 名单尚未生成，避免用不完整数据编造名次。",
        "rows": rows,
        "summaries": {
            "decision": section_summary("decision", "决策线索"),
            "demand": section_summary("demand", "需求信号"),
            "competitor": section_summary("competitor", "竞品动作"),
            "channel": section_summary("channel", "渠道与供给"),
            "brands": None,
        },
    }


def make_quality(
    board: str,
    items: List[Dict[str, Any]],
    statuses: List[Dict[str, Any]],
    now: datetime,
    fresh_hours: int,
) -> Dict[str, Any]:
    def item_time(item: Dict[str, Any]) -> datetime:
        value = item.get("_published")
        if isinstance(value, datetime):
            return value
        raw = item.get("publishedAt")
        if raw:
            try:
                return parse_iso(str(raw))
            except Exception:
                pass
        return now

    total = len(items)
    ok_sources = sum(1 for status in statuses if status["ok"] and status["kept"] > 0)
    fetched_sources = sum(1 for status in statuses if status["ok"])
    total_sources = len(statuses)
    newest_age = None
    if items:
        newest = max(item_time(item) for item in items)
        newest_age = max(0.0, (now - newest).total_seconds() / 3600)
    last_24h = sum(1 for item in items if (now - item_time(item)).total_seconds() <= 86400)
    last_7d = sum(1 for item in items if (now - item_time(item)).total_seconds() <= 7 * 86400)
    image_count = sum(1 for item in items if item.get("imageUrl"))
    chinese_count = sum(
        1
        for item in items
        if item.get("titleZh") or CJK_RE.search(item.get("title", ""))
    )
    bilingual_required = 0
    bilingual_covered = 0
    for item in items:
        for source_field, target_field in (("title", "titleZh"), ("summary", "summaryZh"), ("details", "detailsZh")):
            source_text = item.get(source_field, "")
            if source_text and not has_chinese(source_text):
                bilingual_required += 1
                if item.get(target_field):
                    bilingual_covered += 1
    high_tier = sum(
        1
        for item in items
        if item.get("sourceTier") in ("primary", "industry", "deep", "design", "review")
    )
    citation_count = sum(1 for item in items if item.get("citations") and item.get("sourceUrl"))
    success_rate = fetched_sources / total_sources if total_sources else 0.0
    stale = newest_age is None or newest_age > fresh_hours
    critical_failures = [
        {"id": status["id"], "name": status["name"], "error": status["error"]}
        for status in statuses
        if not status["ok"] and int(status.get("weight", 0)) >= 90
    ]
    return {
        "totalItems": total,
        "sourcesTotal": total_sources,
        "sourcesFetched": fetched_sources,
        "sourcesWithItems": ok_sources,
        "sourceSuccessRate": round(success_rate, 3),
        "failedSources": [
            {"id": status["id"], "name": status["name"], "error": status["error"]}
            for status in statuses
            if not status["ok"] or status["kept"] == 0
        ],
        "criticalFailures": critical_failures,
        "averageFetchMs": int(sum(s["durationMs"] for s in statuses) / total_sources) if total_sources else 0,
        "newestItemAt": iso(newest) if items else None,
        "newestItemAgeHours": round(newest_age, 2) if newest_age is not None else None,
        "freshWithin24h": last_24h,
        "freshWithin7d": last_7d,
        "freshSlaHours": fresh_hours,
        "stale": stale,
        "imageUrlCoverage": f"{image_count}/{total}",
        "chineseTitleCoverage": f"{chinese_count}/{total}",
        "bilingualCoverage": f"{bilingual_covered}/{bilingual_required}",
        "bilingualMissing": max(0, bilingual_required - bilingual_covered),
        "highTierCoverage": f"{high_tier}/{total}",
        "citationCoverage": f"{citation_count}/{total}",
        "status": "ok"
        if (success_rate >= 0.8 and not critical_failures and not stale and total > 0)
        else "degraded",
    }


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(temp), str(path))


def update_history(path: Path, run_record: Dict[str, Any]) -> None:
    runs: List[Dict[str, Any]] = []
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(old, dict) and isinstance(old.get("runs"), list):
                runs = old["runs"]
        except Exception:
            runs = []
    runs.append(run_record)
    runs = runs[-104:]
    write_json(path, {"schema_version": 1, "runs": runs})


def previous_issue_for(current_path: Path, now: datetime) -> Optional[Dict[str, Any]]:
    if not current_path.exists():
        return None
    try:
        old = json.loads(current_path.read_text(encoding="utf-8"))
        old_issue = old.get("issue")
        publish_at = old.get("publishAt") or old.get("publish_at")
        if old_issue and publish_at and parse_iso(str(publish_at)) <= now:
            return old_issue
        return old.get("previous")
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=ROOT / "pipeline" / "sources.yaml")
    parser.add_argument("--watchlist", type=Path, default=ROOT / "pipeline" / "watchlist.yaml")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "data")
    parser.add_argument("--history", type=Path, default=ROOT / "docs" / "data" / "history.json")
    parser.add_argument("--scheduled", action="store_true", help="Publish the prepared issue at 06:00 Asia/Shanghai")
    parser.add_argument("--skip-enrich", action="store_true", help="Skip article metadata enrichment")
    parser.add_argument("--timeout", type=float, default=22.0)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    if os.getenv("SCHEDULED_RUN", "").lower() == "true":
        args.scheduled = True

    started_at = utc_now()
    local_now = started_at.astimezone(SHANGHAI)
    publish_at = compute_publish_at(local_now, args.scheduled)
    output_current = args.output / "current.json"
    previous_issue = previous_issue_for(output_current, started_at)

    config = yaml.safe_load(args.sources.read_text(encoding="utf-8"))
    watchlist = yaml.safe_load(args.watchlist.read_text(encoding="utf-8")) if args.watchlist.exists() else {}
    boards_config: Dict[str, Any] = config["boards"]
    for board_cfg in boards_config.values():
        for source in board_cfg["sources"]:
            SOURCE_NAME_TO_ZH[source["name"]] = SOURCE_NAME_ZH.get(source["id"], source["name"])
    session = make_session()
    timeout = (8, int(args.timeout))
    if not translator_available():
        print(
            "Argos en->zh model is not installed. Run `python pipeline/install_translator.py` first.",
            file=sys.stderr,
        )
        return 1

    jobs = []
    futures = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        for board, board_cfg in boards_config.items():
            for source in board_cfg["sources"]:
                futures.append(
                    executor.submit(
                        fetch_source,
                        board,
                        source,
                        session,
                        started_at,
                        int(board_cfg.get("max_age_days", 21)),
                        timeout,
                    )
                )
        results_by_board: Dict[str, List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]] = defaultdict(list)
        for future in as_completed(futures):
            status, items = future.result()
            results_by_board[status["board"]].append((status, items))
            state = "ok" if status["ok"] else "FAIL"
            print(
                f"[{state:4}] {status['board']:9} {status['name']:28} kept={status['kept']:3} "
                f"{status['durationMs']:5}ms {status['error'][:90]}"
            )

    boards_out: Dict[str, Any] = {}
    all_statuses: List[Dict[str, Any]] = []
    gtm: Dict[str, Any] = {}
    rankings: Dict[str, Any] = {}
    rankings_note = (
        "当前没有稳定、可复核的全市场单口径销量/GMV数据源，因此不生成“汇编估算榜”，"
        "避免把热度或单一信号伪装成销量榜。页面已预留四张榜单结构，接入可验证数据后自动显示。"
    )

    for board, board_cfg in boards_config.items():
        board_results = results_by_board.get(board, [])
        statuses = [status for status, _ in board_results]
        raw_items = [item for _, items in board_results for item in items]
        all_statuses.extend(statuses)
        deduped = dedupe_items(raw_items)
        deduped.sort(key=lambda item: -item["_published"].timestamp())
        deduped = deduped[: int(board_cfg.get("max_items", 80))]
        for item in deduped:
            item["id"] = hashlib.sha1(f"{board}|{item['sourceUrl']}".encode("utf-8")).hexdigest()[:16]

        if not args.skip_enrich and deduped:
            enrich_limit = min(len(deduped), 28 if board == "ai" else 24)
            with ThreadPoolExecutor(max_workers=6) as enrich_executor:
                enriched = list(
                    enrich_executor.map(
                        lambda item: enrich_item(item, make_session()),
                        deduped[:enrich_limit],
                    )
                )
            deduped[:enrich_limit] = enriched

        maybe_llm_enrich(board, deduped)
        translate_board_items(deduped)
        apply_watch_terms(deduped, watchlist.get(board, []))
        conclusions = make_conclusions(deduped, started_at)
        quality = make_quality(
            board,
            deduped,
            statuses,
            started_at,
            int(board_cfg.get("fresh_hours", 72)),
        )
        if int(quality.get("bilingualMissing", 0)) > 0 or not translator_available():
            quality["status"] = "degraded"
        print(
            f"[{board:9}] items={len(deduped):3} bilingual={quality.get('bilingualCoverage')} "
            f"missing={quality.get('bilingualMissing')} source={quality.get('sourcesFetched')}/"
            f"{quality.get('sourcesTotal')} status={quality.get('status')}"
        )

        fallback_board = None
        if previous_issue and isinstance(previous_issue.get("boards"), dict):
            fallback_board = previous_issue["boards"].get(board)
        if quality["status"] != "ok" and fallback_board and fallback_board.get("items"):
            current_quality = quality
            fallback_items = copy.deepcopy(fallback_board.get("items", []))
            translate_board_items(fallback_items)
            apply_watch_terms(fallback_items, watchlist.get(board, []))
            fallback_conclusions = make_conclusions(fallback_items, started_at)
            carried_quality = make_quality(
                board,
                fallback_items,
                statuses,
                started_at,
                int(board_cfg.get("fresh_hours", 72)),
            )
            carried_quality.update(
                {
                    "status": "degraded",
                    "carriedForward": True,
                    "lastGoodGeneratedAt": previous_issue.get("generatedAt"),
                }
            )
            quality = carried_quality
            failure_names = "、".join(
                item["name"] for item in current_quality.get("failedSources", [])
            ) or "未知"
            carry_reason = (
                f"本次抓取状态不达标（源成功 {current_quality.get('sourcesFetched', 0)}/"
                f"{current_quality.get('sourcesTotal', 0)}，失败源：{failure_names}），沿用上一期板块数据。"
            )
            boards_out[board] = {
                **copy.deepcopy(fallback_board),
                "items": fallback_items,
                "conclusions": fallback_conclusions,
                "quality": quality,
                "status": "degraded",
                "carriedForward": True,
                "carryReason": carry_reason,
            }
            if board in ("furniture", "boardgame"):
                ranking = build_rankings(board, session, started_at, translate_text, translate_many)
                fallback_ranking = previous_issue.get("rankings", {}).get(board)
                if not ranking.get("rows") and fallback_ranking:
                    ranking = copy.deepcopy(fallback_ranking)
                rankings[board] = ranking
                gtm[board] = build_gtm_analysis(board, fallback_items, ranking, started_at)
            continue

        public_items = []
        for item in deduped:
            public_item = {key: value for key, value in item.items() if not key.startswith("_")}
            public_items.append(public_item)

        boards_out[board] = {
            "label": BOARD_LABELS.get(board, board_cfg.get("label", board)),
            "items": public_items,
            "conclusions": conclusions,
            "quality": quality,
            "status": quality["status"],
        }
        if board in ("furniture", "boardgame"):
            ranking = build_rankings(board, session, started_at, translate_text, translate_many)
            previous_ranking = previous_issue.get("rankings", {}).get(board) if previous_issue else None
            if not ranking.get("rows") and previous_ranking:
                ranking = copy.deepcopy(previous_ranking)
            rankings[board] = ranking
            gtm[board] = build_gtm_analysis(board, public_items, ranking, started_at)

    issues_meta = {
        "schemaVersion": 1,
        "generatedAt": iso(started_at),
        "cutoffAt": iso(started_at),
        "publishAt": iso(publish_at),
        "timezone": "Asia/Shanghai",
        "schedule": {
            "display": "每周二、周五 06:00（北京时间）",
            "cronUtc": "0 21 * * 1,4",
            "note": "GitHub Actions 计划任务可能延迟数分钟；若延迟，发布会在任务完成后立即生效。",
        },
        "generator": {
            "name": "daily-info",
            "mode": (
                "llm_plus_argos_bilingual"
                if os.getenv("LLM_API_KEY") and os.getenv("LLM_MODEL")
                else "argos_offline_bilingual"
            ),
        },
        "sourceStatuses": sorted(all_statuses, key=lambda row: (row["board"], row["name"])),
        "marketStatuses": sorted(
            [
                {"board": board, **status}
                for board, ranking in rankings.items()
                for status in ranking.get("sources", [])
            ],
            key=lambda row: (row["board"], row.get("name", "")),
        ),
        "warnings": [],
    }

    for board, data in boards_out.items():
        quality = data["quality"]
        if data.get("carriedForward") and data.get("carryReason"):
            issues_meta["warnings"].append(f"{data['label']} 已降级保护：{data['carryReason']}")
        if quality["status"] != "ok":
            issues_meta["warnings"].append(
                f"{data['label']} 处于降级状态：源成功率 {quality['sourcesFetched']}/{quality['sourcesTotal']}，"
                f"最新条目年龄 {quality['newestItemAgeHours']} 小时。"
            )
        if len(data["items"]) < 3:
            issues_meta["warnings"].append(f"{data['label']} 本次仅收集到 {len(data['items'])} 条，可能影响结论完整性。")
    for board, ranking in rankings.items():
        if ranking.get("status") != "ok":
            issues_meta["warnings"].append(
                f"{BOARD_LABELS.get(board, board)} 公开榜单数据源部分失败，已保留可用榜单或上一期数据。"
            )

    issue = {
        "schemaVersion": 1,
        "issueId": publish_at.astimezone(SHANGHAI).strftime("%Y-%m-%d"),
        "generatedAt": iso(started_at),
        "publishAt": iso(publish_at),
        "cutoffAt": iso(started_at),
        "timezone": "Asia/Shanghai",
        "schedule": issues_meta["schedule"],
        "boards": boards_out,
        "gtm": gtm,
        "rankings": rankings,
        "watchlist": {board: list(watchlist.get(board, [])) for board in boards_config},
        "meta": issues_meta,
    }

    if all(not data.get("items") for data in boards_out.values()):
        print("No usable items were collected and no previous issue exists; aborting without overwriting data.", file=sys.stderr)
        return 1
    bundle = {
        "schemaVersion": 1,
        "preparedAt": iso(started_at),
        "publishAt": iso(publish_at),
        "issue": issue,
        "previous": previous_issue,
    }
    write_json(output_current, bundle)

    run_record = {
        "runAt": iso(started_at),
        "publishAt": iso(publish_at),
        "mode": "scheduled" if args.scheduled else "manual",
        "sourceFetched": sum(1 for s in all_statuses if s["ok"]),
        "sourceTotal": len(all_statuses),
        "boards": {
            board: {
                "items": data["quality"]["totalItems"],
                "sourcesFetched": data["quality"]["sourcesFetched"],
                "sourcesTotal": data["quality"]["sourcesTotal"],
                "newestItemAgeHours": data["quality"]["newestItemAgeHours"],
                "freshWithin24h": data["quality"]["freshWithin24h"],
                "status": data["quality"]["status"],
            }
            for board, data in boards_out.items()
        },
    }
    update_history(args.history, run_record)

    print(
        json.dumps(
            {
                "publishAt": iso(publish_at),
                "sourceSuccess": f"{run_record['sourceFetched']}/{run_record['sourceTotal']}",
                "boards": run_record["boards"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
