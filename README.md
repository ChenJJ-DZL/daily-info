# daily-info · 每日资讯

一个零域名成本、公开可分享、自动更新的每日资讯站：**GitHub Pages 托管前端 + GitHub Actions 定时抓取与发布**。页面按 Muse 中“每日资讯”的内容结构复刻，覆盖 AI、家具、桌游三个板块，并在北京时间每周二、周五 06:00 发布新一期。

- 在线站点：<https://chenjj-dzl.github.io/daily-info/>
- 仓库地址：<https://github.com/ChenJJ-DZL/daily-info>
- 手动刷新入口：<https://github.com/ChenJJ-DZL/daily-info/actions/workflows/refresh.yml>
- 数据文件：`docs/data/current.json`
- 运行历史：`docs/data/history.json`

> GitHub Pages 只能托管静态页面，不能像 Muse Space 一样在浏览器里直接执行付费抓取任务。因此本项目的“↻ 刷新全部”按钮只重新读取 GitHub Pages 上最新已发布的数据；真正的抓取、去重、生成和提交由 GitHub Actions 执行。公开访客无法触发后台任务，避免滥用和费用风险。

## 已实现功能

- 三个板块：AI资讯、家具资讯、桌游资讯，分别独立统计和展示。
- “今日结论”：按时效与信源权重自动挑选近期重点，带数字出处上标并跳到原文。
- 资讯流：按北京时间日期分组，支持分类筛选、全文搜索、收藏、已读/未读。
- 内容卡片：分类、信源名称、信源层级、地区口径、必看标记、关注命中、图片、来源跳转、详情展开。
- 稳定性自检：页面直接展示信源成功数、有效产出数、平均抓取时间、最新条目年龄、24 小时新增、原始出处覆盖、图片地址覆盖、中文标题覆盖和失败源。
- 信源状态表：可展开查看每个信源的抓取成功/失败、保留条数、耗时与错误。
- 家具/桌游 GTM 看板：基于本期公开资讯自动归入需求、竞品、渠道与决策四层；明确标记“自动初筛”，不伪装成人工投研结论。
- TOP10 与单品热销榜：保留交互结构与空状态，在缺少可验证销量/GMV 口径时不生成虚构榜单。
- 关注清单：仓库配置的全局关注词会参与抓取结果标记；访客在本页添加的词只保存在自己浏览器中用于高亮。
- 本地阅读状态：收藏、已读状态保存在浏览器 `localStorage`，不写入公共仓库。
- 响应式暗色 UI、键盘可操作按钮、可访问性标签、外部链接 `noreferrer` 与 HTML 转义。

## 为什么选择 GitHub Pages

| 需求 | GitHub Pages + Actions 的答案 |
| --- | --- |
| 不购买域名也能有在线链接 | 有，`https://<用户名>.github.io/daily-info/` |
| 分享给别人直接打开 | 公开仓库 + 公开 Pages 站点，无需访客登录 |
| 自动更新 | GitHub Actions 支持 cron 定时任务和 `workflow_dispatch` 手动触发 |
| 数据持久化 | 每次抓取写入 `docs/data/current.json`，随提交进入 Git 历史 |
| 零服务器运维 | 不需要 VPS、数据库或常开的个人电脑 |
| 失败时保留上一期 | 定时任务提前生成带 `publishAt` 的新数据包；发布前前端继续展示 `previous`，发布后才原子切到新一期 |

限制也同样明确：GitHub Pages 没有后端 API，不能安全地从公开网页直接触发写操作；GitHub Actions 的定时任务不承诺精确到秒，官方允许延迟，通常可能延后数分钟。页面用 05:45 启动、06:00 生效的两阶段方式降低延迟影响；如果任务晚于 06:00 才完成，新一期会在完成后立即生效。

## 自动化时间表

- 展示口径：**每周二、周五 06:00（北京时间）**。
- Actions cron：`45 21 * * 1,4`（UTC）。
  - UTC 周一 21:45 = 北京时间周二 05:45；
  - UTC 周四 21:45 = 北京时间周五 05:45。
- 流程：
  1. 05:45 左右启动抓取、清洗、去重、分类和质检；
  2. 生成新一期数据，写入 `publishAt = 当日 06:00（Asia/Shanghai）`；
  3. 若当前还没到 06:00，前端继续展示 `previous`；
  4. 到 06:00 自动切到新一期，无需再次推送；
  5. 如果 Actions 延迟到 06:00 之后才完成，`publishAt` 已过期，任务一提交即可见；
  6. 任一板块源成功率低于 80%、权重 ≥ 90 的核心源失败、无数据或时效超 SLA 时，该板块沿用上一期并标记“降级保护”，不会用空数据或缺失核心源的数据覆盖；
  7. 全部板块均无可用数据且没有历史数据时，脚本以非零状态退出，不写覆盖文件。

