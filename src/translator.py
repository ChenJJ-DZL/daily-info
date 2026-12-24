"""Model-agnostic & zero-key batch bilingual translator with glossary post-processing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from functools import lru_cache
from typing import Any, Callable

import requests

from .config import PROMPTS_DIR
from .store import load_translation_cache, save_translation_cache
from .summarizer import PROVIDER_DISPATCH

try:
    from deep_translator import GoogleTranslator, MyMemoryTranslator
except ImportError:  # pragma: no cover - optional dependency
    GoogleTranslator = None
    MyMemoryTranslator = None

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
GOOGLE_BATCH_ENDPOINT = "https://clients5.google.com/translate_a/t"
GOOGLE_SINGLE_ENDPOINT = "https://translate.googleapis.com/translate_a/single"
_BATCH_MEMORY_CACHE: dict[str, str] = {}
_GOOGLE_BATCH_BLOCKED = False

TERMINOLOGY_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("人工智能特工", "AI 智能体"),
    ("人工智能代理", "AI 智能体"),
    ("人工智能代理人", "AI 智能体"),
    ("大赦国际代理机构", "AI 智能体"),
    ("大赦国际代理人", "AI 智能体"),
    ("大赦国际的代理", "AI 智能体"),
    ("大赦国际的代理人", "AI 智能体"),
    ("大赦国际", "AI"),
    ("AI特工", "AI 智能体"),
    ("AI代理", "AI 智能体"),
    ("AI代理机构", "AI 智能体"),
    ("板牌游戏", "桌游"),
    ("董事会巨头", "桌游巨头"),
    ("棋盘游戏巨头", "桌游巨头"),
    ("棋盘游戏", "桌游"),
    ("桌面游戏", "桌游"),
    ("可收集卡牌游戏", "集换式卡牌游戏"),
    ("交易卡牌游戏", "集换式卡牌游戏"),
    ("代理监督", "智能体监督"),
    ("监督代理", "监督智能体"),
    ("发布了一个播客", "推出一档播客"),
    ("发射播客", "推出播客"),
    ("恢复式发射播客", "推出播客"),
    ("重新激活的收购", "重启收购"),
    ("重新激活收购", "重启收购"),
    ("振动编码", "氛围编程"),
)

VERSION_RELEASE_RE = re.compile(
    r"^(?:[a-z0-9][a-z0-9._-]{1,32}\s+)?[vV]?\d+(?:\.\d+)+(?:[-+._a-zA-Z0-9]*)$"
)


def _format_version_release_zh(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if cleaned and VERSION_RELEASE_RE.fullmatch(cleaned):
        return f"版本发布 {cleaned}"
    return ""


def is_mostly_chinese(text: str | None) -> bool:
    """Return True if text is empty or predominantly Chinese (CJK)."""
    if not text or not text.strip():
        return True
    non_ws = re.sub(r"\s+", "", text)
    if not non_ws:
        return True
    cjk_count = len(CJK_RE.findall(non_ws))
    return cjk_count >= 4 and (cjk_count / len(non_ws)) >= 0.18


def _has_chinese_fragment(text: str) -> bool:
    if not text:
        return False
    count = len(CJK_RE.findall(text))
    return count >= 2 or (count >= 1 and count / max(1, len(text)) >= 0.08)


def make_translation_key(title: str, summary: str = "") -> str:
    """Compute deterministic cache key for a `(title, summary)` pair."""
    return hashlib.sha1(f"{title.strip()}|{summary.strip()}".encode("utf-8")).hexdigest()[:16]


def polish_translation(text: str, source_text: str = "") -> str:
    """Apply domain terminology fixes (AI/furniture/boardgame) and tidy Chinese punctuation."""
    result = (text or "").strip()
    if not result:
        return ""
    for src, dst in TERMINOLOGY_REPLACEMENTS:
        result = result.replace(src, dst)
    if "Restonic" in source_text and "恢复式" in result:
        result = result.replace("恢复式", "Restonic")
    result = re.sub(r"\s+([，。；：！？])", r"\1", result)
    return re.sub(r"\s{2,}", " ", result).strip()


@lru_cache(maxsize=1)
def _offline_argos_fn() -> Callable[[str], str] | None:
    """Optional deterministic Argos Translate EN->ZH fallback when installed locally."""
    try:
        import argostranslate.translate as argos_translate  # type: ignore

        langs = argos_translate.get_installed_languages()
        en = next((l for l in langs if l.code == "en"), None)
        zh = next((l for l in langs if l.code == "zh"), None)
        if not en or not zh:
            return None
        return en.get_translation(zh).translate
    except Exception:
        return None


def _extract_clients5_text(payload: Any) -> str:
    """Handle both `['text']` (`sl=en`) and `[['text', 'en']]` (`sl=auto`) responses from clients5."""
    if not isinstance(payload, list) or not payload:
        return ""
    first = payload[0]
    if isinstance(first, str):
        return first
    if isinstance(first, list) and first and isinstance(first[0], str):
        return first[0]
    return ""


def _google_single_endpoint_translate(texts: list[str]) -> list[str] | None:
    """Fallback to translate.googleapis.com/translate_a/single (`dt=t`) supporting auto-detected EN/JA/FR."""
    if not texts:
        return None
    try:
        resp = requests.get(
            GOOGLE_SINGLE_ENDPOINT,
            params={"client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t", "q": "\n".join(texts)},
            timeout=(5, 20),
            headers={"User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
        payload = resp.json()
        segs = payload[0] if isinstance(payload, list) and payload and isinstance(payload[0], list) else []
        joined = "".join(str(seg[0]) for seg in segs if isinstance(seg, list) and seg and seg[0])
        if not joined:
            return None
        lines = [line.strip() for line in joined.split("\n")]
        if len(lines) == len(texts):
            return lines
        if len(texts) == 1:
            return [joined.strip()]
        return None
    except Exception:
        return None


def _google_batch_translate(texts: list[str]) -> list[str] | None:
    """Call Google batch translate endpoints (~20 strings per request, supports EN/JA/FR auto-detect)."""
    global _GOOGLE_BATCH_BLOCKED
    if not texts:
        return None
    if not _GOOGLE_BATCH_BLOCKED:
        try:
            resp = requests.get(
                GOOGLE_BATCH_ENDPOINT,
                params={"client": "dict-chrome-ex", "sl": "auto", "tl": "zh-CN", "q": "\n".join(texts)},
                timeout=(5, 20),
                headers={"User-Agent": "Mozilla/5.0"},
            )
            if resp.status_code in (403, 429):
                _GOOGLE_BATCH_BLOCKED = True
            else:
                resp.raise_for_status()
                raw_out = _extract_clients5_text(resp.json())
                if raw_out:
                    lines = [line.strip() for line in raw_out.split("\n")]
                    if len(lines) == len(texts):
                        return lines
                    if len(texts) == 1:
                        return [raw_out.strip()]
        except Exception:
            pass
    return _google_single_endpoint_translate(texts)


def _translate_free_text(text: str) -> str:
    """Best-effort single-text zero-key fallback (`clients5` -> optional Argos -> `deep_translator`)."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned or is_mostly_chinese(cleaned):
        return ""
    ver_zh = _format_version_release_zh(cleaned)
    if ver_zh:
        return ver_zh
    batch = _google_batch_translate([cleaned[:800]])
    if batch and batch[0] and _has_chinese_fragment(batch[0]):
        return polish_translation(batch[0], cleaned)
    argos_fn = _offline_argos_fn()
    if argos_fn is not None:
        try:
            res = argos_fn(cleaned[:480])
            if res and _has_chinese_fragment(res):
                return polish_translation(res, cleaned)
        except Exception:
            pass
    if MyMemoryTranslator is not None:
        try:
            res = MyMemoryTranslator(source="en-GB", target="zh-CN").translate(cleaned[:480])
            if res and not res.strip().upper().startswith("MYMEMORY WARNING"):
                return polish_translation(res, cleaned)
        except Exception:
            pass
    if GoogleTranslator is not None:
        try:
            res = GoogleTranslator(source="auto", target="zh-CN").translate(cleaned[:480])
            if res:
                return polish_translation(res, cleaned)
        except Exception:
            pass
    return ""


