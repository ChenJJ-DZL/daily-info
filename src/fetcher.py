"""Concurrent RSS/Atom & HTML news fetcher with deduplication and circuit-breaker."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from urllib.request import Request, urlopen

try:
    import requests
except ImportError:  # pragma: no cover - stdlib fallback
    requests = None

try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover - optional anti-bot TLS impersonation
    cffi_requests = None

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - stdlib fallback
    BeautifulSoup = None

from .config import load_sources_registry, load_watchlist_keywords
from .store import load_source_health, save_source_health

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"}
COMMON_FEED_PATHS = ("/feed/", "/feed", "/rss.xml", "/rss", "/atom.xml", "/index.xml")
SKIP_STATUSES = {"banned", "paused", "quarantined_ref"}


class _SimpleHTMLParser(HTMLParser):
    """Stdlib fallback parser to discover alternate RSS links and article anchor links."""

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.feed_links: list[str] = []
        self.anchors: list[tuple[str, str]] = []
        self._current_href: str | None = None
        self._current_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "link":
            rel = attr_map.get("rel", "").lower()
            ftype = attr_map.get("type", "").lower()
            href = attr_map.get("href", "").strip()
            if "alternate" in rel and ("rss" in ftype or "atom" in ftype) and "oembed" not in href.lower() and href:
                self.feed_links.append(urljoin(self.base_url, href))
        elif tag.lower() == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self._current_href = urljoin(self.base_url, href)
                self._current_text = []

    def handle_data(self, data: str) -> None:
        if self._current_href is not None:
            self._current_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._current_href is not None:
            text = re.sub(r"\s+", " ", "".join(self._current_text)).strip()
            if len(text) >= 8:
                self.anchors.append((text, self._current_href))
            self._current_href = None
            self._current_text = []


def canonicalize_url(raw_url: str) -> str:
    """Normalize URL by dropping UTM tracking query parameters and trailing fragment."""
    parsed = urlparse(raw_url.strip())
    kept_qs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False) if k.lower() not in TRACKING_PARAMS]
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, parsed.params, urlencode(kept_qs), ""))


def make_item_id(url: str, title: str) -> str:
    """Compute stable deterministic ID from canonical URL and normalized title."""
    norm_title = re.sub(r"\W+", "", title.lower())
    digest = hashlib.sha1(f"{canonicalize_url(url)}|{norm_title}".encode("utf-8")).hexdigest()
    return digest[:16]


def clean_html_text(raw: str, max_len: int = 260) -> str:
    """Decode entities, strip HTML tags, collapse whitespace, and truncate cleanly."""
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def parse_datetime_utc(raw: str | None) -> datetime | None:
    """Parse RFC822 or ISO8601 timestamp into UTC-aware datetime."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    try:
        dt = parsedate_to_datetime(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _http_get_text(url: str, timeout: int = 20, retries: int = 2) -> tuple[int, str, str]:
    """Fetch URL text with transient-error retries and chrome UA, preferring UTF-8."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, text/html;q=0.9, */*;q=0.8"}
    last_exc: Exception | None = None

    for attempt in range(retries + 1):
        try:
            if cffi_requests is not None:
                resp = cffi_requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, impersonate="chrome")
                if resp.status_code in (403, 404, 410):
                    resp.raise_for_status()
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                raw_bytes = resp.content
                try:
                    text = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    text = raw_bytes.decode("utf-8", errors="replace")
                return resp.status_code, str(resp.url), text

            if requests is not None:
                resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
                if resp.status_code in (403, 404, 410):
                    resp.raise_for_status()
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                raw_bytes = resp.content
                enc = resp.encoding
                if not enc or enc.lower() in ("iso-8859-1", "latin-1", "latin1"):
                    try:
                        text = raw_bytes.decode("utf-8")
                    except UnicodeDecodeError:
                        text = raw_bytes.decode(resp.apparent_encoding or "utf-8", errors="replace")
                else:
                    text = raw_bytes.decode(enc, errors="replace")
                return resp.status_code, resp.url, text

            req = Request(url, headers=headers)
            with urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw_bytes = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.status, resp.geturl(), raw_bytes.decode(charset, errors="replace")
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            if any(code in msg for code in ("403", "404", "410")) or attempt >= retries:
                raise
            time.sleep(0.6 * (attempt + 1))

    assert last_exc is not None
    raise last_exc


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _child_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    for child in elem:
        if _local_name(child.tag) in names:
            if child.text and child.text.strip():
                return child.text.strip()
            # Atom <link href="..."/>
            href = child.attrib.get("href", "").strip()
            if href:
                return href
    return ""


def _parse_feed_soup_fallback(xml_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Tolerant BeautifulSoup fallback for feeds with unescaped XML entities or quirks."""
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(xml_text, "html.parser")
    nodes = soup.find_all("item") or soup.find_all("entry")
    parsed_items: list[dict[str, Any]] = []
    base_url = source.get("url", "")
    for node in nodes:
        t_el = node.find("title")
        title = clean_html_text(t_el.get_text(" ", strip=True) if t_el else "", max_len=200)
        link = ""
        l_el = node.find("link")
        if l_el:
            link = (l_el.get("href") or l_el.get_text(strip=True) or "").strip()
            if not link and l_el.next_sibling and isinstance(l_el.next_sibling, str):
                link = l_el.next_sibling.strip()
        if not link:
            g_el = node.find("guid")
            if g_el and str(g_el.get_text(strip=True)).startswith("http"):
                link = g_el.get_text(strip=True)
        if not title or not link:
            continue
        full_url = canonicalize_url(urljoin(base_url, link))
        if not full_url.startswith(("http://", "https://")):
            continue
        pub_el = node.find("pubdate") or node.find("published") or node.find("updated") or node.find("date")
        pub_dt = parse_datetime_utc(pub_el.get_text(strip=True) if pub_el else "")
        sum_el = node.find("description") or node.find("summary") or node.find("content")
        summary = clean_html_text(sum_el.get_text(" ", strip=True) if sum_el else "", max_len=240)
        parsed_items.append(
            {
                "id": make_item_id(full_url, title),
                "title": title,
                "url": full_url,
                "source": source["name"],
                "source_id": source["id"],
                "category": source["category"],
                "tier": source.get("tier", "T2"),
                "priority": source.get("priority", "P1"),
                "published_at": pub_dt.isoformat() if pub_dt else "",
                "summary": summary,
            }
        )
    return parsed_items


def parse_feed_xml(xml_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse RSS 2.0, Atom, or RDF XML into normalized item dicts with tolerant XML sanitization."""
    stripped = xml_text.lstrip("\ufeff \t\r\n")
    if not stripped.startswith("<"):
        return []
    try:
        root = ET.fromstring(stripped)
    except ET.ParseError:
        sanitized = re.sub(r"&(?!#?\w+;)", "&amp;", stripped)
        sanitized = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", sanitized)
        try:
            root = ET.fromstring(sanitized)
        except ET.ParseError:
            return _parse_feed_soup_fallback(stripped, source)

    root_name = _local_name(root.tag)

    entries: list[ET.Element] = []
    if root_name == "feed":
        entries = [c for c in root if _local_name(c.tag) == "entry"]
    elif root_name in ("rss", "rdf"):
        for child in root:
            if _local_name(child.tag) == "channel":
                entries.extend(c for c in child if _local_name(c.tag) == "item")
            elif _local_name(child.tag) == "item":
                entries.append(child)
    else:
        return []

    parsed_items: list[dict[str, Any]] = []
    base_url = source.get("url", "")
    for entry in entries:
        title = clean_html_text(_child_text(entry, ("title",)), max_len=200)
        link = _child_text(entry, ("link",))
        if not link:
            for child in entry:
                if _local_name(child.tag) == "link" and child.attrib.get("href"):
                    rel = child.attrib.get("rel", "alternate")
                    if rel in ("alternate", ""):
                        link = child.attrib["href"].strip()
                        break
        if not title or not link:
            continue
        full_url = canonicalize_url(urljoin(base_url, link))
        if not full_url.startswith(("http://", "https://")):
            continue
        pub_raw = _child_text(entry, ("pubdate", "published", "updated", "date"))
        pub_dt = parse_datetime_utc(pub_raw)
        summary = clean_html_text(
            _child_text(entry, ("description", "summary", "content", "encoded")),
            max_len=240,
        )
        parsed_items.append(
            {
                "id": make_item_id(full_url, title),
                "title": title,
                "url": full_url,
                "source": source["name"],
                "source_id": source["id"],
                "category": source["category"],
                "tier": source.get("tier", "T2"),
                "priority": source.get("priority", "P1"),
                "published_at": pub_dt.isoformat() if pub_dt else "",
                "summary": summary,
            }
        )
    return parsed_items


def _safe_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def parse_json_feed(json_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse public JSON API feeds (Hacker News Algolia API & BoardGameGeek Blog API)."""
    try:
        data = json.loads(json_text)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []

    base_url = source.get("url", "")
    out: list[dict[str, Any]] = []

    # 1) Hacker News Algolia `hits`
    if isinstance(data.get("hits"), list):
        for hit in data["hits"]:
            if not isinstance(hit, dict):
                continue
            title = clean_html_text(str(hit.get("title") or ""), max_len=200)
            obj_id = str(hit.get("objectID") or "").strip()
            raw_url = str(hit.get("url") or "").strip() or (f"https://news.ycombinator.com/item?id={obj_id}" if obj_id else "")
            full_url = canonicalize_url(raw_url)
            if not title or not full_url.startswith(("http://", "https://")):
                continue
            pub_dt = parse_datetime_utc(str(hit.get("created_at") or ""))
            pts = _safe_int(hit.get("points"))
            cmts = _safe_int(hit.get("num_comments"))
            out.append(
                {
                    "id": make_item_id(full_url, title),
                    "title": title,
                    "url": full_url,
                    "source": source["name"],
                    "source_id": source["id"],
                    "category": source["category"],
                    "tier": source.get("tier", "T3"),
                    "priority": source.get("priority", "P1"),
                    "published_at": pub_dt.isoformat() if pub_dt else "",
                    "summary": f"Hacker News discussion ({pts} points, {cmts} comments).",
                }
            )
        return out

    # 2) BoardGameGeek `api.geekdo.com/api/blogs/posts`
    if isinstance(data.get("posts"), list):
        for post in data["posts"]:
            if not isinstance(post, dict):
                continue
            title = clean_html_text(str(post.get("title") or ""), max_len=200)
            href = str(post.get("href") or "").strip()
            full_url = canonicalize_url(urljoin("https://boardgamegeek.com", href)) if href else canonicalize_url(base_url)
            if not title or not full_url.startswith(("http://", "https://")):
                continue
            pub_dt = parse_datetime_utc(str(post.get("publishdate") or ""))
            raw_blogger = post.get("blogger")
            raw_user = post.get("user")
            if isinstance(raw_blogger, dict):
                blogger = str(raw_blogger.get("name") or "").strip()
            elif isinstance(raw_blogger, str):
                blogger = clean_html_text(raw_blogger, max_len=80)
            else:
                blogger = ""
            if not blogger and isinstance(raw_user, dict):
                blogger = str(raw_user.get("username") or raw_user.get("name") or "").strip()
            cmts = _safe_int(post.get("numcomments"))
            summary = f"BGG News blog post{f' by {blogger}' if blogger else ''} ({cmts} comments)."
            out.append(
                {
                    "id": make_item_id(full_url, title),
                    "title": title,
                    "url": full_url,
                    "source": source["name"],
                    "source_id": source["id"],
                    "category": source["category"],
                    "tier": source.get("tier", "T2"),
                    "priority": source.get("priority", "P0"),
                    "published_at": pub_dt.isoformat() if pub_dt else "",
                    "summary": summary,
                }
            )
        return out

    return out


def _looks_like_article(text: str, path: str) -> bool:
    """Filter out generic navigation links when extracting headlines from raw HTML."""
    lower_path = path.lower().rstrip("/")
    if not lower_path or lower_path.endswith(("/index.html", "/register", "/subscribe", "/about", "/contact", "/login", "/privacy", "/terms", "/resources", "/profiles", "/interviews", "/products", "/magazine", "/youtube.html", "/blogroll.html")):
        return False
    skip_segments = ("/tag/", "/tagged", "/category/", "/author/", "/about", "/contact", "/login", "/privacy", "/catalog", "/experts/")
    if any(seg in lower_path for seg in skip_segments):
        return False
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", text))
    min_len = 8 if has_cjk else 22
    if len(text) < min_len:
        return False
    has_article_signal = bool(re.search(r"\d{3,}", lower_path)) or any(
        k in lower_path for k in ("/article", "/news/", "/blog/", "/post/", "/story/", "/review", "/exhibition/")
    ) or len([p for p in lower_path.split("/") if p]) >= 2 and len(lower_path.split("/")[-1]) >= 16
    return has_article_signal


def _extract_html_links(html_text: str, source: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """Discover alternate feed URLs and headline links from an HTML page."""
    base_url = source["url"]
    feed_candidates: list[str] = []
    raw_anchors: list[tuple[str, str]] = []

    if BeautifulSoup is not None:
        soup = BeautifulSoup(html_text, "html.parser")
        for link_tag in soup.find_all("link", rel=lambda v: v and "alternate" in v):
            ftype = (link_tag.get("type") or "").lower()
            href = (link_tag.get("href") or "").strip()
            if href and any(x in ftype for x in ("rss", "atom")) and "oembed" not in href.lower() and "comments" not in href.lower():
                feed_candidates.append(urljoin(base_url, href))
        for noise in soup.find_all(["nav", "header", "footer", "aside"]):
            noise.decompose()
        for a in soup.find_all("a", href=True):
            text = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
            if len(text) >= 8:
                raw_anchors.append((text, urljoin(base_url, a["href"])))
    else:
        parser = _SimpleHTMLParser(base_url)
        parser.feed(html_text)
        feed_candidates = parser.feed_links
        raw_anchors = parser.anchors

    base_host = urlparse(base_url).netloc.lower().lstrip("www.")
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for text, href in raw_anchors:
        canon = canonicalize_url(href)
        parsed = urlparse(canon)
        if not canon.startswith(("http://", "https://")):
            continue
        if parsed.netloc.lower().lstrip("www.") != base_host:
            continue
        if not _looks_like_article(text, parsed.path):
            continue
        if canon in seen_urls:
            continue
        seen_urls.add(canon)
        items.append(
            {
                "id": make_item_id(canon, text),
                "title": text[:200],
                "url": canon,
                "source": source["name"],
                "source_id": source["id"],
                "category": source["category"],
                "tier": source.get("tier", "T2"),
                "priority": source.get("priority", "P1"),
                "published_at": "",
                "summary": "",
            }
        )
        if len(items) >= 12:
            break
    return feed_candidates, items


NON_RULE_NEWS_RE = re.compile(
    r"(?:盲盒|谷子|吧唧|亚克力立牌|球星卡|奥特曼卡|小马宝莉卡|sports\s+cards?|trading\s+card\s+grading|"
    r"psa\s+10|funko\s+pop|plushie|enamel\s+pin|variant\s+covers?|comics?|comic\s+books?|graphic\s+novels?|"
    r"trade\s+paperbacks?|action\s+figures?|collectible\s+statues?|marvel\s+comics|dc\s+comics)",
    re.I,
)

FURNITURE_JOB_RE = re.compile(
    r"(?:\bjob\s+title\s*:|\b(?:sales\s+consultant|retail\s+sales\s+specialist|territory\s+manager|"
    r"account\s+executive|branch\s+manager|store\s+manager|warehouse\s+associate|now\s+hiring|career\s+opportunity)\b|"
    r"招聘(?:销售|导购|顾问|经理|店长))",
    re.I,
)


def _should_probe_paused(rt: dict[str, Any], cooldown_hours: int, now: datetime) -> bool:
    """Return True if an auto-paused source has passed its cooldown window for a half-open probe."""
    if not rt.get("auto_paused"):
        return False
    if cooldown_hours <= 0:
        return False
    paused_at = parse_datetime_utc(rt.get("paused_at"))
    if paused_at is None:
        return True
    return (now - paused_at) >= timedelta(hours=cooldown_hours)


def _fetch_single_source(source: dict[str, Any], timeout: int = 20) -> dict[str, Any]:
    """Fetch a single source via JSON API, RSS/Atom feed, fallback_feed_url, or HTML fallback."""
    t0 = time.perf_counter()
    feed_url = source.get("feed_url")
    fallback_feed_url = source.get("fallback_feed_url")
    src_type = str(source.get("type") or "").strip().lower()
    discovered_feed: str | None = None
    feed_error: str | None = None

    if feed_url:
        try:
            _, _, body = _http_get_text(feed_url, timeout=timeout)
            items = parse_json_feed(body, source) if src_type == "json_api" else parse_feed_xml(body, source)
            if items:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                return {
                    "source_id": source["id"],
                    "ok": True,
                    "items": items,
                    "discovered_feed": None,
                    "mode": "json_api" if src_type == "json_api" else "feed",
                    "error": None,
                    "latency_ms": latency_ms,
                }
        except Exception as exc:
            feed_error = str(exc)[:180]

    if fallback_feed_url:
        try:
            _, _, fb_body = _http_get_text(fallback_feed_url, timeout=timeout)
            fb_items = parse_feed_xml(fb_body, source)
            if fb_items:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                return {
                    "source_id": source["id"],
                    "ok": True,
                    "items": fb_items,
                    "discovered_feed": None,
                    "mode": "fallback_feed",
                    "error": None,
                    "latency_ms": latency_ms,
                }
        except Exception as exc:
            feed_error = feed_error or str(exc)[:180]

    try:
        _, final_url, home_html = _http_get_text(source["url"], timeout=timeout)
        feed_candidates, html_items = _extract_html_links(home_html, source)
        for candidate in feed_candidates + [urljoin(final_url, p) for p in COMMON_FEED_PATHS]:
            if candidate in (feed_url, fallback_feed_url):
                continue
            try:
                _, _, fbody = _http_get_text(candidate, timeout=min(timeout, 10), retries=1)
                ritems = parse_feed_xml(fbody, source)
                if ritems:
                    discovered_feed = candidate
                    latency_ms = int((time.perf_counter() - t0) * 1000)
                    return {
                        "source_id": source["id"],
                        "ok": True,
                        "items": ritems,
                        "discovered_feed": discovered_feed,
                        "mode": "discovered_feed",
                        "error": None,
                        "latency_ms": latency_ms,
                    }
            except Exception:
                continue

        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "source_id": source["id"],
            "ok": bool(html_items),
            "items": html_items,
            "discovered_feed": None,
            "mode": "html",
            "error": None if html_items else (feed_error or "No RSS or extractable links"),
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "source_id": source["id"],
            "ok": False,
            "items": [],
            "discovered_feed": None,
            "mode": "error",
            "error": feed_error or str(exc),
            "latency_ms": latency_ms,
        }


def fetch_all_sources(
    category_filter: str | None = None,
    window_hours: int = 48,
    timeout: int = 20,
    update_registry: bool = True,
    max_workers: int = 10,
) -> dict[str, Any]:
    """Fetch all enabled sources concurrently, apply watchlist boost, half-open cooldown probes, and report source health."""
    registry = load_sources_registry()
    governance = registry.get("governance", {})
    max_failures = int(governance.get("max_consecutive_failures", 3))
    cooldown_hours = int(governance.get("pause_cooldown_hours", 24))
    auto_disable = bool(governance.get("auto_disable_on_failure", True))
    watchlist = [kw.lower() for kw in load_watchlist_keywords()]

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    health_state = load_source_health()
    sources = registry.get("sources", [])
    active_sources = []
    probed_ids: set[str] = set()
    for s in sources:
        sid = s["id"]
        rt = health_state.get(sid, {})
        base_status = s.get("status", "active")
        if base_status in SKIP_STATUSES:
            continue
        if category_filter not in (None, "all") and s.get("category") != category_filter:
            continue
        sig = f"{s.get('type', '')}|{s.get('feed_url', '')}|{s.get('fallback_feed_url', '')}|{s.get('url', '')}"
        if rt.get("feed_signature") and rt["feed_signature"] != sig and rt.get("auto_paused"):
            rt["auto_paused"] = False
            rt["consecutive_failures"] = 0
            rt.pop("paused_at", None)
            rt.pop("last_error", None)
        if rt.get("auto_paused"):
            if _should_probe_paused(rt, cooldown_hours, now):
                probed_ids.add(sid)
            else:
                continue
        merged = dict(s)
        if not merged.get("feed_url") and rt.get("discovered_feed"):
            merged["feed_url"] = rt["discovered_feed"]
        active_sources.append(merged)

    results_by_id: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(_fetch_single_source, s, timeout): s for s in active_sources}
        for future in as_completed(future_map):
            res = future.result()
            results_by_id[res["source_id"]] = res

    cutoff = now - timedelta(hours=window_hours)
    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    health_report: list[dict[str, Any]] = []
    state_dirty = False

    active_ids = {s["id"] for s in sources}
    for stale_id in [k for k in list(health_state.keys()) if k not in active_ids]:
        health_state.pop(stale_id, None)
        state_dirty = True

    for s in sources:
        sid = s["id"]
        rt = health_state.setdefault(sid, {})
        if s.get("status", "active") in SKIP_STATUSES:
            if rt.get("auto_paused") or rt.get("consecutive_failures"):
                rt.pop("auto_paused", None)
                rt.pop("paused_at", None)
                rt["consecutive_failures"] = 0
                state_dirty = True
            if category_filter in (None, "all") or s.get("category") == category_filter:
                health_report.append(
                    {
                        "id": sid,
                        "name": s["name"],
                        "category": s.get("category", ""),
                        "tier": s.get("tier", "T2"),
                        "priority": s.get("priority", "P1"),
                        "status": s.get("status"),
                        "count": 0,
                        "skipped": True,
                        "auto_paused": False,
                        "error": "",
                        "latency_ms": 0,
                    }
                )
            continue
        if sid not in results_by_id:
            if category_filter in (None, "all") or s.get("category") == category_filter:
                eff = "paused" if rt.get("auto_paused") else s.get("status")
                health_report.append(
                    {
                        "id": sid,
                        "name": s["name"],
                        "category": s.get("category", ""),
                        "tier": s.get("tier", "T2"),
                        "priority": s.get("priority", "P1"),
                        "status": eff,
                        "count": 0,
                        "skipped": True,
                        "auto_paused": bool(rt.get("auto_paused")),
                        "error": rt.get("last_error") or "",
                        "latency_ms": 0,
                    }
                )
            continue

        res = results_by_id[sid]
        rt["feed_signature"] = f"{s.get('type', '')}|{s.get('feed_url', '')}|{s.get('fallback_feed_url', '')}|{s.get('url', '')}"
        latency_ms = int(res.get("latency_ms", 0))
        eff_window = max(window_hours, int(s.get("window_hours") or 0))
        src_cutoff = now - timedelta(hours=eff_window)
        if res["ok"]:
            if rt.get("consecutive_failures") or rt.get("auto_paused") or rt.get("last_error"):
                rt["consecutive_failures"] = 0
                rt.pop("auto_paused", None)
                rt.pop("paused_at", None)
                rt.pop("last_error", None)
                state_dirty = True
            rt["last_ok_at"] = now_iso
            rt["last_latency_ms"] = latency_ms
            if res["discovered_feed"] and not s.get("feed_url") and rt.get("discovered_feed") != res["discovered_feed"]:
                rt["discovered_feed"] = res["discovered_feed"]
                state_dirty = True

            include_kws = [k.lower() for k in (s.get("include_keywords") or [])]
            exclude_kws = [k.lower() for k in (s.get("exclude_keywords") or [])]
            kept_count = 0
            for item in res["items"]:
                pub_dt = parse_datetime_utc(item.get("published_at"))
                if pub_dt is not None and pub_dt < src_cutoff:
                    continue
                if item["id"] in seen_ids:
                    continue
                blob = f"{item['title']} {item.get('summary', '')}".lower()
                if include_kws and not any(kw in blob for kw in include_kws):
                    continue
                if exclude_kws and any(kw in blob for kw in exclude_kws):
                    continue
                if s.get("category") == "boardgame" and NON_RULE_NEWS_RE.search(blob):
                    continue
                if s.get("category") == "furniture" and FURNITURE_JOB_RE.search(blob):
                    continue
                seen_ids.add(item["id"])
                tags: list[str] = []
                if any(kw in blob for kw in watchlist):
                    item["priority"] = "P0"
                    tags.append("Watchlist")
                item["tags"] = tags
                collected.append(item)
                kept_count += 1
            rt["last_count"] = kept_count
            state_dirty = True
            health_report.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "category": s.get("category", ""),
                    "tier": s.get("tier", "T2"),
                    "priority": s.get("priority", "P1"),
                    "status": s.get("status"),
                    "mode": res.get("mode", "feed"),
                    "count": kept_count,
                    "ok": True,
                    "recovered": sid in probed_ids,
                    "latency_ms": latency_ms,
                }
            )
        else:
            fails = int(rt.get("consecutive_failures", 0)) + 1
            rt["consecutive_failures"] = fails
            rt["last_error"] = str(res.get("error") or "")[:200]
            rt["last_latency_ms"] = latency_ms
            if auto_disable and fails >= max_failures:
                rt["auto_paused"] = True
                rt["paused_at"] = now_iso
            state_dirty = True
            eff = "paused" if rt.get("auto_paused") else s.get("status")
            health_report.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "category": s.get("category", ""),
                    "tier": s.get("tier", "T2"),
                    "priority": s.get("priority", "P1"),
                    "status": eff,
                    "count": 0,
                    "ok": False,
                    "auto_paused": bool(rt.get("auto_paused")),
                    "error": res["error"],
                    "latency_ms": latency_ms,
                }
            )

    if update_registry and state_dirty:
        save_source_health(health_state)

    # Sort newest-first, with P0 items prioritized inside the same day
    collected.sort(key=lambda x: (x.get("published_at") or "", 1 if x.get("priority") == "P0" else 0), reverse=True)

    return {
        "fetched_at": now_iso,
        "window_hours": window_hours,
        "items": collected,
        "health": health_report,
    }