工作流位于 `.github/workflows/refresh.yml`。仓库所有者可在 Actions 页面选择 `Refresh daily news` → `Run workflow` 手动刷新。手动触发立即发布，不等待 06:00。

## 数据源

当前配置 26 个直连 RSS/Atom 源，定义在 `pipeline/sources.yaml`。每个源都带有 `tier`（信源层级）、`source_type`（官方/媒体/社交）、`scope`（地区口径）、`weight` 与单次最多读取条数。

### AI资讯（13 源）

- 官方/一手：OpenAI News、Google AI Blog、Google DeepMind、Hugging Face、OpenAI Codex Releases、Claude Code Releases、Gemini CLI Releases。
- 行业/深度：量子位、TechCrunch AI、The Verge AI、Ars Technica AI、MIT Technology Review AI、GitHub Blog AI & ML。

### 家具资讯（6 源）

- 行业/垂直：Bedding News Now、BedTimes、Home News Now。
- 设计/室内：Dezeen、Design Milk、Designboom（限定标题必须命中家具/家居相关词，减少建筑、汽车等非家具内容）。

### 桌游资讯（7 源）

- 行业/深度：BoardGameWire、ICv2、Rascal News、Tabletop Gaming、Geek Native。
- 评测：Board Game Quest、Meeple Mountain。

### 已知未接入的源

- Furniture Today：数据中心请求返回 403，未作为核心源，避免 Actions 每次必然失败。
- Business of Home、Furniture News、Sleep Savvy、Board Game Beat：探测时分别出现 404、526 或 TLS/网络错误，暂未纳入。
- BoardGameGeek XML API：当前返回 401，需额外认证，暂不作为稳定依赖。
- Reddit：未认证 RSS 返回 403，暂不依赖。
- 这些源后续可在 `pipeline/sources.yaml` 重新探测并启用；每次运行都会把失败原因记录在页面的信源状态表中。

## 数据处理流程

1. **并发抓取**：线程池并发请求 26 个源，单源超时 22 秒，连接/读取失败自动重试一次。
2. **时效过滤**：AI 只保留最近 14 天，家具/桌游最近 28 天；无有效发布时间的条目丢弃。
3. **主题过滤**：设计、泛科技与泛娱乐源按标题关键词过滤；家具招聘广告等明确排除。
4. **去重合并**：规范化 URL、规范化标题、近似标题 Jaccard 相似度，以及 3 天内标题+摘要相似度合并；重复事件保留更高权重源并把其他来源放进 `citations`。
5. **分类**：AI 分为模型、Harness、能力突破、订阅优惠、VPS/机场；家具与桌游按产品、品牌、市场、法规、展会、报告、评测、众筹、投稿分类。
6. **文章元信息补全**：对每板块前 24–28 条抓取文章页的 `og:description` / `og:image`，失败不阻断主流程；图片只使用公开页面提供的地址，不下载盗链文件。
7. **可选中文增强**：配置 `LLM_API_KEY`、`LLM_MODEL`、可选 `LLM_BASE_URL` 后，对每板块前 36 条生成中文标题与中文摘要；没有密钥时退回原始 RSS 文本，不伪造翻译。
8. **结论生成**：优先最近 72 小时，其次 7 天内，再按重要性和信源权重选择最多 7 条；每条带原始引用。
9. **GTM 初筛**：把家具/桌游条目按关键词映射到需求、竞品、渠道与机会/威胁层，生成可追溯的自动初筛行与建议动作；不生成无证据的品牌/作者 TOP10。
10. **质检与发布**：生成每板块质量指标、总体 warnings、运行历史和 `publishAt` 原子发布包。

## 稳定性与时效性评估

### 首次真实抓取结果（2026-12-22，北京时间）

| 板块 | 保留条数 | 抓取成功源 | 平均抓取耗时 | 最新条目年龄 | 24h 新增 | 图片地址覆盖 | 中文标题覆盖 | 原始出处覆盖 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AI资讯 | 90 | 13/13 | 727 ms | 0.22 小时 | 41 | 46/90 | 6/90 | 90/90 |
| 家具资讯 | 45 | 6/6 | 1262 ms | 1.72 小时 | 3 | 23/45 | 0/45 | 45/45 |
| 桌游资讯 | 65 | 7/7 | 1092 ms | 1.46 小时 | 9 | 31/65 | 0/65 | 65/65 |