_DEFAULT_FREE_TEXT_FN = _translate_free_text


def translate_texts_zero_key(texts: list[str]) -> list[str]:
    """Batch-translate a list of non-Chinese strings into polished Simplified Chinese."""
    normalized = [re.sub(r"\s+", " ", t or "").strip() for t in texts]
    results: dict[str, str] = {}
    pending: list[str] = []
    use_mocked_free = _translate_free_text is not _DEFAULT_FREE_TEXT_FN

    for raw in normalized:
        ver_zh = _format_version_release_zh(raw)
        if not raw or is_mostly_chinese(raw):
            results[raw] = ""
        elif ver_zh:
            results[raw] = ver_zh
        elif raw in _BATCH_MEMORY_CACHE:
            results[raw] = _BATCH_MEMORY_CACHE[raw]
        elif raw not in pending:
            pending.append(raw)

    if use_mocked_free:
        for raw in pending:
            val = _translate_free_text(raw)
            results[raw] = val
            if val:
                _BATCH_MEMORY_CACHE[raw] = val
        return [results.get(raw, "") for raw in normalized]

    idx = 0
    consecutive_misses = 0
    while idx < len(pending):
        chunk: list[str] = []
        char_len = 0
        while idx < len(pending):
            cand = pending[idx][:500]
            if chunk and (len(chunk) >= 20 or char_len + len(cand) > 3500):
                break
            chunk.append(cand)
            char_len += len(cand) + 1
            idx += 1

        batch_out = _google_batch_translate(chunk)
        if batch_out is None and len(chunk) > 1:
            time.sleep(0.25)
            single_out: list[str] = []
            for item_txt in chunk:
                res = _google_batch_translate([item_txt])
                if not res:
                    single_out = []
                    break
                single_out.append(res[0])
            batch_out = single_out or None

        for pos, src_txt in enumerate(chunk):
            zh = ""
            if batch_out and pos < len(batch_out) and _has_chinese_fragment(batch_out[pos]):
                zh = polish_translation(batch_out[pos], src_txt)
                consecutive_misses = 0
            elif consecutive_misses < 3:
                zh = _translate_free_text(src_txt)
                consecutive_misses = 0 if zh else consecutive_misses + 1
            results[src_txt] = zh
            if zh:
                _BATCH_MEMORY_CACHE[src_txt] = zh
        time.sleep(0.15)

    return [results.get(raw[:500] if len(raw) > 500 else raw, results.get(raw, "")) for raw in normalized]


