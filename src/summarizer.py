"""Model-agnostic & harness-agnostic digest summarizer with deterministic fallback."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from datetime import datetime, timezone
from typing import Any
from urllib.request import Request, urlopen

from .config import CategoryConfig, load_categories, load_prompt_template, load_watchlist_keywords
from .store import format_display_updated_at


def _extract_json_object(text: str) -> dict[str, Any]:
    """Parse JSON from raw model output, stripping optional markdown code fences."""
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def build_prompt_bundle(date_str: str, raw_payload: dict[str, Any], max_items_per_cat: int = 45) -> dict[str, Any]:
    """Construct a compact, model-agnostic prompt bundle for external LLMs or agent harnesses."""
    categories = load_categories()
    system_contract = load_prompt_template()
    watchlist = load_watchlist_keywords()

    items_by_cat: dict[str, list[dict[str, Any]]] = {c.id: [] for c in categories}
    raw_by_cat: dict[str, list[dict[str, Any]]] = {c.id: [] for c in categories}
    for item in raw_payload.get("items", []):
        cid = item.get("category")
        if cid in raw_by_cat:
            raw_by_cat[cid].append(item)

    for cid, cat_items in raw_by_cat.items():
        ranked = sorted(
            cat_items,
            key=lambda x: (
                1 if x.get("priority") == "P0" else 0,
                1 if x.get("tier") == "T1" else 0,
                x.get("published_at") or "",
            ),
            reverse=True,
        )
        for item in ranked[:max_items_per_cat]:
            items_by_cat[cid].append(
                {
                    "id": item["id"],
                    "title": item["title"],
                    "url": item["url"],
                    "source": item["source"],
                    "published_at": item.get("published_at", ""),
                    "tier": item.get("tier", "T2"),
                    "priority": item.get("priority", "P1"),
                    "summary": item.get("summary", ""),
                }
            )

    user_instruction = {
        "date": date_str,
        "display_updated_at": format_display_updated_at(),
        "watchlist_entities": watchlist,
        "categories": [
            {
                "id": c.id,
                "label": c.label,
                "conclusion_title": c.conclusion_title,
                "max_conclusions": c.max_conclusions,
                "raw_items": items_by_cat[c.id],
            }
            for c in categories
        ],
        "output_requirement": (
            "Return ONLY valid JSON with top-level keys: date, updated_at, display_updated_at, categories. "
            "Inside categories.<id>, include label, conclusion_title, conclusions ([{index, text}]), "
            "citations ([{id, title, url, source, published_at, tier, item_id}]), and items (can omit full list if unchanged)."
        ),
    }
    return {
        "system": system_contract,
        "user": json.dumps(user_instruction, ensure_ascii=False, indent=2),
    }


def _http_post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json", **headers}, method="POST")
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _call_openai_compat(bundle: dict[str, Any], model_override: str | None = None) -> tuple[dict[str, Any], str]:
    base = os.environ.get("OPENAI_API_BASE", "https://api.openai.com/v1").rstrip("/")
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = model_override or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    if not api_key and "localhost" not in base and "127.0.0.1" not in base:
        raise RuntimeError("OPENAI_API_KEY is not set for openai_compat provider")

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    resp = _http_post_json(
        f"{base}/chat/completions",
        headers,
        {
            "model": model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": bundle["system"]},
                {"role": "user", "content": bundle["user"]},
            ],
        },
    )
    content = resp["choices"][0]["message"]["content"]
    return _extract_json_object(content), model


def _call_anthropic(bundle: dict[str, Any], model_override: str | None = None) -> tuple[dict[str, Any], str]:
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    model = model_override or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set for anthropic provider")

    resp = _http_post_json(
        f"{base}/v1/messages",
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        {
            "model": model,
            "max_tokens": 8192,
            "temperature": 0.2,
            "system": bundle["system"],
            "messages": [{"role": "user", "content": bundle["user"]}],
        },
    )
    content = "".join(block.get("text", "") for block in resp.get("content", []) if block.get("type") == "text")
    return _extract_json_object(content), model


def _call_gemini(bundle: dict[str, Any], model_override: str | None = None) -> tuple[dict[str, Any], str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = model_override or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set for gemini provider")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    resp = _http_post_json(
        url,
        {},
        {
            "system_instruction": {"parts": [{"text": bundle["system"]}]},
            "contents": [{"role": "user", "parts": [{"text": bundle["user"]}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        },
    )
    parts = resp["candidates"][0]["content"]["parts"]
    content = "".join(p.get("text", "") for p in parts)
    return _extract_json_object(content), model


def _call_command(bundle: dict[str, Any], model_override: str | None = None) -> tuple[dict[str, Any], str]:
    cmd_str = os.environ.get("DAILY_NEWS_COMMAND", "").strip()
    if not cmd_str:
        raise RuntimeError("DAILY_NEWS_COMMAND is not set for command provider")
    proc = subprocess.run(
        shlex.split(cmd_str),
        input=json.dumps(bundle, ensure_ascii=False),
        text=True,
        capture_output=True,
        timeout=180,
        check=True,
    )
    return _extract_json_object(proc.stdout), (model_override or cmd_str.split()[0])


def _extractive_summarize(date_str: str, raw_payload: dict[str, Any], categories: list[CategoryConfig]) -> dict[str, Any]:
    """Deterministic zero-LLM fallback summarizer that preserves strict citation links."""
    by_cat: dict[str, list[dict[str, Any]]] = {c.id: [] for c in categories}
    for item in raw_payload.get("items", []):
        cid = item.get("category")
        if cid in by_cat:
            by_cat[cid].append(item)

    cat_payload: dict[str, Any] = {}
    for cat in categories:
        items = by_cat[cat.id]
        ranked = sorted(
            items,
            key=lambda x: (
                1 if x.get("priority") == "P0" else 0,
                1 if x.get("tier") == "T1" else 0,
                x.get("published_at") or "",
            ),
            reverse=True,
        )
        top_items = ranked[: cat.max_conclusions]
        conclusions: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        for idx, item in enumerate(top_items, start=1):
            citations.append(
                {
                    "id": idx,
                    "title": item["title"],
                    "url": item["url"],
                    "source": item["source"],
                    "published_at": item.get("published_at", ""),
                    "tier": item.get("tier", "T2"),
                    "item_id": item["id"],
                }
            )
            snippet = item.get("summary") or ""
            detail = f" — {snippet}" if snippet else ""
            conclusions.append(
                {
                    "index": idx,
                    "text": f"{item['source']}：{item['title']}{detail} [{idx}]",
                }
            )

        if not conclusions:
            conclusions.append({"index": 1, "text": f"当前时间窗口内暂无 {cat.label} 新动态（已保持源站状态监测）。"})

        cat_payload[cat.id] = {
            "label": cat.label,
            "conclusion_title": cat.conclusion_title,
            "conclusions": conclusions,
            "citations": citations,
            "items": items,
        }

    return {
        "date": date_str,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "display_updated_at": format_display_updated_at(),
        "generator": {"provider": "extractive", "model": "deterministic-fallback"},
        "categories": cat_payload,
    }


PROVIDER_DISPATCH = {
    "openai_compat": _call_openai_compat,
    "anthropic": _call_anthropic,
    "gemini": _call_gemini,
    "command": _call_command,
}


def summarize_raw_to_digest(
    date_str: str,
    raw_payload: dict[str, Any],
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Summarize raw items using the configured provider, preserving full raw feed items."""
    categories = load_categories()
    chosen_provider = (provider or os.environ.get("DAILY_NEWS_PROVIDER") or "extractive").strip().lower()

    if chosen_provider == "extractive":
        return _extractive_summarize(date_str, raw_payload, categories)

    caller = PROVIDER_DISPATCH.get(chosen_provider)
    if caller is None:
        raise ValueError(f"Unknown DAILY_NEWS_PROVIDER: '{chosen_provider}'. Expected one of {list(PROVIDER_DISPATCH) + ['extractive']}")

    bundle = build_prompt_bundle(date_str, raw_payload)
    digest, used_model = caller(bundle, model)

    # Ensure metadata and full raw item feeds are preserved regardless of model output truncation
    digest["date"] = date_str
    digest.setdefault("updated_at", datetime.now(timezone.utc).isoformat())
    digest["display_updated_at"] = digest.get("display_updated_at") or format_display_updated_at()
    digest["generator"] = {"provider": chosen_provider, "model": used_model}

    raw_by_cat: dict[str, list[dict[str, Any]]] = {c.id: [] for c in categories}
    for item in raw_payload.get("items", []):
        if item.get("category") in raw_by_cat:
            raw_by_cat[item["category"]].append(item)

    digest_cats = digest.setdefault("categories", {})
    for cat in categories:
        entry = digest_cats.setdefault(
            cat.id,
            {
                "label": cat.label,
                "conclusion_title": cat.conclusion_title,
                "conclusions": [],
                "citations": [],
                "items": [],
            },
        )
        entry["label"] = cat.label
        entry["conclusion_title"] = entry.get("conclusion_title") or cat.conclusion_title
        if not entry.get("items") or len(entry["items"]) < len(raw_by_cat[cat.id]):
            entry["items"] = raw_by_cat[cat.id]

    return digest
