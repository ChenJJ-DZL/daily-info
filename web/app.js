(() => {
  const PAGE_SIZE = 30;
  const LOCAL_READ_KEY = "daily_news_read_ids_v1";
  const LOCAL_BOOKMARK_KEY = "daily_news_bookmarks_v1";
  const LOCAL_WATCH_KEY = "daily_news_local_watch_v1";

  const state = {
    dates: [],
    currentDate: null,
    digest: null,
    rankings: {},
    gtm: {},
    audit: {},
    categoriesMeta: [],
    activeCategory: "boardgame",
    readIds: new Set(),
    bookmarkIds: new Set(),
    localWatch: {},
    feedFilter: "unread",
    topicFilter: "all",
    searchQuery: "",
    visibleLimit: PAGE_SIZE,
    citationsCollapsed: true,
    gtmExpanded: false,
    gtmTab: { furniture: "decision", boardgame: "decision" },
    expandedBoardKeys: new Set(),
    expandedRetailKeys: new Set(),
    isRefreshing: false,
    findOpen: false,
    findQuery: "",
    findMatches: [],
    findActiveIdx: -1,
    activeBoardIdx: 0,
    rankingScope: "global",
    healthSummary: null,
    healthDrawerOpen: false,
  };

  const els = {
    prevDateBtn: document.getElementById("prevDateBtn"),
    nextDateBtn: document.getElementById("nextDateBtn"),
    datePillBtn: document.getElementById("datePillBtn"),
    dateUnreadText: document.getElementById("dateUnreadText"),
    dateDropdown: document.getElementById("dateDropdown"),
    updatedMeta: document.getElementById("updatedMeta"),
    healthPillBtn: document.getElementById("healthPillBtn"),
    healthDrawer: document.getElementById("healthDrawer"),
    healthDrawerSummary: document.getElementById("healthDrawerSummary"),
    healthAuditGrid: document.getElementById("healthAuditGrid"),
    healthTableBody: document.getElementById("healthTableBody"),
    closeHealthBtn: document.getElementById("closeHealthBtn"),
    gtmSection: document.getElementById("gtmSection"),
    toggleGtmBtn: document.getElementById("toggleGtmBtn"),
    gtmLayerTabs: document.getElementById("gtmLayerTabs"),
    gtmBody: document.getElementById("gtmBody"),
    refreshAllBtn: document.getElementById("refreshAllBtn"),
    refreshBtnText: document.getElementById("refreshBtnText"),
    tabsSentinel: document.getElementById("tabsSentinel"),
    tabsBar: document.getElementById("tabsBar"),
    conclusionHeading: document.getElementById("conclusionHeading"),
    degradedBanner: document.getElementById("degradedBanner"),
    conclusionList: document.getElementById("conclusionList"),
    citationsCount: document.getElementById("citationsCount"),
    toggleCitationsBtn: document.getElementById("toggleCitationsBtn"),
    citationsList: document.getElementById("citationsList"),
    rankingsSection: document.getElementById("rankingsSection"),
    rankingsHeading: document.getElementById("rankingsHeading"),
    rankingsJumpPills: document.getElementById("rankingsJumpPills"),
    rankingsPrevBtn: document.getElementById("rankingsPrevBtn"),
    rankingsNextBtn: document.getElementById("rankingsNextBtn"),
    rankingsMetaBar: document.getElementById("rankingsMetaBar"),
    rankingsScopePills: document.getElementById("rankingsScopePills"),
    rankingsSourceNote: document.getElementById("rankingsSourceNote"),
    rankingsTrack: document.getElementById("rankingsTrack"),
    retailTrendsWrap: document.getElementById("retailTrendsWrap"),
    retailTrendsGrid: document.getElementById("retailTrendsGrid"),
    feedHeading: document.getElementById("feedHeading"),
    feedVisibleCount: document.getElementById("feedVisibleCount"),
    filterUnreadCount: document.getElementById("filterUnreadCount"),
    filterAllCount: document.getElementById("filterAllCount"),
    filterReadCount: document.getElementById("filterReadCount"),
    filterBookmarkedCount: document.getElementById("filterBookmarkedCount"),
    feedTopicPills: document.getElementById("feedTopicPills"),
    localWatchInput: document.getElementById("localWatchInput"),
    localWatchChips: document.getElementById("localWatchChips"),
    markAllReadBtn: document.getElementById("markAllReadBtn"),
    feedSearchInput: document.getElementById("feedSearchInput"),
    feedList: document.getElementById("feedList"),
    loadMoreWrap: document.getElementById("loadMoreWrap"),
    loadMoreBtn: document.getElementById("loadMoreBtn"),
    pageFindPanel: document.getElementById("pageFindPanel"),
    pageFindInput: document.getElementById("pageFindInput"),
    pageFindCounter: document.getElementById("pageFindCounter"),
    pageFindPrevBtn: document.getElementById("pageFindPrevBtn"),
    pageFindNextBtn: document.getElementById("pageFindNextBtn"),
    pageFindCloseBtn: document.getElementById("pageFindCloseBtn"),
    pageFindTriggerBtn: document.getElementById("pageFindTriggerBtn"),
    backToTopBtn: document.getElementById("backToTopBtn"),
    citeTooltip: document.getElementById("citeTooltip"),
    toast: document.getElementById("toast"),
  };

  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => els.toast.classList.add("hidden"), 2600);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatBilingualName(name, nameZh) {
    const original = String(name ?? "").trim();
    const zh = String(nameZh ?? "").trim();
    if (!zh) return original;
    if (!original) return zh;
    const zhLower = zh.toLowerCase();
    if (zhLower.includes(original.toLowerCase())) return zh;
    const firstToken = original.split(/[\s:：\-–|,，/（(]+/).filter(Boolean)[0] || "";
    if (firstToken.length >= 3 && zhLower.includes(firstToken.toLowerCase())) return zh;
    return `${zh}（${original}）`;
  }

  function formatMonthDay(dateStr) {
    if (!dateStr || !/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return dateStr || "--";
    const [, m, d] = dateStr.split("-");
    return `${Number(m)}月${Number(d)}日`;
  }

  function formatItemTime(isoStr) {
    if (!isoStr) return "近期";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    const m = dt.getMonth() + 1;
    const d = dt.getDate();
    const hh = String(dt.getHours()).padStart(2, "0");
    const mm = String(dt.getMinutes()).padStart(2, "0");
    return `${m}月${d}日 ${hh}:${mm}`;
  }

  function formatMetricValue(val, metric) {
    const num = Number(val || 0);
    if (!num) return "--";
    if (metric === "revenue") {
      if (num >= 1e8) return `¥${(num / 1e8).toFixed(2)}亿`;
      if (num >= 1e4) return `¥${(num / 1e4).toFixed(1)}万`;
      return `¥${Math.round(num).toLocaleString("zh-CN")}`;
    }
    if (num >= 1e4) return `${(num / 1e4).toFixed(1)}万`;
    return Math.round(num).toLocaleString("zh-CN");
  }

  function formatOrigCurrency(val, currency) {
    const num = Number(val || 0);
    const cur = String(currency || "").toUpperCase();
    if (!num || !cur || cur === "CNY" || cur === "RMB") return "";
    const symMap = { USD: "$", EUR: "€", GBP: "£", CAD: "CA$", AUD: "A$", JPY: "JP¥", TWD: "NT$", HKD: "HK$" };
    const sym = symMap[cur] || `${cur} `;
    if (num >= 1e4) return `${sym}${(num / 1e4).toFixed(1)}万`;
    return `${sym}${Math.round(num).toLocaleString("en-US")}`;
  }

  function getCategoryData(catId) {
    if (!state.digest || !state.digest.categories) return null;
    return state.digest.categories[catId] || null;
  }

  function getUnreadCount(catId) {
    const cat = getCategoryData(catId);
    if (!cat || !Array.isArray(cat.items)) return 0;
    return cat.items.filter((item) => !state.readIds.has(item.id)).length;
  }

  function loadLocalReadFallback() {
    try {
      const saved = JSON.parse(localStorage.getItem(LOCAL_READ_KEY) || "[]");
      if (Array.isArray(saved)) {
        saved.forEach((id) => state.readIds.add(id));
      }
    } catch {
      // ignore storage errors
    }
  }

  function persistLocalReadFallback() {
    try {
      localStorage.setItem(LOCAL_READ_KEY, JSON.stringify([...state.readIds]));
    } catch {
      // ignore storage errors
    }
  }

  function loadBookmarksAndWatch() {
    try {
      const bm = JSON.parse(localStorage.getItem(LOCAL_BOOKMARK_KEY) || "[]");
      if (Array.isArray(bm)) state.bookmarkIds = new Set(bm);
      const lw = JSON.parse(localStorage.getItem(LOCAL_WATCH_KEY) || "{}");
      if (lw && typeof lw === "object") state.localWatch = lw;
    } catch {
      // ignore storage errors
    }
  }

  function persistBookmarks() {
    try {
      localStorage.setItem(LOCAL_BOOKMARK_KEY, JSON.stringify([...state.bookmarkIds]));
    } catch {
      // ignore
    }
  }

  function persistLocalWatch() {
    try {
      localStorage.setItem(LOCAL_WATCH_KEY, JSON.stringify(state.localWatch));
    } catch {
      // ignore
    }
  }

  async function apiGetDigest(dateStr) {
    const qs = dateStr ? `?date=${encodeURIComponent(dateStr)}` : "";
    const resp = await fetch(`/api/digest${qs}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return resp.json();
  }

  async function setItemsReadState(itemIds, read) {
    itemIds.forEach((id) => {
      if (read) state.readIds.add(id);
      else state.readIds.delete(id);
    });
    persistLocalReadFallback();
    renderAll();

    try {
      const resp = await fetch("/api/read-state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_ids: itemIds, read }),
      });
      if (resp.ok) {
        const data = await resp.json();
        if (Array.isArray(data.read_ids)) {
          state.readIds = new Set(data.read_ids);
          persistLocalReadFallback();
          renderAll();
        }
      }
    } catch {
      // offline fallback already persisted in localStorage
    }
  }

  function renderHeader() {
    const dateLabel = formatMonthDay(state.currentDate);
    const activeUnread = getUnreadCount(state.activeCategory);
    els.dateUnreadText.textContent = `${dateLabel} · ${activeUnread} 条未读`;

    const updated = state.digest?.display_updated_at || "--";
    els.updatedMeta.textContent = `已更新 · ${updated}`;

    const idx = state.dates.indexOf(state.currentDate);
    els.prevDateBtn.disabled = idx === -1 || idx >= state.dates.length - 1;
    els.nextDateBtn.disabled = idx <= 0;

    els.dateDropdown.innerHTML = state.dates
      .map((d) => {
        const activeCls = d === state.currentDate ? "active" : "";
        return `<button type="button" class="date-option ${activeCls}" data-date="${escapeHtml(d)}">
          <span>${escapeHtml(d)}</span>
          <span>${escapeHtml(formatMonthDay(d))}</span>
        </button>`;
      })
      .join("");
    renderHealth();
  }

  function renderHealth() {
    const hs = state.healthSummary;
    if (!hs || !Array.isArray(hs.sources)) {
      els.healthPillBtn.classList.add("hidden");
      els.healthDrawer.classList.add("hidden");
      els.degradedBanner.classList.add("hidden");
      return;
    }
    const totalActive = Number(hs.total_active || 0);
    const totalOk = Number(hs.total_ok || 0);
    const totalIssues = Number(hs.total_issues || 0);
    els.healthPillBtn.classList.remove("hidden", "ok", "warn", "degraded");
    if (totalIssues === 0) {
      els.healthPillBtn.classList.add("ok");
      els.healthPillBtn.textContent = `信源 ${totalOk}/${totalActive} 正常`;
    } else {
      const hasDegraded = Object.values(hs.categories || {}).some((c) => c.status === "degraded" || c.carried_forward);
      els.healthPillBtn.classList.add(hasDegraded ? "degraded" : "warn");
      els.healthPillBtn.textContent = `信源 ${totalOk}/${totalActive} · ${totalIssues} 异常/熔断`;
    }
    els.healthPillBtn.setAttribute("aria-expanded", String(state.healthDrawerOpen));
    els.healthDrawer.classList.toggle("hidden", !state.healthDrawerOpen);
    els.healthDrawerSummary.textContent = `正常 ${totalOk} / 启用 ${totalActive}${totalIssues ? ` · 异常 ${totalIssues}` : ""}`;

    if (state.healthDrawerOpen) {
      const catAudit = state.audit?.[state.activeCategory];
      if (catAudit && els.healthAuditGrid) {
        const ageText = catAudit.newest_age_hours != null ? `${catAudit.newest_age_hours} 小时前` : "--";
        els.healthAuditGrid.innerHTML = [
          `<span class="audit-chip">本板块条目 <strong>${catAudit.total_items}</strong></span>`,
          `<span class="audit-chip">24h 新增 <strong>${catAudit.fresh_24h}</strong></span>`,
          `<span class="audit-chip">最新条目 <strong>${escapeHtml(ageText)}</strong></span>`,
          `<span class="audit-chip">平均耗时 <strong>${catAudit.avg_latency_ms || 0} ms</strong></span>`,
          `<span class="audit-chip">中文标题 <strong>${escapeHtml(catAudit.chinese_title_cov || "--")}</strong></span>`,
          `<span class="audit-chip">双语覆盖 <strong>${escapeHtml(catAudit.bilingual_cov || "--")}</strong></span>`,
          `<span class="audit-chip">出处覆盖 <strong>${escapeHtml(catAudit.citation_cov || "--")}</strong></span>`,
        ].join("");
        els.healthAuditGrid.classList.remove("hidden");
      } else if (els.healthAuditGrid) {
        els.healthAuditGrid.classList.add("hidden");
      }
      const catLabelMap = { ai: "AI资讯", furniture: "家具资讯", boardgame: "桌游资讯" };
      const sorted = [...hs.sources].sort((a, b) => {
        const score = (x) => (x.ok ? 2 : x.auto_paused || !x.skipped ? 0 : 1);
        return score(a) - score(b) || String(a.category).localeCompare(String(b.category));
      });
      els.healthTableBody.innerHTML = sorted
        .map((s) => {
          let statusBadge = `<span class="h-badge h-ok">正常</span>`;
          if (s.auto_paused) {
            statusBadge = `<span class="h-badge h-paused" title="${escapeHtml(s.error || '连续失败熔断，24小时后自动试探恢复')}">熔断冷却</span>`;
          } else if (s.skipped) {
            statusBadge = `<span class="h-badge h-skip">已跳过(${escapeHtml(s.status || '')})</span>`;
          } else if (!s.ok) {
            statusBadge = `<span class="h-badge h-fail" title="${escapeHtml(s.error || '')}">失败</span>`;
          } else if (s.mode === "fallback_feed") {
            statusBadge = `<span class="h-badge h-ok" title="主源受限，已自动切换公开备用RSS镜像">正常·备源</span>`;
          } else if (s.mode === "json_api") {
            statusBadge = `<span class="h-badge h-ok" title="通过公开 JSON API 抓取">正常·API</span>`;
          } else if (s.mode === "html") {
            statusBadge = `<span class="h-badge h-ok" title="通过 HTML 列表页解析">正常·HTML</span>`;
          }
          const errLine = !s.ok && s.error ? `<div class="h-err">${escapeHtml(s.error.slice(0, 90))}</div>` : "";
          const lat = s.latency_ms ? `${s.latency_ms}ms` : "--";
          return `<tr>
            <td><div class="h-name">${escapeHtml(s.name)}</div>${errLine}</td>
            <td>${escapeHtml(catLabelMap[s.category] || s.category || "--")}</td>
            <td>${escapeHtml(s.tier || "")} ${escapeHtml(s.priority || "")}</td>
            <td>${statusBadge}</td>
            <td>${Number(s.count || 0)}</td>
            <td>${lat}</td>
          </tr>`;
        })
        .join("");
    }

    const cat = getCategoryData(state.activeCategory);
    const meta = cat?.health_meta || hs.categories?.[state.activeCategory] || null;
    if (meta && meta.carried_forward) {
      const failedNames = [...(meta.failed_sources || []), ...(meta.paused_sources || [])].slice(0, 4).join("、");
      els.degradedBanner.textContent = `降级保护已生效：本板块核心信源异常（${failedNames || "部分源不可达"}），已自动沿用 ${meta.carried_from || "上一期"} 完整简报，避免空数据覆盖。`;
      els.degradedBanner.classList.remove("hidden");
    } else if (meta && (meta.critical_failures || []).length > 0) {
      els.degradedBanner.textContent = `信源提醒：本板块核心源 ${meta.critical_failures.join("、")} 当前异常/熔断中（将在冷却期后自动试探恢复）。`;
      els.degradedBanner.classList.remove("hidden");
    } else {
      els.degradedBanner.classList.add("hidden");
    }
  }

  function renderTabs() {
    const cats =
      state.categoriesMeta.length > 0
        ? state.categoriesMeta
        : Object.entries(state.digest?.categories || {}).map(([id, v]) => ({
            id,
            label: v.label || id,
            conclusion_title: v.conclusion_title || `${v.label || id} · 今日结论`,
          }));

    if (cats.length && !cats.some((c) => c.id === state.activeCategory)) {
      state.activeCategory = cats[0].id;
    }

    els.tabsBar.innerHTML = cats
      .map((cat) => {
        const activeCls = cat.id === state.activeCategory ? "active" : "";
        const unread = getUnreadCount(cat.id);
        return `<button type="button" class="tab-btn ${activeCls}" data-cat="${escapeHtml(cat.id)}">
          <span>${escapeHtml(cat.label)}</span>
          <span class="tab-badge">${unread}</span>
        </button>`;
      })
      .join("");
  }

  function renderConclusionText(text, citeMap) {
    const escaped = escapeHtml(text);
    return escaped.replace(/\[(\d+)\]/g, (_, numStr) => {
      const id = Number(numStr);
      const cite = citeMap.get(id);
      if (!cite) return `[${id}]`;
      return `<a class="cite-sup" href="${escapeHtml(cite.url)}" target="_blank" rel="noopener noreferrer" data-cite-id="${id}">[${id}]</a>`;
    });
  }

  function renderConclusions() {
    const cat = getCategoryData(state.activeCategory);
    if (!cat) {
      els.conclusionHeading.textContent = "今日结论";
      els.conclusionList.innerHTML = `<li class="empty-state">暂无当日简报，请点击右上角「刷新全部」获取最新资讯。</li>`;
      return;
    }

    els.conclusionHeading.textContent = cat.conclusion_title || `${cat.label} · 今日结论`;
    const citeMap = new Map((cat.citations || []).map((c) => [Number(c.id), c]));
    const bullets = cat.conclusions || [];
    if (!bullets.length) {
      els.conclusionList.innerHTML = `<li class="empty-state">当前分类暂无结论要点。</li>`;
      return;
    }

    els.conclusionList.innerHTML = bullets
      .map(
        (b, idx) => `<li class="conclusion-item">
          <span class="conclusion-num">${escapeHtml(b.index || idx + 1)}</span>
          <div class="conclusion-text">${renderConclusionText(b.text || "", citeMap)}</div>
        </li>`
      )
      .join("");
  }

  function renderCitations() {
    const cat = getCategoryData(state.activeCategory);
    const citations = cat?.citations || [];
    els.citationsCount.textContent = String(citations.length);
    const showList = !state.citationsCollapsed || Boolean(state.findQuery.trim());
    els.toggleCitationsBtn.textContent = showList ? "收起" : "展开";

    if (!showList) {
      els.citationsList.classList.add("hidden");
      return;
    }
    els.citationsList.classList.remove("hidden");

    if (!citations.length) {
      els.citationsList.innerHTML = `<div class="empty-state">当前结论暂无引用原文。</div>`;
      return;
    }

    els.citationsList.innerHTML = citations
      .map((c) => {
        const linkedItemId = c.item_id || "";
        const isRead = linkedItemId ? state.readIds.has(linkedItemId) : false;
        const readBtn = linkedItemId
          ? `<button type="button" class="read-toggle-btn ${isRead ? "read" : ""}" data-read-id="${escapeHtml(linkedItemId)}">${isRead ? "已读✓" : "标已读"}</button>`
          : "";
        const titleZhBlock = c.title_zh
          ? `<div class="bilingual-zh-line"><span class="zh-badge">译</span><span title="${escapeHtml(c.title_zh)}">${escapeHtml(c.title_zh)}</span></div>`
          : "";
        return `<div class="citation-row" id="cite-${escapeHtml(c.id)}">
          <div class="citation-main">
            <span class="cite-id-badge">[${escapeHtml(c.id)}]</span>
            <div class="citation-text">
              <a class="citation-link" href="${escapeHtml(c.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(c.title)}" data-cite-open-id="${escapeHtml(linkedItemId)}">${escapeHtml(c.title)}</a>
              ${titleZhBlock}
              <div class="citation-meta">
                <span>${escapeHtml(c.source || "")}</span>
                ${c.tier ? `<span class="tier-tag">${escapeHtml(c.tier)}</span>` : ""}
                ${c.published_at ? `<span>${escapeHtml(formatItemTime(c.published_at))}</span>` : ""}
              </div>
            </div>
          </div>
          <div class="citation-actions">
            ${readBtn}
            <a class="ghost-btn" href="${escapeHtml(c.url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">↗</a>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderRankings() {
    if (state.activeCategory !== "furniture" && state.activeCategory !== "boardgame") {
      els.rankingsSection.classList.add("hidden");
      return;
    }

    els.rankingsSection.classList.remove("hidden");
    const cat = getCategoryData(state.activeCategory);
    const catLabel = cat?.label || (state.activeCategory === "furniture" ? "家具资讯" : "桌游资讯");
    const catRankings = cat?.rankings || state.rankings?.[state.activeCategory];

    const scopeDefs = [
      { id: "global", label: "全球总榜（单次项目）", boards: catRankings?.boards },
      {
        id: "canonical",
        label: `合并同款（${catRankings?.merged_canonical_count || 0}组）`,
        boards: catRankings?.merged_canonical_count ? catRankings?.boards_canonical : null,
      },
      { id: "cn", label: "中国大陆（摩点 + 新物集）", boards: catRankings?.boards_cn },
      { id: "live", label: "正在众筹中", boards: catRankings?.boards_live },
    ].filter((s) => Array.isArray(s.boards) && s.boards.length);

    if (!scopeDefs.some((s) => s.id === state.rankingScope)) {
      state.rankingScope = "global";
    }
    const activeScopeObj = scopeDefs.find((s) => s.id === state.rankingScope);
    const boards = activeScopeObj?.boards || catRankings?.boards || [];

    const showScopes = scopeDefs.length > 1;
    const noteText = String(catRankings?.source_note || "").trim();
    els.rankingsMetaBar.classList.toggle("hidden", !showScopes && !noteText);
    els.rankingsScopePills.classList.toggle("hidden", !showScopes);
    els.rankingsScopePills.innerHTML = showScopes
      ? scopeDefs
          .map(
            (s) =>
              `<button type="button" class="rank-scope-pill ${s.id === state.rankingScope ? "active" : ""}" data-rank-scope="${s.id}">${escapeHtml(s.label)}</button>`
          )
          .join("")
      : "";
    els.rankingsSourceNote.textContent = noteText;

    els.rankingsHeading.textContent =
      state.rankingScope === "live" ? `${catLabel} · 正在众筹中榜单` : `${catLabel} · 历史 TOP20 榜单`;

    if (state.activeBoardIdx >= boards.length) state.activeBoardIdx = 0;
    const shortLabelMap = {
      total_sales: "total销量",
      total_revenue: "total销额",
      new_sales: "New销量",
      new_revenue: "New销额",
      live_sales: "众筹销量",
      live_revenue: "众筹销额",
    };
    els.rankingsJumpPills.innerHTML = boards
      .map(
        (b, idx) =>
          `<button type="button" class="rank-jump-pill ${idx === state.activeBoardIdx ? "active" : ""}" data-board-idx="${idx}">${escapeHtml(shortLabelMap[b.id] || b.title)}</button>`
      )
      .join("");

    els.rankingsTrack.innerHTML = boards
      .map((board, bIdx) => {
        const isNew = String(board.id || "").startsWith("new_");
        const isLive = String(board.id || "").startsWith("live_");
        const tagHtml = isLive
          ? `<span class="ranking-tag new">众筹中</span>`
          : isNew
            ? `<span class="ranking-tag new">近365天</span>`
            : `<span class="ranking-tag total">累计</span>`;

        const allRows = board.items || [];
        const boardExpandKey = `${state.activeCategory}:${state.rankingScope}:${board.id}`;
        const boardExpanded = state.expandedBoardKeys.has(boardExpandKey);
        const rows = boardExpanded ? allRows : allRows.slice(0, 10);
        const bodyHtml = rows.length
          ? `<div class="ranking-rows">${rows
              .map((row) => {
                const topCls = row.rank === 1 ? "top1" : row.rank === 2 ? "top2" : row.rank === 3 ? "top3" : "";
                const displayTitle = formatBilingualName(row.name, row.name_zh);
                const liveBadge =
                  row.product_status === "live_crowdfunding"
                    ? `<span class="rank-live-badge">众筹中</span>`
                    : "";
                const lateBadge = row.includes_late_pledge ? `<span class="rank-late-badge">含晚筹</span>` : "";
                const badgesHtml =
                  liveBadge || lateBadge ? `<span class="rank-badges">${liveBadge}${lateBadge}</span>` : "";
                const titleEl = row.url
                  ? `<a class="rank-item-name" href="${escapeHtml(row.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(displayTitle)}">${escapeHtml(displayTitle)}</a>`
                  : `<span class="rank-item-name" title="${escapeHtml(displayTitle)}">${escapeHtml(displayTitle)}</span>`;
                const mergedNote = row.merged_campaigns > 1 ? `合并${row.merged_campaigns}期` : "";
                const subParts = [row.brand, row.platform, row.launch_date, mergedNote].filter(Boolean);
                const metricVal = formatMetricValue(board.metric === "revenue" ? row.revenue : row.sales, board.metric);
                const subMetric =
                  board.metric === "revenue"
                    ? formatOrigCurrency(row.revenue_orig, row.currency_orig)
                    : row.units_label === "支持人数"
                      ? "支持人数"
                      : "";
                return `<div class="ranking-row">
                  <div class="ranking-row-left">
                    <span class="rank-num ${topCls}">${escapeHtml(row.rank)}</span>
                    <div class="rank-item-info">
                      ${titleEl}
                      <span class="rank-item-sub">${badgesHtml}${escapeHtml(subParts.join(" · "))}</span>
                    </div>
                  </div>
                  <div class="rank-metric-col">
                    <span class="rank-metric">${escapeHtml(metricVal)}</span>
                    ${subMetric ? `<span class="rank-metric-sub">${escapeHtml(subMetric)}</span>` : ""}
                  </div>
                </div>`;
              })
              .join("")}</div>${
              allRows.length > 10
                ? `<button type="button" class="rank-expand-btn" data-rank-expand="${escapeHtml(boardExpandKey)}" aria-expanded="${boardExpanded}">${boardExpanded ? "收起至 TOP10" : `展开全部 TOP${allRows.length}`}</button>`
                : ""
            }`
          : `<div class="ranking-empty">暂无榜单数据源<br />支持通过 <code>import-rankings</code> 导入或对接数据源</div>`;

        const liveBest = board.live_best;
        const liveBestName = liveBest ? (liveBest.name_zh || liveBest.title) : "";
        const liveWatchHtml = liveBest
          ? `<div class="rank-live-watch">数据池含众筹中项目 · 众筹中最高：第 <b>${escapeHtml(liveBest.rank)}</b> / ${escapeHtml(liveBest.pool_size)} 名 · ${escapeHtml(liveBestName)} · ${escapeHtml(formatMetricValue(liveBest.value, board.metric))}${board.metric === "sales" ? " 支持人数" : ""}${liveBest.in_top20 ? "（已进入 TOP20）" : ""}</div>`
          : "";

        return `<article class="ranking-board-card" data-board-card="${bIdx}">
          <div class="ranking-board-head">
            <div>
              <h3 class="ranking-board-title">${escapeHtml(board.title)}</h3>
              <div class="ranking-board-sub">${escapeHtml(board.subtitle)}</div>
            </div>
            ${tagHtml}
          </div>
          ${liveWatchHtml}
          ${bodyHtml}
        </article>`;
      })
      .join("");

    const retailTrends = catRankings?.retail_trends || [];
    if (!retailTrends.length) {
      els.retailTrendsWrap.classList.add("hidden");
      els.retailTrendsGrid.innerHTML = "";
      return;
    }

    els.retailTrendsWrap.classList.remove("hidden");
    els.retailTrendsGrid.innerHTML = retailTrends
      .map((block) => {
        const list = block.items || [];
        const noteCls = list.length ? "" : " note-only";
        const retailExpandKey = `${state.activeCategory}:${block.id}`;
        const retailExpanded = state.expandedRetailKeys.has(retailExpandKey);
        const shownList = retailExpanded ? list : list.slice(0, 10);
        const rowsHtml = list.length
          ? `<div class="retail-trend-rows">${shownList
              .map((item) => {
                const topCls = item.rank === 1 ? "top1" : item.rank === 2 ? "top2" : item.rank === 3 ? "top3" : "";
                const displayName = formatBilingualName(item.name, item.name_zh);
                const linkEl = item.url
                  ? `<a class="rank-item-name" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(displayName)}">${escapeHtml(displayName)}</a>`
                  : `<span class="rank-item-name">${escapeHtml(displayName)}</span>`;
                return `<div class="ranking-row">
                  <div class="ranking-row-left">
                    <span class="rank-num ${topCls}">${escapeHtml(item.rank)}</span>
                    <div class="rank-item-info">
                      ${linkEl}
                      ${item.meta ? `<span class="rank-item-sub">${escapeHtml(item.meta)}</span>` : ""}
                    </div>
                  </div>
                </div>`;
              })
              .join("")}</div>${
              list.length > 10
                ? `<button type="button" class="rank-expand-btn" data-retail-expand="${escapeHtml(retailExpandKey)}" aria-expanded="${retailExpanded}">${retailExpanded ? "收起至 TOP10" : `展开全部 TOP${list.length}`}</button>`
                : ""
            }`
          : "";
        return `<article class="retail-trend-card${noteCls}">
          <div class="ranking-board-head">
            <div>
              <h4 class="ranking-board-title">${escapeHtml(block.title)}</h4>
              <div class="ranking-board-sub">${escapeHtml(block.note || "")}</div>
            </div>
            ${block.region ? `<span class="ranking-tag total">${escapeHtml(block.region)}</span>` : ""}
          </div>
          ${rowsHtml}
        </article>`;
      })
      .join("");
  }

  function renderGtm() {
    const gtm = state.gtm?.[state.activeCategory];
    if (!gtm || !Array.isArray(gtm.layers) || !gtm.layers.length) {
      els.gtmSection.classList.add("hidden");
      return;
    }
    els.gtmSection.classList.remove("hidden");
    const activeLayerId = state.gtmTab[state.activeCategory] || "decision";
    const layer = gtm.layers.find((l) => l.id === activeLayerId) || gtm.layers[0];
    els.toggleGtmBtn.textContent = state.gtmExpanded ? "收起详情" : "展开详情";

    els.gtmLayerTabs.innerHTML = gtm.layers
      .map(
        (l) =>
          `<button type="button" role="tab" class="gtm-layer-tab ${l.id === layer.id ? "active" : ""}" data-gtm-layer="${escapeHtml(l.id)}">${escapeHtml(l.label)}${(l.evidence || []).length ? ` (${l.evidence.length})` : ""}</button>`
      )
      .join("");

    const recsHtml = (layer.recommendations || [])
      .map(
        (r) => `<div class="gtm-rec-item">
          <div class="gtm-rec-head">
            <span class="gtm-priority-pill ${String(r.priority || "P1").toLowerCase()}">${escapeHtml(r.priority || "P1")}</span>
            <span class="tier-tag">${escapeHtml(r.timeline || "本周")}</span>
            <span class="gtm-rec-title">${escapeHtml(r.title || "")}</span>
          </div>
          <div class="gtm-rec-action">${escapeHtml(r.action || "")}</div>
          ${r.reason ? `<div class="gtm-rec-reason">依据：${escapeHtml(r.reason)}</div>` : ""}
        </div>`
      )
      .join("");

    const evHtml = state.gtmExpanded && (layer.evidence || []).length
      ? `<div class="gtm-evidence-list">${layer.evidence
          .map(
            (ev) => `<div class="gtm-evidence-row">
              <div>
                <a class="gtm-ev-link" href="${escapeHtml(ev.url || "#")}" target="_blank" rel="noopener noreferrer">${escapeHtml(ev.title || ev.title_orig || "")}</a>
                ${ev.summary ? `<div class="gtm-ev-sub">${escapeHtml(ev.summary)}</div>` : ""}
              </div>
              <span class="tier-tag">${escapeHtml(ev.source || ev.topic_label || "")}</span>
            </div>`
          )
          .join("")}</div>`
      : "";

    els.gtmBody.innerHTML = `
      <div class="gtm-summary-box">
        <div class="gtm-headline">${escapeHtml(layer.headline || "")}</div>
        ${layer.detail ? `<div class="gtm-detail">${escapeHtml(layer.detail)}</div>` : ""}
      </div>
      <div class="gtm-recs-list">${recsHtml}</div>
      ${evHtml}
    `;
  }

  function renderFeed() {
    const cat = getCategoryData(state.activeCategory);
    const allItems = cat?.items || [];
    const unreadItems = allItems.filter((i) => !state.readIds.has(i.id));
    const readItems = allItems.filter((i) => state.readIds.has(i.id));
    const bookmarkedItems = allItems.filter((i) => state.bookmarkIds.has(i.id));
    const localTerms = Array.isArray(state.localWatch[state.activeCategory]) ? state.localWatch[state.activeCategory] : [];

    els.filterUnreadCount.textContent = String(unreadItems.length);
    els.filterAllCount.textContent = String(allItems.length);
    els.filterReadCount.textContent = String(readItems.length);
    els.filterBookmarkedCount.textContent = String(bookmarkedItems.length);
    els.markAllReadBtn.disabled = unreadItems.length === 0;

    // Topic filter pills
    const topicCounts = new Map();
    allItems.forEach((it) => {
      if (it.topic && it.topic_label) {
        const cur = topicCounts.get(it.topic) || { label: it.topic_label, count: 0 };
        cur.count += 1;
        topicCounts.set(it.topic, cur);
      }
    });
    if (state.topicFilter !== "all" && !topicCounts.has(state.topicFilter)) {
      state.topicFilter = "all";
    }
    const topicBtns = [
      `<button type="button" class="topic-pill ${state.topicFilter === "all" ? "active" : ""}" data-topic-filter="all">全部主题</button>`,
      ...[...topicCounts.entries()].map(
        ([tid, meta]) =>
          `<button type="button" class="topic-pill ${state.topicFilter === tid ? "active" : ""}" data-topic-filter="${escapeHtml(tid)}">${escapeHtml(meta.label)} ${meta.count}</button>`
      ),
    ];
    els.feedTopicPills.innerHTML = topicBtns.join("");
    els.localWatchChips.innerHTML = localTerms
      .map(
        (term) =>
          `<button type="button" class="watch-chip" data-remove-watch="${escapeHtml(term)}" title="点击移除">${escapeHtml(term)} ×</button>`
      )
      .join("");

    let filtered = allItems;
    if (state.feedFilter === "unread") filtered = unreadItems;
    else if (state.feedFilter === "read") filtered = readItems;
    else if (state.feedFilter === "bookmarked") filtered = bookmarkedItems;

    if (state.topicFilter !== "all") {
      filtered = filtered.filter((item) => item.topic === state.topicFilter);
    }

    const q = state.searchQuery.trim().toLowerCase();
    if (q) {
      filtered = filtered.filter((item) => {
        const hay = `${item.title} ${item.title_zh || ""} ${item.source} ${item.summary || ""} ${item.summary_zh || ""}`.toLowerCase();
        return hay.includes(q);
      });
    }

    els.feedVisibleCount.textContent = String(filtered.length);
    els.feedHeading.textContent = `${cat?.label || ""} · 资讯信息流`.replace(/^\s*·\s*/, "");

    document.querySelectorAll(".filter-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.filter === state.feedFilter);
    });

    if (!filtered.length) {
      els.feedList.innerHTML = `<div class="empty-state">${
        state.feedFilter === "unread" && allItems.length > 0 && state.topicFilter === "all"
          ? "当前板块已全部读完 ✓"
          : "暂无匹配的资讯条目"
      }</div>`;
      els.loadMoreWrap.classList.add("hidden");
      return;
    }

    const effectiveLimit = state.findQuery.trim() ? filtered.length : state.visibleLimit;
    const slice = filtered.slice(0, effectiveLimit);
    els.feedList.innerHTML = slice
      .map((item) => {
        const isRead = state.readIds.has(item.id);
        const isBookmarked = state.bookmarkIds.has(item.id);
        const hay = `${item.title} ${item.title_zh || ""} ${item.summary || ""} ${item.summary_zh || ""}`.toLowerCase();
        const localHit = localTerms.find((t) => t && hay.includes(t.toLowerCase()));
        const isWatch = (item.tags || []).includes("Watchlist") || Boolean(localHit);
        const p0Cls = item.priority === "P0" ? "p0" : "";
        const titleZhBlock = item.title_zh
          ? `<div class="feed-item-title-zh"><span class="zh-badge">译</span><span>${escapeHtml(item.title_zh)}</span></div>`
          : "";
        const summaryBlock = item.summary ? `<p class="feed-item-summary">${escapeHtml(item.summary)}</p>` : "";
        const summaryZhBlock = item.summary_zh
          ? `<p class="feed-item-summary-zh">${escapeHtml(item.summary_zh)}</p>`
          : "";
        return `<article class="feed-item ${isRead ? "is-read" : ""} ${isWatch ? "watch-hit" : ""}">
          <div class="feed-item-left">
            <span class="unread-dot" aria-hidden="true"></span>
            <div class="feed-item-body">
              <a class="feed-item-title" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer" data-item-open-id="${escapeHtml(item.id)}">${escapeHtml(item.title)}</a>
              ${titleZhBlock}
              ${summaryBlock}
              ${summaryZhBlock}
              <div class="feed-item-meta">
                <span>${escapeHtml(item.source || "")}</span>
                ${item.topic_label ? `<span class="topic-tag">${escapeHtml(item.topic_label)}</span>` : ""}
                ${isWatch ? `<span class="watch-hit-tag">★ ${escapeHtml(localHit || "关注实体")}</span>` : ""}
                ${item.tier ? `<span class="tier-tag">${escapeHtml(item.tier)}</span>` : ""}
                ${item.priority ? `<span class="tier-tag ${p0Cls}">${escapeHtml(item.priority)}</span>` : ""}
                <span>${escapeHtml(formatItemTime(item.published_at))}</span>
              </div>
            </div>
          </div>
          <div class="feed-actions-col">
            <button type="button" class="read-toggle-btn ${isRead ? "read" : ""}" data-read-id="${escapeHtml(item.id)}">
              ${isRead ? "已读 · 撤销" : "标记已读"}
            </button>
            <button type="button" class="bookmark-btn ${isBookmarked ? "active" : ""}" data-bookmark-id="${escapeHtml(item.id)}">
              ${isBookmarked ? "★ 已收藏" : "☆ 收藏"}
            </button>
          </div>
        </article>`;
      })
      .join("");

    if (filtered.length > effectiveLimit) {
      els.loadMoreWrap.classList.remove("hidden");
      els.loadMoreBtn.textContent = `加载更多（剩余 ${filtered.length - effectiveLimit} 条）`;
    } else {
      els.loadMoreWrap.classList.add("hidden");
    }
  }

  /* Word-style Whole-Page Find, Highlight & Jump */
  function clearFindHighlights() {
    document.querySelectorAll("mark.find-hit").forEach((mark) => {
      const parent = mark.parentNode;
      if (!parent) return;
      parent.replaceChild(document.createTextNode(mark.textContent || ""), mark);
      parent.normalize();
    });
    state.findMatches = [];
    state.findActiveIdx = -1;
  }

  function applyPageFind(preserveIndex = false) {
    clearFindHighlights();
    const q = state.findQuery.trim();
    if (!q) {
      updateFindCounter();
      return;
    }

    const qLower = q.toLowerCase();
    const roots = document.querySelectorAll(".conclusion-text, .citation-text, .ranking-board-card, .gtm-summary-box, .gtm-recs-list, .gtm-evidence-list, .feed-item-body");
    const textNodes = [];
    roots.forEach((root) => {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
          const pTag = node.parentElement?.tagName;
          if (pTag === "SCRIPT" || pTag === "STYLE" || pTag === "BUTTON" || pTag === "INPUT") {
            return NodeFilter.FILTER_REJECT;
          }
          return node.nodeValue.toLowerCase().includes(qLower) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
        },
      });
      let cur;
      while ((cur = walker.nextNode())) {
        textNodes.push(cur);
      }
    });

    textNodes.forEach((node) => {
      const text = node.nodeValue;
      const lower = text.toLowerCase();
      const frag = document.createDocumentFragment();
      let cursor = 0;
      let idx = lower.indexOf(qLower, cursor);
      while (idx !== -1) {
        if (idx > cursor) frag.appendChild(document.createTextNode(text.slice(cursor, idx)));
        const mark = document.createElement("mark");
        mark.className = "find-hit";
        mark.textContent = text.slice(idx, idx + q.length);
        frag.appendChild(mark);
        cursor = idx + q.length;
        idx = lower.indexOf(qLower, cursor);
      }
      if (cursor < text.length) frag.appendChild(document.createTextNode(text.slice(cursor)));
      node.parentNode.replaceChild(frag, node);
    });

    state.findMatches = [...document.querySelectorAll("mark.find-hit")];
    if (state.findMatches.length > 0) {
      if (!preserveIndex || state.findActiveIdx < 0 || state.findActiveIdx >= state.findMatches.length) {
        state.findActiveIdx = 0;
      }
      focusFindMatch(state.findActiveIdx, !preserveIndex);
    } else {
      state.findActiveIdx = -1;
      updateFindCounter();
    }
  }

  function updateFindCounter() {
    const total = state.findMatches.length;
    const current = total > 0 && state.findActiveIdx >= 0 ? state.findActiveIdx + 1 : 0;
    els.pageFindCounter.textContent = `${current} / ${total}`;
    els.pageFindPrevBtn.disabled = total === 0;
    els.pageFindNextBtn.disabled = total === 0;
  }

  function focusFindMatch(idx, scroll = true) {
    if (!state.findMatches.length) return;
    state.findMatches.forEach((m) => m.classList.remove("active"));
    const wrapped = (idx + state.findMatches.length) % state.findMatches.length;
    state.findActiveIdx = wrapped;
    const target = state.findMatches[wrapped];
    target.classList.add("active");
    updateFindCounter();
    if (scroll) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function openPageFind() {
    state.findOpen = true;
    els.pageFindPanel.classList.remove("hidden");
    els.pageFindTriggerBtn.classList.add("active");
    els.pageFindInput.focus();
    els.pageFindInput.select();
  }

  function closePageFind() {
    state.findOpen = false;
    state.findQuery = "";
    els.pageFindInput.value = "";
    els.pageFindPanel.classList.add("hidden");
    els.pageFindTriggerBtn.classList.remove("active");
    renderAll();
  }

  function scrollToBoard(idx) {
    const cards = els.rankingsTrack.querySelectorAll("[data-board-card]");
    const clamped = Math.max(0, Math.min(cards.length - 1, idx));
    state.activeBoardIdx = clamped;
    const target = cards[clamped];
    if (target) {
      target.scrollIntoView({ behavior: "smooth", inline: "start", block: "nearest" });
    }
    els.rankingsJumpPills.querySelectorAll(".rank-jump-pill").forEach((pill, i) => {
      pill.classList.toggle("active", i === clamped);
    });
  }

  function renderAll() {
    renderHeader();
    renderTabs();
    renderConclusions();
    renderCitations();
    renderRankings();
    renderGtm();
    renderFeed();
    if (state.findQuery.trim()) {
      applyPageFind(true);
    } else {
      updateFindCounter();
    }
  }

  async function loadDate(dateStr) {
    try {
      const payload = await apiGetDigest(dateStr);
      state.dates = payload.dates || [];
      state.digest = payload.digest;
      state.rankings = payload.rankings || {};
      state.gtm = payload.gtm || {};
      state.audit = payload.audit || {};
      state.healthSummary = payload.health_summary || null;
      state.currentDate = payload.digest?.date || state.dates[0] || dateStr;
      state.categoriesMeta = payload.categories || [];
      state.readIds = new Set(payload.read_ids || []);
      persistLocalReadFallback();
      state.visibleLimit = PAGE_SIZE;
      renderAll();
    } catch (err) {
      loadLocalReadFallback();
      showToast(`加载简报失败：${err.message}`);
    }
  }

  function applyRefreshPayload(data) {
    state.dates = data.dates || [];
    state.digest = data.digest;
    state.rankings = data.rankings || state.rankings;
    state.gtm = data.gtm || state.gtm;
    state.audit = data.audit || state.audit;
    state.healthSummary = data.health_summary || state.healthSummary;
    state.currentDate = data.digest?.date || state.currentDate;
    state.readIds = new Set(data.read_ids || []);
    state.visibleLimit = PAGE_SIZE;
    renderAll();
    if (data.rankings_warning) {
      showToast(`资讯已刷新（${data.rankings_warning}）`);
    } else {
      showToast("已刷新全部板块资讯");
    }
  }

  async function handleRefreshAll() {
    if (state.isRefreshing) return;
    state.isRefreshing = true;
    els.refreshAllBtn.disabled = true;
    els.refreshAllBtn.classList.add("loading");
    els.refreshBtnText.textContent = "正在刷新...";
    try {
      const resp = await fetch("/api/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category: "all", async: true }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);

      if (resp.status === 202 || data.status === "running") {
        els.refreshBtnText.textContent = "后台抓取中...";
        for (let attempt = 0; attempt < 180; attempt += 1) {
          await new Promise((r) => setTimeout(r, 1500));
          const stResp = await fetch("/api/refresh-status");
          const st = await stResp.json();
          if (st.stage) els.refreshBtnText.textContent = st.stage.slice(0, 12);
          if (st.status === "done" && st.result) {
            applyRefreshPayload(st.result);
            return;
          }
          if (st.status === "error") {
            throw new Error(st.error || "后台刷新失败");
          }
        }
        throw new Error("后台刷新等待超时，请稍后手动刷新页面");
      }
      applyRefreshPayload(data);
    } catch (err) {
      showToast(`刷新失败：${err.message}`);
    } finally {
      state.isRefreshing = false;
      els.refreshAllBtn.disabled = false;
      els.refreshAllBtn.classList.remove("loading");
      els.refreshBtnText.textContent = "刷新全部";
    }
  }

  function setupStickyTabsObserver() {
    if (!("IntersectionObserver" in window) || !els.tabsSentinel) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        els.tabsBar.classList.toggle("is-stuck", !entry.isIntersecting);
      },
      { threshold: [0] }
    );
    observer.observe(els.tabsSentinel);
  }

  function bindEvents() {
    els.tabsBar.addEventListener("click", (e) => {
      const btn = e.target.closest(".tab-btn");
      if (!btn) return;
      state.activeCategory = btn.dataset.cat;
      state.visibleLimit = PAGE_SIZE;
      state.activeBoardIdx = 0;
      state.rankingScope = "global";
      state.topicFilter = "all";
      renderAll();
    });

    els.gtmLayerTabs.addEventListener("click", (e) => {
      const tabBtn = e.target.closest("[data-gtm-layer]");
      if (!tabBtn) return;
      state.gtmTab[state.activeCategory] = tabBtn.dataset.gtmLayer;
      renderGtm();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    els.toggleGtmBtn.addEventListener("click", () => {
      state.gtmExpanded = !state.gtmExpanded;
      renderGtm();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    els.feedTopicPills.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-topic-filter]");
      if (!btn) return;
      state.topicFilter = btn.dataset.topicFilter || "all";
      state.visibleLimit = PAGE_SIZE;
      renderFeed();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    els.localWatchInput.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const term = els.localWatchInput.value.trim();
      if (!term) return;
      const cur = Array.isArray(state.localWatch[state.activeCategory]) ? state.localWatch[state.activeCategory] : [];
      if (!cur.some((t) => t.toLowerCase() === term.toLowerCase())) {
        state.localWatch[state.activeCategory] = [...cur, term];
        persistLocalWatch();
      }
      els.localWatchInput.value = "";
      renderFeed();
    });

    els.localWatchChips.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-remove-watch]");
      if (!btn) return;
      const target = btn.dataset.removeWatch;
      const cur = Array.isArray(state.localWatch[state.activeCategory]) ? state.localWatch[state.activeCategory] : [];
      state.localWatch[state.activeCategory] = cur.filter((t) => t !== target);
      persistLocalWatch();
      renderFeed();
    });

    els.rankingsScopePills.addEventListener("click", (e) => {
      const pill = e.target.closest(".rank-scope-pill");
      if (!pill) return;
      state.rankingScope = pill.dataset.rankScope || "global";
      state.activeBoardIdx = 0;
      renderRankings();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    els.datePillBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isHidden = els.dateDropdown.classList.toggle("hidden");
      els.datePillBtn.setAttribute("aria-expanded", String(!isHidden));
    });

    els.dateDropdown.addEventListener("click", (e) => {
      const opt = e.target.closest(".date-option");
      if (!opt) return;
      els.dateDropdown.classList.add("hidden");
      els.datePillBtn.setAttribute("aria-expanded", "false");
      loadDate(opt.dataset.date);
    });

    document.addEventListener("click", () => {
      els.dateDropdown.classList.add("hidden");
      els.datePillBtn.setAttribute("aria-expanded", "false");
    });

    els.prevDateBtn.addEventListener("click", () => {
      const idx = state.dates.indexOf(state.currentDate);
      if (idx >= 0 && idx < state.dates.length - 1) loadDate(state.dates[idx + 1]);
    });

    els.nextDateBtn.addEventListener("click", () => {
      const idx = state.dates.indexOf(state.currentDate);
      if (idx > 0) loadDate(state.dates[idx - 1]);
    });

    els.refreshAllBtn.addEventListener("click", handleRefreshAll);

    els.healthPillBtn.addEventListener("click", () => {
      state.healthDrawerOpen = !state.healthDrawerOpen;
      renderHealth();
    });

    els.closeHealthBtn.addEventListener("click", () => {
      state.healthDrawerOpen = false;
      renderHealth();
    });

    els.toggleCitationsBtn.addEventListener("click", () => {
      state.citationsCollapsed = !state.citationsCollapsed;
      renderCitations();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    // Rankings horizontal navigation & swipe sync
    els.rankingsJumpPills.addEventListener("click", (e) => {
      const pill = e.target.closest(".rank-jump-pill");
      if (!pill) return;
      scrollToBoard(Number(pill.dataset.boardIdx));
    });

    els.rankingsPrevBtn.addEventListener("click", () => {
      scrollToBoard(state.activeBoardIdx - 1);
    });

    els.rankingsNextBtn.addEventListener("click", () => {
      scrollToBoard(state.activeBoardIdx + 1);
    });

    els.rankingsTrack.addEventListener("click", (e) => {
      const expandBtn = e.target.closest("[data-rank-expand]");
      if (!expandBtn) return;
      const key = expandBtn.dataset.rankExpand;
      if (state.expandedBoardKeys.has(key)) state.expandedBoardKeys.delete(key);
      else state.expandedBoardKeys.add(key);
      renderRankings();
    });

    els.retailTrendsGrid.addEventListener("click", (e) => {
      const expandBtn = e.target.closest("[data-retail-expand]");
      if (!expandBtn) return;
      const key = expandBtn.dataset.retailExpand;
      if (state.expandedRetailKeys.has(key)) state.expandedRetailKeys.delete(key);
      else state.expandedRetailKeys.add(key);
      renderRankings();
    });

    els.rankingsTrack.addEventListener("scroll", () => {
      const cards = [...els.rankingsTrack.querySelectorAll("[data-board-card]")];
      if (!cards.length) return;
      const trackLeft = els.rankingsTrack.scrollLeft;
      let bestIdx = 0;
      let bestDist = Infinity;
      cards.forEach((c, idx) => {
        const dist = Math.abs(c.offsetLeft - els.rankingsTrack.offsetLeft - trackLeft);
        if (dist < bestDist) {
          bestDist = dist;
          bestIdx = idx;
        }
      });
      state.activeBoardIdx = bestIdx;
      els.rankingsJumpPills.querySelectorAll(".rank-jump-pill").forEach((pill, i) => {
        pill.classList.toggle("active", i === bestIdx);
      });
    });

    document.querySelectorAll(".filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.feedFilter = btn.dataset.filter;
        state.visibleLimit = PAGE_SIZE;
        renderFeed();
        if (state.findQuery.trim()) applyPageFind(true);
      });
    });

    els.feedSearchInput.addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      state.visibleLimit = PAGE_SIZE;
      renderFeed();
      if (state.findQuery.trim()) applyPageFind(true);
    });

    els.loadMoreBtn.addEventListener("click", () => {
      state.visibleLimit += PAGE_SIZE;
      renderFeed();
    });

    els.markAllReadBtn.addEventListener("click", () => {
      const cat = getCategoryData(state.activeCategory);
      const unreadIds = (cat?.items || []).filter((i) => !state.readIds.has(i.id)).map((i) => i.id);
      if (unreadIds.length) {
        setItemsReadState(unreadIds, true);
        showToast(`已将 ${unreadIds.length} 条标为已读`);
      }
    });

    // Bottom-right Word-style Find & Back-to-top
    els.pageFindTriggerBtn.addEventListener("click", () => {
      if (state.findOpen) closePageFind();
      else openPageFind();
    });

    els.pageFindCloseBtn.addEventListener("click", closePageFind);

    els.pageFindInput.addEventListener("input", (e) => {
      state.findQuery = e.target.value;
      renderCitations();
      renderFeed();
      applyPageFind(false);
    });

    els.pageFindInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        if (state.findMatches.length) {
          focusFindMatch(state.findActiveIdx + (e.shiftKey ? -1 : 1), true);
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        closePageFind();
      }
    });

    els.pageFindPrevBtn.addEventListener("click", () => {
      if (state.findMatches.length) focusFindMatch(state.findActiveIdx - 1, true);
    });

    els.pageFindNextBtn.addEventListener("click", () => {
      if (state.findMatches.length) focusFindMatch(state.findActiveIdx + 1, true);
    });

    els.backToTopBtn.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    document.addEventListener("keydown", (e) => {
      if (e.altKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        openPageFind();
      }
    });

    document.addEventListener("click", (e) => {
      const readBtn = e.target.closest("[data-read-id]");
      if (readBtn) {
        const id = readBtn.dataset.readId;
        const currentlyRead = state.readIds.has(id);
        setItemsReadState([id], !currentlyRead);
        return;
      }

      const bookmarkBtn = e.target.closest("[data-bookmark-id]");
      if (bookmarkBtn) {
        const bid = bookmarkBtn.dataset.bookmarkId;
        if (state.bookmarkIds.has(bid)) state.bookmarkIds.delete(bid);
        else state.bookmarkIds.add(bid);
        persistBookmarks();
        renderFeed();
        return;
      }

      const citeSup = e.target.closest(".cite-sup");
      if (citeSup) {
        const cid = citeSup.dataset.citeId;
        state.citationsCollapsed = false;
        renderCitations();
        const row = document.getElementById(`cite-${cid}`);
        if (row) {
          row.classList.add("highlight");
          setTimeout(() => row.classList.remove("highlight"), 2200);
        }
      }
    });

    els.conclusionList.addEventListener("mouseover", (e) => {
      const sup = e.target.closest(".cite-sup");
      if (!sup) return;
      const cat = getCategoryData(state.activeCategory);
      const cite = (cat?.citations || []).find((c) => Number(c.id) === Number(sup.dataset.citeId));
      if (!cite) return;

      const zhLine = cite.title_zh ? `<div style="color:#cbd5e1;margin-top:2px;">${escapeHtml(cite.title_zh)}</div>` : "";
      els.citeTooltip.innerHTML = `<div><strong>[${escapeHtml(cite.id)}]</strong> ${escapeHtml(cite.title)}</div>
        ${zhLine}
        <div class="cite-tooltip-source">${escapeHtml(cite.source || "")} · 点击跳转原文</div>`;
      const rect = sup.getBoundingClientRect();
      els.citeTooltip.style.left = `${Math.min(rect.left, window.innerWidth - 360)}px`;
      els.citeTooltip.style.top = `${rect.bottom + 8}px`;
      els.citeTooltip.classList.remove("hidden");
    });

    els.conclusionList.addEventListener("mouseout", (e) => {
      if (e.target.closest(".cite-sup")) {
        els.citeTooltip.classList.add("hidden");
      }
    });
  }

  loadBookmarksAndWatch();
  setupStickyTabsObserver();
  bindEvents();
  loadDate(null);
})();
