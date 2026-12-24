# Daily News Dashboard (每日资讯看板)

An open-source, **model-agnostic** and **harness-agnostic** personal daily industry briefing dashboard, faithfully styled after the Muse "每日资讯" workspace layout.

- **Public GitHub Pages site**: <https://chenjj-dzl.github.io/daily-info/>
- **Cloud automation**: `.github/workflows/refresh.yml` runs every Tuesday/Friday at 06:00 Beijing time (`0 22 * * 1,4` UTC), refreshes public rankings + news, runs tests, exports the static bundle to `docs/`, and pushes it for Pages deployment.

- **Zero LLM Lock-in**: Pluggable summarizer adapters for any OpenAI-compatible API (OpenAI, DeepSeek, Ark, OpenRouter, Ollama, LM Studio, vLLM), Anthropic Claude, Google Gemini, external CLI/agent commands, or deterministic zero-LLM extractive mode.
- **Harness-Native Workflow**: Any AI coding harness (Antigravity, Claude Code, Codex, OpenCode, Cursor) can run `fetch -> export-prompt -> summarize -> validate` using `AGENTS.md` and `schemas/digest.schema.json`.
- **1:1 Interactive Web UI**:
  - Top date & unread pill + historical date switcher (`<` / dropdown / `>`) + `刷新全部` trigger
  - Sticky category segmented tabs (`AI资讯` / `家具资讯` / `桌游资讯`) with live unread counters
  - Mint-green `今日结论` card with numbered points and clickable `[n]` superscript citations + hover preview
  - Bilingual display (`原文 + 中文翻译`) for non-Chinese news items across citations, feed stream, and `extractive` conclusions (via batched zero-key `clients5` translator + domain terminology glossary + optional Argos offline fallback)
  - Rule-based 5-layer **GTM 决策建议看板** (`决策清单` / `需求信号` / `竞品动作` / `渠道与供给` / `公开市场 TOP10`) for `家具资讯` & `桌游资讯`, integrating local e-commerce & global crowdfunding/retail signals
  - Collapsible `原文引用列表` synchronized with read/unread state & `★ 收藏` bookmarks + topic tags + local watchlist highlight keywords
  - Source health drawer with per-category coverage & latency metrics (`24h 新增`、`平均耗时`、`中文标题/双语/出处覆盖率`)
  - Bottom-right Word-style whole-page find (`页面查找`, highlight & prev/next jump) and `回到顶部` button

## Quick Start

```bash
# 1. Install minimal dependencies (optional if Python stdlib fallback is enough)
pip install -r requirements.txt

# 2. (Optional) Configure any LLM provider
cp .env.example .env

# 3. Fetch live RSS/web sources & generate today's digest
python cli.py refresh

# 4. Launch the dashboard
python cli.py serve --open
```

Then open `http://127.0.0.1:8787`.

## CLI Commands

| Command | Description |
| --- | --- |
| `python cli.py refresh --dry-run` | Test source reachability and feed parsing without writing digests or calling an LLM |
| `python cli.py refresh` | Fetch active/trial feeds, deduplicate, summarize with configured provider, and save `data/digests/YYYY-MM-DD.json` |
| `python cli.py fetch --hours 48` | Only fetch and save raw articles to `data/raw/YYYY-MM-DD.json` |
| `python cli.py export-prompt --date YYYY-MM-DD` | Print/save model-agnostic prompt bundle for any external AI agent harness |
| `python cli.py summarize --provider openai_compat` | Re-summarize an existing raw file with any provider/model |
| `python cli.py translate --date YYYY-MM-DD` | Enrich non-Chinese items with Simplified Chinese translations |
| `python cli.py import-rankings --category furniture --file data.xlsx` | Compute & import 4 TOP20 leaderboards (`total`/`New 365d` sales & revenue) |
| `python cli.py fetch-rankings --category all` | Fetch live boardgame crowdfunding/retail & Amazon US/JP bestsellers + review momentum |
| `python cli.py export-static --out <dir>` | Export self-contained static dashboard snapshot after running strict translation gate |
| `python cli.py validate --date YYYY-MM-DD` | Validate digest structure and citation URL integrity |
| `python cli.py serve --port 8787 --open` | Serve the web dashboard and REST API |

## Model & Harness Integration

Set `DAILY_NEWS_PROVIDER` in `.env`:
- `extractive` (default): Zero-API-key deterministic summary built from ranked `P0`/`T1`/`T2` items.
- `openai_compat`: Works with OpenAI, DeepSeek, Qwen, Volcengine Ark, OpenRouter, Ollama, LM Studio.
- `anthropic`: Claude Messages API.
- `gemini`: Gemini `generateContent` API.
- `command`: Pipes the prompt JSON into `DAILY_NEWS_COMMAND` on `stdin` and reads digest JSON from `stdout`.

Or let any AI agent harness follow [AGENTS.md](AGENTS.md) directly.

## Tests

```bash
python -m unittest discover -s tests -v
```

## GitHub Pages 静态发布

仓库的 GitHub Pages Source 为 `main` 分支的 `/docs` 目录。云端工作流会自动执行：

