# Bilingual Translation Prompt Contract

You will receive a JSON object containing `items`: a list of `{ "key", "title", "summary" }` records in non-Chinese languages (mainly English).

## Rules
1. Translate each non-empty `title` into accurate, concise Simplified Chinese (`title_zh`).
2. Translate each non-empty `summary` into concise Simplified Chinese (`summary_zh`); if `summary` is empty, return `""`.
3. Preserve industry proper nouns, brand names, model names, and financial figures accurately (e.g., `Asmodee`, `Gamefound`, `TCG`, `Claude Opus 5.6`, `ISPA`, `Sleep Number`).
4. Return ONLY valid JSON in this exact shape:
```json
{
  "translations": [
    { "key": "...", "title_zh": "...", "summary_zh": "..." }
  ]
}
```