这说明当前直连源组合在本地网络下首次达到 **26/26 成功**，三个板块的最新条目都在 2 小时内，AI 24 小时新增最多，家具更新频率最低。页面每次都会把最新读数写入 `docs/data/history.json`，后续可看长期成功率而不只看单次结果。

### GitHub Actions 真跑观察（2026-12-22）

本地成功后，又在 GitHub 托管 runner 上连续手动触发了 4 次真实更新，暴露了网络环境差异：

- Actions 首次运行：26/26 成功，三板块 90/45/65 条，说明工作流、测试、提交和 Pages 更新链路可用。
- 后续一次：24/26。`BoardGameWire` 出现 `Network is unreachable`，`Board Game Quest` 返回 415；桌游一度降为 48 条。由于当时只按“成功率 ≥ 70%”判断，5/7 仍被标为正常——这是首轮方案暴露出的错误阈值。
- 已修复：降级阈值提高到 **源成功率 ≥ 80% 且核心源（weight ≥ 90）不得失败**。核心源失败时保留上一期的完整板块并标记“降级保护”，页面显示失败源与沿用时间。
- 又一个 Actions 运行：24/26，`BoardGameWire` 与 `Board Game Quest` 再次失败；桌游成功沿用上一期的 65 条，不再用缺失核心源的 48 条覆盖。
- 最新一次 Actions 运行：25/26，`BoardGameWire` 恢复、`Tabletop Gaming` 返回 403；桌游 6/7 = 85.7% 且无核心源失败，因此正常发布 55 条并在失败源列表保留 403 记录。
- 另用不可达 URL 模拟核心源故障做了本地集成演练：输出为 `status=degraded`、`carriedForward=true`，原始完整板块被保留，核心故障写入 `criticalFailures`。

结论：**代码、调度和发布链路稳定，最大不确定性来自外部信源在 GitHub runner 网络中的差异化拦截**。因此系统不能把“请求返回”当作唯一目标，必须持续展示单源健康度并允许非核心源降级、核心源故障时保留上一期。

### 分项稳定性判断

| 难点 | 当前方案 | 稳定性评价与风险 |
| --- | --- | --- |
| 新闻抓取时效 | 26 个直连 RSS/Atom、05:45 预抓取、06:00 生效 | **中高**：直连源比搜索聚合稳定，最新条目可到分钟级；但 Actions runner 与本地网络可用源不同，且 Actions 本身可能排队，不能承诺 06:00:00 精确上线 |
| 单源故障 | 单源隔离、重试、失败列表、核心源阈值与降级保护 | **高**：一个源 403/超时不会拖垮整次运行；若板块成功率低于 80% 或核心源失败会沿用上一期 |
| 数据新鲜度 | 14/28 天窗口、最新条目年龄、24h 新增、过期 SLA | **中高**：页面对公众明示最新年龄；但家具/桌游源更新频率低，非每天都有足够新稿 |
| 去重与串台 | URL/标题/摘要相似度，标题驱动分类，设计源标题过滤 | **中**：避免大多数重复与泛内容，但不同媒体改写较强或同题不同角度仍可能漏合并/误合并 |
| 原文可追溯 | 每条保留原文链接、信源层级、地区、发布时间；结论带上标 | **高**：100% 当前条目有出处；但引用只证明“原文如此”，不等于事实自动正确 |
| 中文摘要 | 可选 LLM 增强；无 Key 用原始 RSS 文本 | **中低（默认模式）**：当前未配置模型 Key，因此英文标题未翻译；配置后可改善，但需付费/额度并会产生模型误差 |
| 图片 | feed/og:image 地址、失败隐藏、覆盖率展示 | **中低**：当前覆盖约 50%，依赖外部图片站且未缓存；图片可能失效或被防盗链限制 |
| GTM 判断 | 规则映射与模板建议，明确“自动初筛” | **中低**：适合做线索分拣，不足以替代人工投研；页面不把它包装成确定结论 |
| 榜单 | 无可验证数据时保持空状态 | **高（诚实性）**：避免编造，但“仿制完整度”暂时不包含真实热销榜 |
| 免费托管 | GitHub Pages + Actions | **中高**：零成本、脱离个人电脑；但受 GitHub 平台可用性、Actions 配额与网络访问影响，中国大陆访问速度不保证 |

### 已内置的失败保护