1. 运行全部单元测试；
2. `python cli.py fetch-rankings --category all` 更新可公开获取的榜单与零售趋势（失败时保留旧快照）；
3. `python cli.py refresh --provider extractive` 抓取新闻、生成简报、补齐双语翻译并执行降级保护；
4. `python cli.py validate` 校验引用与结构；
5. `python cli.py export-static --out docs --max-dates 14` 导出严格双语门禁的静态快照、localStorage 阅读状态适配器及 `.nojekyll`；
6. 自动提交 `data/digests`、`data/rankings`、`docs/` 并推送上线。

所有日期标签统一使用北京时间（UTC+8），即使 GitHub Actions runner 运行在 UTC，也不会把周二 06:00 的更新写成周一日期。线上页面的收藏、已读和本地关注词保存在访客自己的浏览器；静态版不执行后台抓取，点击“刷新全部”会提示需要由云端工作流更新快照。

## Windows Scheduled Refresh

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_refresh.ps1
```

## 数据来源与月度更新 SOP（免费自动 + 情报通月度手动拉取）

为了在零额外 API 费用前提下兼顾**准确性**与**效率**，本项目采用 **“免费公开源每日自动跑 + 中国大陆电商床垫核心底座按月手动拉取情报通”** 的混合架构：

### 1. 免费全自动渠道（`python cli.py refresh` / `python cli.py fetch-rankings --category all`）

- **行业资讯流（含熔断半开恢复 & 板块降级保护）**：
  - **AI 资讯**：OpenAI、Google AI、Hugging Face、Simon Willison、The Decoder、TechCrunch、量子位、Ars Technica、HN AI。
  - **家具与睡眠资讯**：CPSC 官方安全召回（T1/P0）、ISPA、Bedding News Now、BedTimes、Sleep Savvy、NapLab、Sleepopolis、Home News Now、Business of Home、Furniture News UK、今日家居、77度家居、Dezeen、Design Milk。
  - **规则类桌游资讯**：ICv2、W. Eric Martin、Rascal News、机核 GCORES 等，抓取层前置过滤非规则盲盒/周边/纯收藏卡。
  - **稳定性护栏**：连续失败 3 次自动进入 24 小时熔断冷却并到期试探恢复；核心源（P0/T1）失败且板块源成功率 `< 70%` 时自动沿用上一期完整简报（`carried_forward`）；前端顶部提供“信源健康自检表”。
- **桌游公开榜单（全自动）**：
  - 全球众筹硬数榜：TTA（Kickstarter / Gamefound / BackerKit）+ Gamefound + 摩点 + 新物集。
  - 零售与社区风向：Philibert（法国专营店）+ BGG Hot + Amazon US / Amazon JP 桌游热销榜。
- **家具海外高频风向（全自动）**：
  - 接入 **Amazon US 寝具 / 家具 Best Sellers 与 New Releases**（4 个免费公开实时榜），作为美国线上爆款与新品热度风向，仅展示排位与评分评论数，**不与国内人民币销额混排**。
- **热榜防风控与保底**：
  - 如需提升 Amazon 及 Cloudflare 站点的抓取通过率，可在本机可选安装浏览器 TLS 指纹库：`pip install curl_cffi`（系统会自动优先启用 Chrome 指纹，未安装则自动回退 `requests`）。
  - 任一热榜若单次触发验证码或超时，系统自动沿用上一次成功快照并标注抓取时间，不会覆盖成空白。

### 2. 中国大陆电商床垫/家具核心榜单（每月维度手动拉取 · 情报通）

由于天猫、京东、抖音前台隐藏精确退货后销额且存在强风控，**中国大陆电商床垫 TOP20 销额/销量榜固定采用“每月手动拉取情报通数据 → 一键导入”流程**：

1. **拉取周期**：每月 **1–5 日**，从 **情报通** 手动拉取上月（或年度累计）维度数据，覆盖 **天猫、京东、抖音** 床垫/核心家具类目。
2. **导出表格要求（`.xlsx`）**：
   - 分平台保留 Sheet 名称：`天猫`、`京东`、`抖音`。
   - 推荐包含字段：`宝贝名称`、`掌柜名`（或 `品牌`）、`宝贝链接`、`上架月份`（或 `上市日期`）、`退货后销量`、`退货后销售额`、`商品类别`。
3. **一键清洗并入库**：
   ```powershell
   python cli.py import-rankings --category furniture --file "D:\path\to\情报通_2026年12月_床垫.xlsx" --date 2026-12-31 --note "情报通 2026年1–12月床垫榜单（天猫/京东/抖音，New=近365天上架）"
   ```
4. **内置校验与保护**：
   - 导入时自动按天猫/京东/抖音商品 ID 去重（防止同款 SKU 多次占位）。
   - 自动按 `ref_date` 切分“上市至今累计（total）”与“近 365 天新品（New）”四张 TOP20 榜。
   - **不会覆盖**已抓取的 Amazon US 免费海外实时风向（`retail_trends` 会自动保留）。