def _translate_batch_llm(
    records: list[dict[str, str]],
    provider: str,
    model: str | None = None,
) -> dict[str, dict[str, str]]:
    """Translate a batch of `{key, title, summary}` objects using the configured LLM provider."""
    caller = PROVIDER_DISPATCH.get(provider)
    if caller is None:
        return {}
    prompt_path = PROMPTS_DIR / "translate.md"
    system_prompt = (
        prompt_path.read_text(encoding="utf-8")
        if prompt_path.exists()
        else "Translate each news title and summary into concise, accurate Simplified Chinese JSON."
    )
    bundle = {
        "system": system_prompt,
        "user": json.dumps({"items": records}, ensure_ascii=False, indent=2),
    }
    parsed, _ = caller(bundle, model)
    result: dict[str, dict[str, str]] = {}
    for entry in parsed.get("translations", []):
        k = str(entry.get("key", ""))
        if k:
            result[k] = {
                "title_zh": polish_translation(str(entry.get("title_zh", "")).strip()),
                "summary_zh": polish_translation(str(entry.get("summary_zh", "")).strip()),
            }
    return result


def _localize_extractive_conclusions(cat: dict[str, Any]) -> None:
    """Replace raw English extractive conclusion bullets with bilingual Chinese conclusions while preserving `[n]`."""
    cites_by_id = {int(c.get("id")): c for c in cat.get("citations") or [] if isinstance(c.get("id"), int)}
    items_by_id = {str(i.get("id") or ""): i for i in cat.get("items") or []}
    for bullet in cat.get("conclusions") or []:
        text = str(bullet.get("text") or "").strip()
        if not text or is_mostly_chinese(text):
            continue
        m_ref = re.search(r"\[(\d+)\]\s*$", text)
        if not m_ref:
            continue
        cid = int(m_ref.group(1))
        cite = cites_by_id.get(cid)
        if not cite:
            continue
        item = items_by_id.get(str(cite.get("item_id") or ""))
        title_zh = str(cite.get("title_zh") or (item or {}).get("title_zh") or "").strip()
        effective_title = title_zh or str(cite.get("title") or (item or {}).get("title") or "").strip()
        summary_zh = str((item or {}).get("summary_zh") or "").strip()
        if title_zh or summary_zh:
            src = str(cite.get("source") or (item or {}).get("source") or "").strip()
            detail = f" — {summary_zh}" if summary_zh else ""
            prefix = f"{src}：" if src else ""
            bullet["text"] = f"{prefix}{effective_title}{detail} [{cid}]"


