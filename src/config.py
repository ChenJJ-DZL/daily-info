"""Configuration loader for `.env`, categories, sources registry, and watchlist."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
PROMPTS_DIR = ROOT_DIR / "prompts"
SCHEMAS_DIR = ROOT_DIR / "schemas"
DATA_DIR = ROOT_DIR / "data"
WEB_DIR = ROOT_DIR / "web"


def load_dotenv(env_path: Path | None = None) -> dict[str, str]:
    """Load simple KEY=VALUE pairs from `.env` into os.environ without overriding existing vars."""
    path = env_path or (ROOT_DIR / ".env")
    loaded: dict[str, str] = {}
    if not path.exists():
        return loaded
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded


@dataclass(frozen=True)
class CategoryConfig:
    """Category tab definition."""

    id: str
    label: str
    conclusion_title: str
    max_conclusions: int = 7
    order: int = 0


def load_categories(path: Path | None = None) -> list[CategoryConfig]:
    """Load and sort dashboard category tabs from `config/categories.yaml`."""
    target = path or (CONFIG_DIR / "categories.yaml")
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    items = [
        CategoryConfig(
            id=str(entry["id"]),
            label=str(entry["label"]),
            conclusion_title=str(entry.get("conclusion_title") or f"{entry['label']} · 今日结论"),
            max_conclusions=int(entry.get("max_conclusions", 7)),
            order=int(entry.get("order", idx)),
        )
        for idx, entry in enumerate(data.get("categories", []))
    ]
    return sorted(items, key=lambda c: c.order)


def load_sources_registry(path: Path | None = None) -> dict[str, Any]:
    """Load tiered source registry YAML dict."""
    target = path or (CONFIG_DIR / "sources.yaml")
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {"governance": {}, "sources": []}


def save_sources_registry(registry: dict[str, Any], path: Path | None = None) -> None:
    """Persist source registry YAML cleanly while preserving UTF-8 characters."""
    target = path or (CONFIG_DIR / "sources.yaml")
    target.write_text(
        yaml.safe_dump(registry, allow_unicode=True, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )


def load_watchlist_keywords(path: Path | None = None) -> list[str]:
    """Extract bullet entity names from `config/watchlist.md`."""
    target = path or (CONFIG_DIR / "watchlist.md")
    if not target.exists():
        return []
    keywords: list[str] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*[-*]\s+(.+?)\s*$", line)
        if m:
            keywords.append(m.group(1).strip())
    return keywords


def load_prompt_template(path: Path | None = None) -> str:
    """Read the model-agnostic summarization prompt contract."""
    target = path or (PROMPTS_DIR / "summarize.md")
    return target.read_text(encoding="utf-8")