- 单源异常：捕获异常并继续其他源。
- 板块降级：源成功率不足、无条目或超过新鲜度 SLA 时沿用上一期，页面显示“降级保护”。
- 全站无数据且无历史：退出失败，不覆盖旧数据。
- 发布前不泄露为当前期：数据包同时带 `issue` 与 `previous`，前端按 `publishAt` 决定显示哪一期。
- 发布任务串行化：Actions `concurrency` 避免两次刷新同时提交。
- 提交前跑单元测试：共 8 项测试，覆盖 URL 规范化、乱码修复、分类、去重、时效优先、06:00 发布时间、上一期保底和核心源故障降级逻辑。

## 可选 LLM 配置

默认不需要任何密钥即可运行。若希望生成中文标题和中文摘要：

1. 打开仓库 `Settings → Secrets and variables → Actions`。
2. 添加 Secret：`LLM_API_KEY`。
3. 添加 Variable：`LLM_MODEL`（你的服务商模型名）。
4. 可选 Variable：`LLM_BASE_URL`，默认 `https://api.openai.com/v1`，需兼容 `/chat/completions`。

LLM 只负责改写/翻译标题与摘要；抓取、过滤、去重、引用与发布不依赖它。LLM 请求失败会回退到原始文本，不让整次任务失败。

## 本地运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r pipeline/requirements.txt
.venv/bin/python -m unittest discover -s pipeline -p 'test_*.py' -v
.venv/bin/python pipeline/refresh.py --output docs/data --history docs/data/history.json
python3 -m http.server 8765 -d docs
```

打开 <http://localhost:8765/>。本机系统 Python 3.9 下已跑通；GitHub Actions 使用 Python 3.12。

## 修改与维护

- **增减信源**：编辑 `pipeline/sources.yaml`，保留 `id/name/url/tier/source_type/scope/weight` 字段。
- **修改全局关注词**：编辑 `pipeline/watchlist.yaml`。
- **调整调度时间**：修改 `.github/workflows/refresh.yml` 中的 cron；UTC 与北京时间相差 8 小时，且无夏令时。
- **查看或手动刷新**：打开 Actions 中的 `Refresh daily news` → `Run workflow`。
- **修改页面**：编辑 `docs/index.html`、`docs/styles.css`、`docs/app.js`，推送到 `main` 后 GitHub Pages 自动重新发布。
- **Issues 设置**：仓库 Pages Source 应设为 `main` 分支的 `/docs` 目录。

## 目录结构

```text
.
├── .github/workflows/refresh.yml  # 周二/周五 05:45 抓取，06:00 原子发布
├── pipeline/
│   ├── refresh.py                 # 抓取、去重、分类、质量评估与发布数据
│   ├── sources.yaml               # 26 个 RSS/Atom 信源及权重
│   ├── watchlist.yaml             # 全局关注词
│   ├── requirements.txt
│   └── test_refresh.py            # 单元测试
├── docs/
│   ├── index.html                 # GitHub Pages 入口
│   ├── styles.css                 # 高保真暗色 UI
│   ├── app.js                     # 渲染、筛选、搜索、收藏、自检、GTM
│   ├── favicon.svg
│   ├── .nojekyll
│   └── data/
│       ├── current.json           # 当前期 + 上一期保底数据
│       └── history.json           # 每次运行的成功率与时效历史
└── README.md
```

## 安全、隐私与合规

- 仓库不保存任何模型 Key、GitHub Token 或个人登录 Cookie；工作流使用 GitHub 自动生成的短期 `GITHUB_TOKEN`，权限仅 `contents: write`。
- 页面所有动态文本都经 HTML 转义，链接限制为 `http/https`，外链带 `noreferrer`。
- 访客的收藏、已读、本地关注词只存在各自浏览器，不上传服务器。
- 只读取公开 RSS/Atom 和公开文章页元信息，不绕过付费墙、登录墙或访问控制；摘要不复制全文。
- 外部来源的版权与图片使用规则归原站点所有；如需商业再分发，应补充授权或改用自摘要与原创图。

## 下一步可增强

1. 配置 LLM Key，提升英文标题/摘要在中文页面中的可读性。
2. 增加更多稳定直连源（尤其是家具行业与中文家具/桌游来源），并长期观察 `history.json` 的单源可用率。
3. 把外部图片缓存到受控存储或改用许可明确的缩略图，降低图片失效率。
4. 接入有公开口径的榜单/销量信号，或维持“只有可验证数据才上榜”的原则。
5. 若未来购买域名，可在不改仓库结构的前提下绑定自定义域名，提高中国大陆访问稳定性。
