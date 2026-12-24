# AGENTS.md — Universal Harness & Model Maintenance Guide

This repository is intentionally **model-agnostic** and **harness-agnostic**. Any coding agent harness (Antigravity, Claude Code, Codex, OpenCode, Cursor, Gemini CLI, or scheduled CI) paired with any model can fetch, summarize, validate, and extend this dashboard without vendor lock-in.

## Architecture Overview

```text
config/*.yaml + config/watchlist.md
        │
        ▼
  src/fetcher.py  ──► data/raw/YYYY-MM-DD.json      (RSS/Atom/HTML + circuit-breaker)
        │
        ▼
  src/summarizer.py ──► data/digests/YYYY-MM-DD.json (via LLM API, CLI command, or Harness)
        │
        ▼
  src/store.py + src/server.py ──► web/ (1:1 Muse-style UI + read_state.json + history)
```

## Harness-Direct Summarization Workflow (Zero API Key Required)

If no external LLM API key is configured in `.env`, the acting agent harness itself can produce the daily digest:
1. Run `python cli.py fetch --hours 48` to collect and deduplicate raw articles into `data/raw/YYYY-MM-DD.json`.
2. Run `python cli.py export-prompt --date YYYY-MM-DD` to render the full model-agnostic prompt bundle (rules + `prompts/summarize.md` + `config/watchlist.md` + raw articles).
3. Synthesize the JSON output strictly matching `schemas/digest.schema.json` (including `title_zh` and `summary_zh` Simplified Chinese translations for any non-Chinese item).
4. Save it to `data/digests/YYYY-MM-DD.json` and run `python cli.py validate --date YYYY-MM-DD`.
   (Or run `python cli.py translate --date YYYY-MM-DD` to auto-enrich non-Chinese items into bilingual entries.)

## Non-Negotiable Invariants

1. **Zero Model / Harness Lock-in**: Never hardcode a specific vendor SDK as a required dependency. Keep `src/summarizer.py` pluggable (`openai_compat`, `anthropic`, `gemini`, `command`, `extractive`).
2. **Citation Integrity**: Every `[n]` superscript marker inside `conclusions[].text` must map to a valid entry in `citations[]` with a real fetched `url`. Never fabricate URLs or stats.
3. **Source Governance**: Respect `config/sources.yaml` statuses (`active`, `trial`, `paused`, `quarantined_ref`, `banned`). Never auto-unban `banned` sources and never auto-promote `trial` sources to `T1`.
4. **Minimal Dependencies**: Keep runtime working on Python 3.10+ with minimal packages (and pure stdlib fallback wherever practical). Frontend must stay zero-build (`web/index.html`, `web/styles.css`, `web/app.js`).
5. **Verification**: Run `python -m unittest discover -s tests -v` after any code or schema change.
