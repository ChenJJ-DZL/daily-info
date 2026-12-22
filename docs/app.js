(() => {
  const REPO_URL = "https://github.com/ChenJJ-DZL/daily-info";
  const ACTIONS_URL = `${REPO_URL}/actions/workflows/refresh.yml`;
  const BOARDS = [
    { key: "ai", label: "AI资讯", filterOrder: ["model", "harness", "breakthrough", "deal", "vps"] },
    {
      key: "furniture",
      label: "家具资讯",
      filterOrder: ["brand", "product", "market", "expo", "regulation", "report", "review"],
    },
    {
      key: "boardgame",
      label: "桌游资讯",
      filterOrder: [
        "product",
        "crowdfunding",
        "brand",
        "market",
        "expo",
        "regulation",
        "report",
        "review",
        "submission",
      ],
    },
  ];
  const CATEGORY_LABELS = {
    model: "模型",
    harness: "Harness",
    breakthrough: "能力突破",
    deal: "订阅优惠",
    vps: "VPS/机场",
    brand: "品牌动态",
    product: "新品/单品",
    crowdfunding: "众筹",
    market: "市场/行业",
    expo: "展会",
    regulation: "法规/政策",
    report: "报告/研报",
    review: "评论/口碑",
    submission: "个人工作室投稿",
  };
  const TIER_LABELS = {
    primary: "一手官方",
    industry: "行业媒体",
    deep: "深度媒体",
    design: "设计媒体",
    review: "评测拆解",
    aggregator: "聚合发现",
    compiled: "编译线索",
    community: "社群舆情",
  };
  const SOURCE_TYPE_LABELS = {
    official: "官方来源",
    reported: "媒体报道",
    social: "社交说法 · 未证实",
  };
  const SCOPE_LABELS = {
    uk: "英国市场口径",
    north_america: "北美口径",
    europe: "欧洲口径",
    china: "中国口径",
    global: "全球口径",
  };
  const GTM_KIND_LABELS = {
    demand_heat: "需求信号",
    consumer_voice: "消费者声音",
    audience: "人群场景",
    competitor_price: "竞品价格",
    competitor_launch: "竞品上新",
    competitor_channel: "渠道变动",
    competitor_marketing: "营销动作",
    channel_landscape: "渠道格局",
    cost: "成本变化",
    regulation_calendar: "法规/活动日历",
    opportunity: "机会",
    threat: "威胁",
    furniture_brand: "家具品牌",
    mattress_brand: "床垫品牌",
    platform: "圈子/平台",
    creator: "作者/工作室",
  };
  const IMPACT_LABELS = {
    high: "影响高 · 本周决策",
    medium: "影响中 · 本月跟进",
    low: "影响低 · 存档观察",
  };
  const RANKING_TABS = [
    { key: "total_amount", label: "total金额榜" },
    { key: "total_units", label: "total数量榜" },
    { key: "new_amount", label: "new金额榜" },
    { key: "new_units", label: "new数量榜" },
  ];
  const SEARCH_PLACEHOLDERS = {
    ai: "搜索模型、产品或厂商，如 Codex、Claude、Gemini",
    furniture: "搜索品牌、品类或市场，如 床垫、宜家、召回",
    boardgame: "搜索桌游、众筹或工作室，如 Kickstarter、DND、展会",
  };
  const WATCH_DESCRIPTIONS = {
    ai: "全局关注词来自仓库 pipeline/watchlist.yaml；本页新添加的词只保存在当前浏览器，用于高亮，不会修改 GitHub 上的自动抓取配置。",
    furniture: "全局关注词来自仓库 pipeline/watchlist.yaml；本页添加的词只在当前浏览器高亮。家具线当前优先寝具、床垫、渠道、法规与市场数据。",
    boardgame: "全局关注词来自仓库 pipeline/watchlist.yaml；本页添加的词只在当前浏览器高亮。桌游线当前覆盖行业媒体、众筹与评测。",
  };

  const root = document.getElementById("app");
  const state = {
    bundle: null,
    issue: null,
    pending: false,
    board: loadString("daily-info:board:v1", "ai"),
    filter: "all",
    search: "",
    expanded: new Set(),
    bookmarks: loadSet("daily-info:bookmarks:v1"),
    read: loadSet("daily-info:read:v1"),
    localWatch: loadLocalWatch(),
    gtmTab: { furniture: "decision", boardgame: "decision" },
    gtmExpanded: { furniture: false, boardgame: false },
    rankingTab: "total_amount",
    loading: false,
    notice: "",
    error: "",
    publishTimer: null,
  };

  if (!BOARDS.some((board) => board.key === state.board)) {
    state.board = "ai";
  }

  function loadString(key, fallback) {
    try {
      return localStorage.getItem(key) || fallback;
    } catch (_error) {
      return fallback;
    }
  }

  function loadSet(key) {
    try {
      const value = JSON.parse(localStorage.getItem(key) || "[]");
      return new Set(Array.isArray(value) ? value : []);
    } catch (_error) {
      return new Set();
    }
  }

  function saveSet(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(Array.from(value)));
    } catch (_error) {
      // Storage can be disabled in private browsing; the page remains usable.
    }
  }

  function loadLocalWatch() {
    try {
      const value = JSON.parse(localStorage.getItem("daily-info:local-watch:v1") || "{}");
      return value && typeof value === "object" ? value : {};
    } catch (_error) {
      return {};
    }
  }

  function saveLocalWatch() {
    try {
      localStorage.setItem("daily-info:local-watch:v1", JSON.stringify(state.localWatch));
    } catch (_error) {
      // Ignore storage errors.
    }
  }

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeUrl(value) {
    try {
      const url = new URL(String(value || ""));
      return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : "";
    } catch (_error) {
      return "";
    }
  }

  function formatDateTime(value, options = {}) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "时间未知";
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      year: options.year ? "numeric" : undefined,
      month: options.month === "long" ? "long" : "2-digit",
      day: "2-digit",
      hour: options.time === false ? undefined : "2-digit",
      minute: options.time === false ? undefined : "2-digit",
      hour12: false,
    }).format(date);
  }

  function formatMonthDay(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      month: "numeric",
      day: "numeric",
    }).formatToParts(date);
    const month = parts.find((part) => part.type === "month")?.value || "";
    const day = parts.find((part) => part.type === "day")?.value || "";
    return `${month}月${day}日`;
  }

  function dateKey(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(date);
  }

  function friendlyDate(key) {
    const today = dateKey(new Date());
    const yesterday = dateKey(new Date(Date.now() - 86400000));
    if (key === today) return "今天";
    if (key === yesterday) return "昨天";
    const [, month, day] = key.split("-");
    return `${Number(month)}月${Number(day)}日`;
  }

  function formatAge(hours) {
    if (hours === null || hours === undefined || Number.isNaN(Number(hours))) return "无数据";
    const value = Number(hours);
    if (value < 1) return `${Math.max(1, Math.round(value * 60))} 分钟`;
    if (value < 48) return `${value.toFixed(1)} 小时`;
    return `${(value / 24).toFixed(1)} 天`;
  }

  function boardLabel(key) {
    return BOARDS.find((board) => board.key === key)?.label || key;
  }

  function activeBoard() {
    return state.issue.boards[state.board] || { items: [], conclusions: [], quality: {}, label: boardLabel(state.board) };
  }

  function itemText(item, localTerms = []) {
    return [
      item.title,
      item.titleZh,
      item.summary,
      item.summaryZh,
      item.details,
      item.sourceName,
      item.categoryLabel,
      ...(item.watchHits || []),
      ...localTerms,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
  }

  function localTermsFor(board) {
    const value = state.localWatch[board];
    return Array.isArray(value) ? value : [];
  }

  function allWatchTermsFor(board, item) {
    const local = localTermsFor(board);
    const haystack = itemText(item).toLowerCase();
    return local.filter((term) => term && haystack.includes(term.toLowerCase()));
  }

  function pickIssue(bundle) {
    const publishAt = Date.parse(bundle.publishAt || bundle.issue?.publishAt || "");
    if (!Number.isNaN(publishAt) && publishAt > Date.now() && bundle.previous) {
      return { issue: bundle.previous, pending: true, publishAt };
    }
    return { issue: bundle.issue, pending: false, publishAt };
  }

  async function loadData() {
    state.loading = true;
    state.error = "";
    if (state.issue) render();
    try {
      const response = await fetch(`data/current.json?ts=${Date.now()}`, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const bundle = await response.json();
      const picked = pickIssue(bundle);
      if (!picked.issue || !picked.issue.boards) throw new Error("数据格式无效");
      state.bundle = bundle;
      state.issue = picked.issue;
      state.pending = picked.pending;
      state.loading = false;
      render();
      if (picked.pending && picked.publishAt) {
        clearTimeout(state.publishTimer);
        const wait = Math.max(1000, picked.publishAt - Date.now() + 1200);
        if (wait < 2147483000) {
          state.publishTimer = setTimeout(() => loadData(), wait);
        }
      }
    } catch (error) {
      state.loading = false;
      state.error = error instanceof Error ? error.message : String(error);
      renderError();
    }
  }

  function renderError() {
    root.innerHTML = `
      <div class="page-shell">
        <section class="summary-card">
          <h2>每日资讯暂时无法载入</h2>
          <p class="empty-summary">读取 <code>docs/data/current.json</code> 失败：${esc(state.error)}</p>
          <div class="card-actions">
            <a class="source-link" href="${REPO_URL}">打开 GitHub 仓库 ↗</a>
            <button class="text-button" type="button" data-action="reload-page">重新载入</button>
          </div>
        </section>
      </div>`;
  }

  function render() {
    if (!state.issue) return;
    const board = activeBoard();
    const unreadCount = board.items.filter((item) => !state.read.has(item.id)).length;
    const publishAt = state.issue.publishAt || state.bundle.publishAt;
    const scheduledAt = state.bundle.publishAt;
    let statusText = `上次更新 · ${formatDateTime(publishAt, { year: true })}（北京时间） · 第 ${state.issue.issueId} 期`;
    let statusClass = "status-line";
    if (state.pending) {
      statusText = `新一期将在 ${formatDateTime(scheduledAt)} 发布，当前继续展示上一期；上次发布 · ${formatDateTime(
        publishAt,
        { year: true },
      )}`;
      statusClass += " scheduled";
    } else if (state.notice) {
      statusText = state.notice;
      statusClass += " scheduled";
    } else if ((state.issue.meta?.warnings || []).length > 0) {
      statusText += ` · ${state.issue.meta.warnings.join(" ")}`;
      statusClass += " alert";
    }

    root.innerHTML = `
      <header class="site-header">
        <div class="site-header-inner">
          <div class="brand-mark" aria-hidden="true">DI</div>
          <div class="brand-copy">
            <h1>每日资讯</h1>
            <p>GitHub Pages · 每周二 / 周五 06:00（北京时间）</p>
          </div>
          <div class="header-links">
            <a class="header-link git" href="${REPO_URL}" target="_blank" rel="noreferrer">GitHub 仓库 ↗</a>
            <a class="header-link" href="${ACTIONS_URL}" target="_blank" rel="noreferrer">更新日志 ↗</a>
          </div>
        </div>
      </header>
      <main class="page-shell">
        <div class="topline">
          <p class="status-pill">${esc(formatMonthDay(publishAt))} · ${unreadCount} 条未读</p>
          <button class="refresh-button" type="button" data-action="refresh" ${
            state.loading ? "disabled" : ""
          }>${state.loading ? "读取中…" : "↻ 刷新全部"}</button>
        </div>
        <p class="${statusClass}" role="alert">${esc(statusText)}</p>
        ${renderBoardTabs()}
        ${renderSummary(board)}
        ${renderAudit(board)}
        ${renderToolbar(board)}
        ${renderNewsGroups(board)}
        ${state.board === "ai" ? "" : renderGtm(board)}
        ${state.board === "ai" ? "" : renderRankings()}
        ${renderWatchlist()}
        ${renderPolicy()}
      </main>`;
  }

  function renderBoardTabs() {
    return `
      <nav class="board-tabs" aria-label="资讯板块">
        ${BOARDS.map((board) => {
          const data = state.issue.boards[board.key] || { items: [] };
          const unread = data.items.filter((item) => !state.read.has(item.id)).length;
          const active = state.board === board.key;
          return `<button type="button" class="board-tab ${active ? "active" : ""}" data-action="switch-board"
            data-board="${board.key}" aria-pressed="${active}" aria-label="板块：${board.label}">${board.label}<span class="count-badge">${unread}</span></button>`;
        }).join("")}
      </nav>`;
  }

  function renderSummary(board) {
    const conclusions = Array.isArray(board.conclusions) ? board.conclusions : [];
    if (conclusions.length === 0) {
      return `
        <section class="summary-card" aria-label="${esc(board.label)}今日结论">
          <h2>${esc(board.label)} · 今日结论<span class="summary-hint">上标为出处，点击跳转原文</span></h2>
          <p class="empty-summary">本期尚无可生成结论的条目；请查看下方来源状态或等待下一次更新。</p>
        </section>`;
    }
    const numbers = new Map();
    for (const conclusion of conclusions) {
      for (const citation of conclusion.citations || []) {
        if (citation.sourceUrl && !numbers.has(citation.sourceUrl)) {
          numbers.set(citation.sourceUrl, numbers.size + 1);
        }
      }
    }
    return `
      <section class="summary-card" aria-label="${esc(board.label)}今日结论">
        <h2>${esc(board.label)} · 今日结论<span class="summary-hint">上标为出处，点击跳转原文</span></h2>
        <ol class="summary-list">
          ${conclusions
            .map((conclusion, index) => {
              const cites = (conclusion.citations || [])
                .map((citation) => {
                  const url = safeUrl(citation.sourceUrl);
                  const number = numbers.get(citation.sourceUrl) || "?";
                  if (!url) return "";
                  return `<span class="citation-sup"><a href="${esc(url)}" target="_blank" rel="noreferrer"
                    title="${esc(citation.sourceName || "原始出处")}" aria-label="出处 ${number}：${esc(
                      citation.sourceName || "原始出处",
                    )}（新窗口打开）">[${number}]</a></span>`;
                })
                .join("");
              return `<li><span class="summary-index">${index + 1}</span><span class="summary-text">${esc(
                conclusion.text,
              )}${cites}</span></li>`;
            })
            .join("")}
        </ol>
      </section>`;
  }

  function renderAudit(board) {
    const quality = board.quality || {};
    const ok = quality.status === "ok";
    const statuses = (state.issue.meta?.sourceStatuses || []).filter((row) => row.board === state.board);
    const failed = statuses.filter((row) => !row.ok);
    return `
      <section class="audit-card" aria-label="覆盖率与稳定性自检">
        <div class="audit-head">
          <h3 class="audit-title">覆盖率与稳定性自检</h3>
          <span class="health-pill ${ok ? "ok" : "degraded"}">${ok ? "正常运行" : "降级保护"}</span>
          <span class="audit-time">数据截止 ${esc(formatDateTime(state.issue.cutoffAt || state.issue.generatedAt))}</span>
        </div>
        <div class="audit-grid">
          <span class="audit-chip">信源成功 <strong>${quality.sourcesFetched ?? 0}/${quality.sourcesTotal ?? 0}</strong></span>
          <span class="audit-chip">有效产出 <strong>${quality.sourcesWithItems ?? 0}/${quality.sourcesTotal ?? 0}</strong></span>
          <span class="audit-chip">平均抓取 <strong>${quality.averageFetchMs ?? 0} ms</strong></span>
          <span class="audit-chip">最新条目 <strong>${esc(formatAge(quality.newestItemAgeHours))}前</strong></span>
          <span class="audit-chip">24h 新增 <strong>${quality.freshWithin24h ?? 0}</strong></span>
          <span class="audit-chip">原始出处 <strong>${esc(quality.citationCoverage || "0/0")}</strong></span>
          <span class="audit-chip">图片地址 <strong>${esc(quality.imageUrlCoverage || "0/0")}</strong></span>
          <span class="audit-chip">中文标题 <strong>${esc(quality.chineseTitleCoverage || "0/0")}</strong></span>
          <span class="audit-chip">时效 SLA <strong>${quality.freshSlaHours ?? "—"} 小时</strong></span>
          <span class="audit-chip">失败源 <strong>${failed.length}</strong></span>
          ${
            quality.carriedForward
              ? `<span class="audit-chip">沿用上一期 <strong>${esc(
                  formatDateTime(quality.lastGoodGeneratedAt || state.issue.generatedAt),
                )}</strong></span>`
              : ""
          }
        </div>
        <details class="source-details">
          <summary>查看 ${statuses.length} 个信源状态</summary>
          <div class="source-table">
            ${statuses
              .map((row) => {
                const url = safeUrl(row.url);
                const stateLabel = row.ok ? "成功" : "失败";
                const stateClass = row.ok ? "ok" : "fail";
                return `<div class="source-row">
                  <span>${url ? `<a href="${esc(url)}" target="_blank" rel="noreferrer">${esc(row.name)} ↗</a>` : esc(row.name)}</span>
                  <span class="${stateClass}">${stateLabel}</span>
                  <span>${row.kept} 条</span>
                  <span class="source-latency">${row.durationMs} ms</span>
                  <span class="source-url" title="${esc(row.error || row.url)}">${esc(row.error || row.url)}</span>
                </div>`;
              })
              .join("")}
          </div>
        </details>
      </section>`;
  }

  function boardFilterCounts(board) {
    const counts = new Map();
    for (const item of board.items) {
      counts.set(item.category, (counts.get(item.category) || 0) + 1);
    }
    counts.set("all", board.items.length);
    counts.set("bookmarked", board.items.filter((item) => state.bookmarks.has(item.id)).length);
    return counts;
  }

  function renderToolbar(board) {
    const counts = boardFilterCounts(board);
    const boardMeta = BOARDS.find((entry) => entry.key === state.board);
    const filterKeys = [
      "all",
      ...boardMeta.filterOrder.filter((key) => counts.get(key) > 0),
      "bookmarked",
    ];
    if (state.filter !== "all" && !filterKeys.includes(state.filter)) {
      state.filter = "all";
    }
    return `
      <section class="toolbar" aria-label="筛选与搜索">
        <div class="filter-row">
          ${filterKeys
            .map((key) => {
              const label =
                key === "all" ? "全部" : key === "bookmarked" ? "收藏" : CATEGORY_LABELS[key] || key;
              const count = counts.get(key) || 0;
              const active = state.filter === key;
              return `<button type="button" class="filter-button ${active ? "active" : ""}" data-action="set-filter"
                data-filter="${esc(key)}" aria-pressed="${active}" aria-label="筛选：${esc(label)}">${esc(label)}${
                  key === "bookmarked" ? "" : `<span class="filter-count">${count}</span>`
                }</button>`;
            })
            .join("")}
        </div>
        <input id="search-input" class="search-input" type="search" aria-label="搜索资讯"
          value="${esc(state.search)}" placeholder="${esc(SEARCH_PLACEHOLDERS[state.board] || "搜索资讯")}" />
      </section>`;
  }

  function filteredItems(board) {
    return board.items.filter((item) => {
      if (state.filter === "bookmarked" && !state.bookmarks.has(item.id)) return false;
      if (state.filter !== "all" && state.filter !== "bookmarked" && item.category !== state.filter) return false;
      if (!state.search.trim()) return true;
      return itemText(item, localTermsFor(state.board)).includes(state.search.trim().toLowerCase());
    });
  }

  function renderNewsGroups(board) {
    const items = filteredItems(board).sort(
      (left, right) => Date.parse(right.publishedAt) - Date.parse(left.publishedAt),
    );
    if (items.length === 0) {
      return `
        <div class="empty-panel">
          ${state.search ? "没有匹配当前搜索的资讯。" : "当前筛选下暂无资讯。可以切换筛选、清空搜索或刷新页面。"}
        </div>`;
    }
    const groups = new Map();
    for (const item of items) {
      const key = dateKey(item.publishedAt) || "unknown";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    return Array.from(groups.entries())
      .map(
        ([key, groupItems]) => `
          <section class="date-section" aria-label="${esc(key)} 的资讯">
            <h2 class="date-heading">${esc(friendlyDate(key))}
              <span class="date-count">${groupItems.length} 条</span>
              <span class="date-rule" aria-hidden="true"></span>
            </h2>
            <div class="card-list">
              ${groupItems.map((item) => renderCard(item)).join("")}
            </div>
          </section>`,
      )
      .join("");
  }

  function renderCard(item) {
    const title = item.titleZh || item.title;
    const summary = item.summaryZh || item.summary || "点击原始来源查看完整内容。";
    const imageUrl = safeUrl(item.imageUrl);
    const sourceUrl = safeUrl(item.sourceUrl);
    const read = state.read.has(item.id);
    const bookmarked = state.bookmarks.has(item.id);
    const expanded = state.expanded.has(item.id);
    const localHits = allWatchTermsFor(state.board, item);
    const watchHits = Array.from(new Set([...(item.watchHits || []), ...localHits]));
    const citations = Array.isArray(item.citations) ? item.citations : [];
    const extraSources = Math.max(0, citations.length - 1);
    const category = item.category || "market";
    const tier = item.sourceTier || "";
    const scopeLabel =
      item.scope === "uk" && state.board === "furniture"
        ? "英国/欧洲口径"
        : item.scopeLabel || SCOPE_LABELS[item.scope] || "";
    const watchClass = watchHits.length > 0 ? "watch-hit" : "";
    return `
      <article class="news-card ${read ? "is-read" : ""} ${watchClass}" data-item-id="${esc(item.id)}">
        <div class="card-meta">
          <span class="chip category-${esc(category)}">${esc(item.categoryLabel || CATEGORY_LABELS[category] || category)}</span>
          <span class="font-medium">${esc(item.sourceName)}</span>
          ${item.importance === "must" ? '<span class="chip must-pill">必看</span>' : ""}
          ${tier ? `<span class="chip tier-${esc(tier)}" title="信源层级">${esc(
            item.sourceTierLabel || TIER_LABELS[tier] || tier,
          )}</span>` : ""}
          ${scopeLabel ? `<span class="chip scope-chip">${esc(scopeLabel)}</span>` : ""}
          ${watchHits.length > 0 ? `<span class="chip watch-pill">★ ${esc(watchHits.slice(0, 2).join(" / "))}</span>` : ""}
          ${read ? "" : '<span class="unread-dot" aria-label="未读"></span>'}
        </div>
        <div class="card-main">
          <div>
            <h3 class="card-title">${esc(title)}</h3>
            ${item.titleZh && item.titleZh !== item.title ? `<p class="card-summary">${esc(item.title)}</p>` : ""}
            <p class="card-summary">${esc(summary)}</p>
          </div>
          ${
            imageUrl
              ? `<div class="thumb-box" aria-hidden="true"><span>${esc(
                  (item.sourceName || title || "图").trim().charAt(0).toUpperCase() || "图",
                )}</span><img class="card-thumb" src="${esc(imageUrl)}" alt="${esc(title)} 配图" loading="lazy"
                  referrerpolicy="no-referrer" onerror="this.style.display='none'" /></div>`
              : ""
          }
        </div>
        ${
          expanded
            ? `<div class="card-detail">
                <div>${esc(item.details || summary)}</div>
                <div class="detail-kv">
                  <strong>发布时间</strong><span>${esc(formatDateTime(item.publishedAt, { year: true }))}</span>
                  <strong>来源层级</strong><span>${esc(item.sourceTierLabel || TIER_LABELS[tier] || tier)}</span>
                  <strong>来源性质</strong><span>${esc(SOURCE_TYPE_LABELS[item.sourceType] || item.sourceType)}</span>
                  <strong>地域口径</strong><span>${esc(scopeLabel)}</span>
                  <strong>抓取时间</strong><span>${esc(formatDateTime(item.fetchedAt, { year: true }))}</span>
                </div>
                ${
                  citations.length > 1
                    ? `<div class="detail-links">${citations
                        .map((citation) => {
                          const url = safeUrl(citation.sourceUrl);
                          return url
                            ? `<a class="detail-link" href="${esc(url)}" target="_blank" rel="noreferrer">${esc(
                                citation.sourceName,
                              )} ↗</a>`
                            : "";
                        })
                        .join("")}</div>`
                    : ""
                }
              </div>`
            : ""
        }
        <div class="card-actions">
          ${
            sourceUrl
              ? `<a class="source-link" href="${esc(sourceUrl)}" target="_blank" rel="noreferrer"
                  aria-label="查看来源：${esc(item.sourceName)}">${esc(item.sourceName)} ↗</a>`
              : ""
          }
          ${extraSources > 0 ? `<span class="source-more">+${extraSources} 个同题来源</span>` : ""}
          <button type="button" class="text-button" data-action="toggle-details" data-id="${esc(item.id)}"
            aria-expanded="${expanded}">${expanded ? "收起" : "详情"}</button>
          <button type="button" class="text-button ${bookmarked ? "bookmarked" : ""}" data-action="toggle-bookmark"
            data-id="${esc(item.id)}" aria-pressed="${bookmarked}">${bookmarked ? "★ 已收藏" : "☆ 收藏"}</button>
          <button type="button" class="text-button" data-action="toggle-read" data-id="${esc(item.id)}">
            ${read ? "标为未读" : "标为已读"}</button>
        </div>
      </article>`;
  }

  function gtmTabsFor(board) {
    const isFurniture = board === "furniture";
    return [
      { key: "decision", label: "决策清单", section: "decision" },
      { key: "demand", label: "需求信号", section: "demand" },
      { key: "competitor", label: "竞品动作", section: "competitor" },
      { key: "channel", label: "渠道与供给", section: "channel" },
      { key: "brands", label: isFurniture ? "家具/床垫TOP10" : "圈子/作者TOP10", section: "brands" },
    ];
  }

  function renderGtm(board) {
    const gtm = state.issue.gtm?.[state.board];
    if (!gtm) return "";
    const tabs = gtmTabsFor(state.board);
    const tabKey = tabs.some((tab) => tab.key === state.gtmTab[state.board])
      ? state.gtmTab[state.board]
      : "decision";
    const tab = tabs.find((entry) => entry.key === tabKey) || tabs[0];
    const allRows = Array.isArray(gtm.rows) ? gtm.rows : [];
    const rows = allRows
      .filter((row) => row.section === tab.section)
      .sort((left, right) => {
        const order = { high: 0, medium: 1, low: 2 };
        return (order[left.impact] ?? 9) - (order[right.impact] ?? 9);
      });
    const expanded = Boolean(state.gtmExpanded[state.board]);
    const visibleRows = expanded ? rows : rows.slice(0, 6);
    const summary = gtm.summaries?.[tab.section];
    const citationHtml = summary
      ? renderInlineCitations(summary)
      : "";
    return `
      <section class="gtm-section" aria-label="GTM看板">
        <h2 class="section-title">GTM 看板<span class="section-badge">自动初筛</span></h2>
        <p class="section-note">${esc(gtm.note || "基于公开资讯的自动初筛。")}</p>
        <div class="tab-strip" role="tablist" aria-label="GTM看板切换">
          ${tabs
            .map((entry) => {
              const count = allRows.filter((row) => row.section === entry.section).length;
              const active = entry.key === tabKey;
              return `<button type="button" role="tab" class="small-tab ${active ? "active" : ""}"
                aria-selected="${active}" data-action="set-gtm-tab" data-tab="${entry.key}">${entry.label}${
                  count ? `<span class="tab-count">${count}</span>` : ""
                }</button>`;
            })
            .join("")}
        </div>
        ${
          summary
            ? `<div class="gtm-summary"><span class="gtm-summary-label">本层结论 · 自动初筛</span>${esc(
                summary.text,
              )}${citationHtml}</div>`
            : ""
        }
        ${
          rows.length === 0
            ? `<div class="empty-panel">${
                tab.section === "brands"
                  ? "TOP10 名单需要长期稳定的可核验名单与多源证据。当前不以不完整数据编造名次，接口与页面已预留。"
                  : "当前没有归入这一层的公开资讯线索。"
              }</div>`
            : `<ol class="gtm-list">
                ${visibleRows
                  .map(
                    (row) => `
                      <li class="gtm-row">
                        <span class="rank-number">${esc(GTM_KIND_LABELS[row.kind] || "线索")}</span>
                        <div class="gtm-body">
                          <div class="gtm-meta">
                            <span class="chip">${esc(GTM_KIND_LABELS[row.kind] || row.kind)}</span>
                            ${
                              row.sourceTier
                                ? `<span class="chip tier-${esc(row.sourceTier)}">${esc(
                                    TIER_LABELS[row.sourceTier] || row.sourceTier,
                                  )}</span>`
                                : ""
                            }
                            <span class="chip impact-${esc(row.impact)}">${esc(
                              IMPACT_LABELS[row.impact] || row.impact,
                            )}</span>
                          </div>
                          <h3 class="gtm-name">${esc(row.name)}</h3>
                          <p class="gtm-conclusion">${esc(row.conclusion)}</p>
                          ${row.action ? `<p class="gtm-action">建议动作：${esc(row.action)}</p>` : ""}
                          <p class="gtm-basis">依据：${esc(row.basis)}</p>
                          ${
                            safeUrl(row.sourceUrl)
                              ? `<a class="source-link" href="${esc(safeUrl(row.sourceUrl))}" target="_blank" rel="noreferrer">${esc(
                                  row.sourceName,
                                )} ↗</a>`
                              : ""
                          }
                        </div>
                      </li>`,
                  )
                  .join("")}
              </ol>
              ${
                rows.length > 6
                  ? `<button type="button" class="expand-button" data-action="toggle-gtm-expand">${
                      expanded ? "收起，只看前 6 条" : `展开全部 ${rows.length} 条`
                    }</button>`
                  : ""
              }`}
      </section>`;
  }

  function renderInlineCitations(conclusion) {
    const numbers = new Map();
    for (const citation of conclusion.citations || []) {
      if (citation.sourceUrl && !numbers.has(citation.sourceUrl)) {
        numbers.set(citation.sourceUrl, numbers.size + 1);
      }
    }
    return (conclusion.citations || [])
      .map((citation) => {
        const url = safeUrl(citation.sourceUrl);
        if (!url) return "";
        const number = numbers.get(citation.sourceUrl) || "?";
        return `<span class="citation-sup"><a href="${esc(url)}" target="_blank" rel="noreferrer"
          title="${esc(citation.sourceName || "原始出处")}">[${number}]</a></span>`;
      })
      .join("");
  }

  function renderRankings() {
    const ranking = state.issue.rankings?.[state.board];
    if (!ranking) return "";
    const label = state.board === "furniture" ? "家具" : "桌游";
    const rows = Array.isArray(ranking.rows) ? ranking.rows : [];
    const visible = rows.filter((row) => row.listKind === state.rankingTab).sort((a, b) => a.rank - b.rank);
    return `
      <section class="ranking-section" aria-label="${label}单品热销榜">
        <h2 class="section-title">单品热销榜 TOP20<span class="section-badge">数据口径校验中</span></h2>
        <p class="section-note">原页面采用“汇编估算榜”。本站在没有稳定、可复核的销量/GMV 公共口径前不编造名次，先保留四张榜单结构。</p>
        <div class="tab-strip" role="tablist" aria-label="热销榜切换">
          ${RANKING_TABS.map(
            (tab) =>
              `<button type="button" role="tab" class="small-tab ${
                state.rankingTab === tab.key ? "active" : ""
              }" aria-selected="${state.rankingTab === tab.key}" data-action="set-ranking-tab"
                data-tab="${tab.key}">${tab.label}</button>`,
          ).join("")}
        </div>
        ${
          visible.length === 0
            ? `<div class="empty-panel">${esc(ranking.note || "当前暂无可验证榜单数据。")}</div>`
            : `<ol class="ranking-list">${visible
                .slice(0, 10)
                .map(
                  (row) => `<li class="ranking-row">
                    <span class="rank-number ${row.rank <= 3 ? "top" : ""}">${row.rank}</span>
                    <div class="gtm-body">
                      <h3 class="gtm-name">${esc(row.brand)} · ${esc(row.productName)}</h3>
                      <p class="gtm-conclusion">${esc(row.basis)}</p>
                      <a class="source-link" href="${esc(safeUrl(row.sourceUrl))}" target="_blank" rel="noreferrer">${esc(
                        row.sourceName,
                      )} ↗</a>
                    </div>
                  </li>`,
                )
                .join("")}</ol>`
        }
      </section>`;
  }

  function renderWatchlist() {
    const globalTerms = state.issue.watchlist?.[state.board] || [];
    const localTerms = localTermsFor(state.board);
    const chips = [
      ...globalTerms.map(
        (term) => `<span class="watch-chip">${esc(term)}<span title="全局关注词">· 全局</span></span>`,
      ),
      ...localTerms.map(
        (term) =>
          `<span class="watch-chip local">${esc(term)}<button type="button" class="watch-remove"
            data-action="remove-watch" data-term="${esc(term)}" aria-label="移除本地关注：${esc(term)}">×</button></span>`,
      ),
    ].join("");
    return `
      <section class="watch-section" aria-label="关注清单">
        <h2>关注清单</h2>
        <p class="watch-desc">${esc(WATCH_DESCRIPTIONS[state.board] || "")}</p>
        ${chips ? `<div class="watch-chips">${chips}</div>` : ""}
        <form class="watch-form" id="watch-form">
          <input class="watch-input" name="term" maxlength="40" required aria-label="新的关注词"
            placeholder="添加本地高亮词，如 OpenAI、床垫、Kickstarter" />
          <button class="watch-button" type="submit">添加关注</button>
        </form>
      </section>`;
  }

  function renderPolicy() {
    return `
      <p class="policy">
        每周二、周五 06:00（北京时间）自动更新三个板块：AI、家具与桌游。页面由 GitHub Pages 公开托管，
        定时抓取与数据生成由 GitHub Actions 执行；更新失败时继续展示上一期，不覆盖可用数据。
        单条资讯均保留原始出处链接；信源层级、地区口径和抓取时间可在“详情”中查看。
        当前摘要以 RSS/Atom 原始文本为基础；配置模型密钥后可选启用中文标题与中文摘要增强。
        价格为原文信息，不构成采购或投资建议；标为“自动初筛”的 GTM 线索需回到原始来源复核。
        榜单在缺少可靠销量口径时不生成，避免编造数据。
      </p>
      <p class="footer-meta">
        仓库：<a href="${REPO_URL}" target="_blank" rel="noreferrer">ChenJJ-DZL/daily-info</a> ·
        手动刷新入口：<a href="${ACTIONS_URL}" target="_blank" rel="noreferrer">GitHub Actions</a> ·
        页面版本：GitHub Pages 静态版
      </p>`;
  }

  function rerenderAndKeepFocus() {
    const value = state.search;
    render();
    requestAnimationFrame(() => {
      const input = document.getElementById("search-input");
      if (input) {
        input.focus();
        input.setSelectionRange(value.length, value.length);
      }
    });
  }

  root.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const action = button.getAttribute("data-action");
    if (action === "reload-page") {
      window.location.reload();
      return;
    }
    if (action === "refresh") {
      state.notice = "";
      loadData().then(() => {
        if (state.issue) {
          state.notice = "已重新读取 GitHub Pages 的最新已发布数据；后台抓取与下次定时发布由 GitHub Actions 执行。";
          render();
        }
      });
      return;
    }
    if (!state.issue) return;
    if (action === "switch-board") {
      state.board = button.getAttribute("data-board") || "ai";
      state.filter = "all";
      state.search = "";
      state.notice = "";
      try {
        localStorage.setItem("daily-info:board:v1", state.board);
      } catch (_error) {
        // Ignore storage errors.
      }
      render();
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (action === "set-filter") {
      state.filter = button.getAttribute("data-filter") || "all";
      render();
      return;
    }
    if (action === "toggle-details") {
      const id = button.getAttribute("data-id");
      if (state.expanded.has(id)) state.expanded.delete(id);
      else state.expanded.add(id);
      render();
      return;
    }
    if (action === "toggle-bookmark") {
      const id = button.getAttribute("data-id");
      if (state.bookmarks.has(id)) state.bookmarks.delete(id);
      else state.bookmarks.add(id);
      saveSet("daily-info:bookmarks:v1", state.bookmarks);
      render();
      return;
    }
    if (action === "toggle-read") {
      const id = button.getAttribute("data-id");
      if (state.read.has(id)) state.read.delete(id);
      else state.read.add(id);
      saveSet("daily-info:read:v1", state.read);
      render();
      return;
    }
    if (action === "set-gtm-tab") {
      state.gtmTab[state.board] = button.getAttribute("data-tab") || "decision";
      state.gtmExpanded[state.board] = false;
      render();
      return;
    }
    if (action === "toggle-gtm-expand") {
      state.gtmExpanded[state.board] = !state.gtmExpanded[state.board];
      render();
      return;
    }
    if (action === "set-ranking-tab") {
      state.rankingTab = button.getAttribute("data-tab") || "total_amount";
      render();
      return;
    }
    if (action === "remove-watch") {
      const term = button.getAttribute("data-term") || "";
      const terms = localTermsFor(state.board).filter((value) => value !== term);
      state.localWatch[state.board] = terms;
      saveLocalWatch();
      render();
    }
  });

  root.addEventListener("input", (event) => {
    if (event.target && event.target.id === "search-input") {
      state.search = event.target.value;
      rerenderAndKeepFocus();
    }
  });

  root.addEventListener("submit", (event) => {
    if (!event.target || event.target.id !== "watch-form") return;
    event.preventDefault();
    const form = event.target;
    const input = form.querySelector('input[name="term"]');
    const term = (input?.value || "").trim();
    if (!term || !state.issue) return;
    const current = localTermsFor(state.board);
    if (!current.includes(term)) {
      state.localWatch[state.board] = [...current, term];
      saveLocalWatch();
    }
    render();
  });

  render();
  loadData();
})();