def enrich_digest_translations(
    digest: dict[str, Any],
    provider: str | None = None,
    model: str | None = None,
    translator_mode: str | None = None,
) -> dict[str, Any]:
    """Ensure every non-Chinese citation and feed item carries `title_zh` and `summary_zh`."""
    mode = (translator_mode or os.environ.get("DAILY_NEWS_TRANSLATOR") or "auto").strip().lower()
    if mode == "none":
        return digest

    active_provider = (provider or os.environ.get("DAILY_NEWS_PROVIDER") or "extractive").strip().lower()
    cache = load_translation_cache()
    cache_dirty = False
    pending: dict[str, dict[str, str]] = {}

    def _collect_entry(entry: dict[str, Any]) -> None:
        nonlocal cache_dirty
        title = str(entry.get("title", "")).strip()
        summary = str(entry.get("summary", "")).strip()
        need_title = not is_mostly_chinese(title)
        need_summary = bool(summary) and not is_mostly_chinese(summary)
        if not need_title and not need_summary:
            return

        key = make_translation_key(title, summary)
        cached = cache.get(key, {})
        if entry.get("title_zh") and (not need_summary or entry.get("summary_zh")):
            if not cached.get("title_zh"):
                cache[key] = {
                    "title_zh": entry["title_zh"],
                    "summary_zh": entry.get("summary_zh", ""),
                }
                cache_dirty = True
            return

        if cached.get("title_zh") and (not need_summary or cached.get("summary_zh")):
            entry["title_zh"] = cached["title_zh"]
            if need_summary and cached.get("summary_zh"):
                entry["summary_zh"] = cached["summary_zh"]
            return

        pending[key] = {
            "key": key,
            "title": title if need_title else "",
            "summary": summary if need_summary else "",
        }

    for cat in digest.get("categories", {}).values():
        for item in cat.get("items", []):
            _collect_entry(item)
        for cite in cat.get("citations", []):
            _collect_entry(cite)

    if pending:
        pending_list = list(pending.values())
        use_llm = mode == "llm" or (mode == "auto" and active_provider in PROVIDER_DISPATCH)
        if use_llm:
            for start in range(0, len(pending_list), 25):
                chunk = pending_list[start : start + 25]
                try:
                    translated_map = _translate_batch_llm(chunk, active_provider, model)
                    for k, val in translated_map.items():
                        if val.get("title_zh") or val.get("summary_zh"):
                            cache[k] = val
                            cache_dirty = True
                except Exception:
                    continue
        else:
            raw_titles = [rec["title"] for rec in pending_list if rec["title"]]
            raw_summaries = [rec["summary"] for rec in pending_list if rec["summary"]]
            zh_titles = translate_texts_zero_key(raw_titles)
            zh_summaries = translate_texts_zero_key(raw_summaries)
            title_map = dict(zip(raw_titles, zh_titles))
            summary_map = dict(zip(raw_summaries, zh_summaries))
            for rec in pending_list:
                t_zh = title_map.get(rec["title"], "") if rec["title"] else ""
                s_zh = summary_map.get(rec["summary"], "") if rec["summary"] else ""
                if t_zh or s_zh:
                    cache[rec["key"]] = {"title_zh": t_zh, "summary_zh": s_zh}
                    cache_dirty = True

    if cache_dirty:
        save_translation_cache(cache)

    is_extractive = (digest.get("generator") or {}).get("provider") == "extractive"
    for cat in digest.get("categories", {}).values():
        item_zh_by_id: dict[str, str] = {}
        for item in cat.get("items", []):
            key = make_translation_key(str(item.get("title", "")), str(item.get("summary", "")))
            cached = cache.get(key)
            if cached:
                if cached.get("title_zh") and not item.get("title_zh"):
                    item["title_zh"] = cached["title_zh"]
                if cached.get("summary_zh") and not item.get("summary_zh"):
                    item["summary_zh"] = cached["summary_zh"]
            if item.get("title_zh"):
                item_zh_by_id[item.get("id", "")] = item["title_zh"]

        for cite in cat.get("citations", []):
            key = make_translation_key(str(cite.get("title", "")), "")
            cached = cache.get(key)
            if cite.get("title_zh"):
                continue
            if cite.get("item_id") and cite["item_id"] in item_zh_by_id:
                cite["title_zh"] = item_zh_by_id[cite["item_id"]]
            elif cached and cached.get("title_zh"):
                cite["title_zh"] = cached["title_zh"]

        if is_extractive:
            _localize_extractive_conclusions(cat)

    return digest
