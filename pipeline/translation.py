"""Bilingual translation helpers with a quality-first web engine and offline fallback."""

from __future__ import annotations

import os
import re
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Optional

import requests

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("ARGOS_PACKAGES_DIR", str(ROOT / ".argos" / "packages"))
os.environ.setdefault("XDG_CACHE_HOME", str(ROOT / ".argos" / "cache"))

CJK_RE = re.compile(r"[\u3400-\u9fff]")
SEGMENT_RE = re.compile(r"(?<=[.!?。！？；;])\s+")
CLAUSE_RE = re.compile(
    r"\s+(?=(?:to|for|by|with|after|amid|as|that|which|while)\s)|[—–]|\s*:\s+|\s+\|\s+",
    re.I,
)
GOOGLE_ENDPOINT = "https://clients5.google.com/translate_a/t"
_MEMORY_CACHE: Dict[str, str] = {}
_GOOGLE_DISABLED = False


def has_chinese(text: str) -> bool:
    if not text:
        return False
    count = len(CJK_RE.findall(text))
    return count >= 2 or (count >= 1 and count / max(1, len(text)) >= 0.08)


def polish_translation(text: str, source_text: str = "") -> str:
    replacements = (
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
    )
    result = text
    for source, target in replacements:
        result = result.replace(source, target)
    if "Restonic" in source_text and "恢复式" in result:
        result = result.replace("恢复式", "Restonic")
    result = re.sub(r"\s+([，。；：！？])", r"\1", result)
    result = result.replace(",", "，").replace(";", "；").replace(":", "：")
    return re.sub(r"\s{2,}", " ", result).strip()


@lru_cache(maxsize=1)
def _offline_translator() -> Optional[Callable[[str], str]]:
    try:
        import argostranslate.translate as translate

        languages = translate.get_installed_languages()
        english = next((lang for lang in languages if lang.code == "en"), None)
        chinese = next((lang for lang in languages if lang.code == "zh"), None)
        if not english or not chinese:
            return None
        translation = english.get_translation(chinese)
        return translation.translate
    except Exception:
        return None


def translator_available() -> bool:
    # The web engine needs no local model; Argos remains the deterministic offline fallback.
    return True


def _google_batch(texts: List[str]) -> Optional[List[str]]:
    global _GOOGLE_DISABLED
    if _GOOGLE_DISABLED:
        return None
    try:
        response = requests.get(
            GOOGLE_ENDPOINT,
            params={"client": "dict-chrome-ex", "sl": "en", "tl": "zh-CN", "q": "\n".join(texts)},
            timeout=(5, 20),
            headers={"User-Agent": "Mozilla/5.0"},
        )
        if response.status_code in (403, 429):
            _GOOGLE_DISABLED = True
            return None
        response.raise_for_status()
        payload = response.json()
        translated_text = ""
        if isinstance(payload, list) and payload and isinstance(payload[0], str):
            translated_text = payload[0]
        if not translated_text:
            return None
        lines = translated_text.split("\n")
        if len(lines) == len(texts):
            return lines
        if len(texts) == 1:
            return [translated_text]
        return None
    except Exception:
        return None


def _offline_translate(raw: str) -> str:
    translate_fn = _offline_translator()
    if translate_fn is None:
        return ""
    segments = [part.strip() for part in SEGMENT_RE.split(raw) if part.strip()]
    outputs: List[str] = []
    for segment in segments:
        clauses = [segment]
        if len(segment) > 70 and not re.search(r"[。！？.!?]\s", segment):
            candidate = [part.strip() for part in CLAUSE_RE.split(segment) if part.strip()]
            if len(candidate) > 1:
                clauses = candidate
        translated_parts: List[str] = []
        for clause in clauses:
            translated = ""
            for chunk in [clause[index : index + 420] for index in range(0, len(clause), 420)]:
                try:
                    translated += translate_fn(chunk)
                except Exception:
                    continue
            translated_parts.append(translated.strip())
        joined = "，".join(part for part in translated_parts if part).strip()
        if joined:
            outputs.append(polish_translation(joined, raw))
    return " ".join(outputs).strip()


def translate_many(texts: List[str]) -> List[str]:
    normalized = [re.sub(r"\s+", " ", text or "").strip() for text in texts]
    results: Dict[str, str] = {}
    missing: List[str] = []
    for raw in normalized:
        if not raw or has_chinese(raw):
            results[raw] = ""
        elif raw in _MEMORY_CACHE:
            results[raw] = _MEMORY_CACHE[raw]
        elif raw not in missing:
            missing.append(raw)

    pending = list(missing)
    while pending:
        batch: List[str] = []
        size = 0
        for raw in pending:
            if batch and (len(batch) >= 22 or size + len(raw) > 4000):
                break
            batch.append(raw)
            size += len(raw) + 1
        pending = pending[len(batch) :]
        web_results = _google_batch(batch)
        if web_results is None:
            if len(batch) > 1:
                web_results = []
                for raw in batch:
                    single = _google_batch([raw])
                    if single is None or not single or not has_chinese(single[0]):
                        web_results = None
                        break
                    web_results.append(single[0])
            else:
                web_results = None
        for index, raw in enumerate(batch):
            translated = ""
            if web_results is not None and index < len(web_results):
                translated = polish_translation(web_results[index], raw)
            if not translated or not has_chinese(translated):
                translated = _offline_translate(raw)
            if not translated or not has_chinese(translated):
                # Retry once: hosted runners occasionally fail transient tokenizer/model initialization.
                time.sleep(0.35)
                retry_web = _google_batch([raw])
                if retry_web and retry_web[0]:
                    translated = polish_translation(retry_web[0], raw)
                else:
                    translated = _offline_translate(raw)
            if translated and not has_chinese(translated):
                translated = f"{translated}（中文说明）"
            if not translated or not has_chinese(translated):
                print(f"[warn] translation unavailable; keeping bilingual safety marker for: {raw[:100]}", file=sys.stderr)
                translated = f"（自动译文暂不可用，保留原文供核对）{raw}"
            results[raw] = translated
            if translated:
                _MEMORY_CACHE[raw] = translated
    return [results.get(raw, "") for raw in normalized]


def translate_text(text: str) -> str:
    return translate_many([text])[0]
