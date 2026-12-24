"""Rule-based bilingual topic classifier & 5-layer GTM decision engine for furniture & boardgame."""

from __future__ import annotations

import re
from typing import Any

TOPIC_LABELS: dict[str, str] = {
    "model": "模型发布",
    "harness": "Harness/工具",
    "breakthrough": "研究突破",
    "deal": "优惠/定价",
    "industry": "行业/生态",
    "regulation": "法规/召回",
    "crowdfunding": "众筹动态",
    "product": "新品/设计",
    "brand": "品牌动态",
    "report": "报告/调研",
    "expo": "展会/活动",
    "review": "评测/口碑",
    "submission": "征稿/专栏",
    "market": "市场/渠道",
}

_TOPIC_RULES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "ai": (
        ("deal", re.compile(r"\b(?:pricing|free tier|discount|promo|coupon|credits?|subscription|quota)\b|降价|免费|补贴|额度|套餐", re.I)),
        ("harness", re.compile(r"\b(?:codex|claude code|gemini cli|mcp|cursor|windsurf|opencode|sdk|cli|agentic|tool use)\b|编程助手|插件|工作流", re.I)),
        ("model", re.compile(r"\b(?:gpt|claude|gemini|deepseek|qwen|llama|mistral|weights|model release|open-weight|multimodal)\b|大模型|开源模型|权重|模型发布", re.I)),
        ("breakthrough", re.compile(r"\b(?:benchmark|paper|arxiv|reasoning|alignment|sota|breakthrough|rlhf|scaling)\b|论文|基准|推理|突破", re.I)),
    ),
    "furniture": (
        ("regulation", re.compile(r"\b(?:recall|cpsc|safety|tariff|lawsuit|compliance|regulation|ban|standard|fr)\b|召回|合规|法规|标准|关税|投诉|诉讼", re.I)),
        ("expo", re.compile(r"\b(?:fair|expo|market|show|exhibition|salone|high point)\b|展会|博览会|家具展|展览", re.I)),
        ("report", re.compile(r"\b(?:report|survey|forecast|study|earnings|q[1-4]|revenue|financial|results)\b|报告|研报|财报|营收|同比|数据", re.I)),
        ("product", re.compile(r"\b(?:mattress|bedding|pillow|sofa|chair|collection|launch|unveil|foam|ergonomic)\b|床垫|寝具|枕|沙发|座椅|新品|发布|设计", re.I)),
        ("brand", re.compile(r"\b(?:sleemon|tempur|sealy|ashley|ikea|nitori|wayfair|casper|purple|restonic|somnigroup|partner|acquires?)\b|喜临门|顾家|慕思|梦百合|宜家|合作|收购|开店", re.I)),
    ),
    "boardgame": (
        ("regulation", re.compile(r"\b(?:recall|safety|tariff|lawsuit|ban|regulation|delay|apology|insolvency|administration)\b|召回|合规|禁令|关税|诉讼|延迟|破产|亏损", re.I)),
        ("crowdfunding", re.compile(r"\b(?:kickstarter|gamefound|backerkit|crowdfund|pledge|backers?|funded)\b|众筹|预售|摩点|新物集|支持者|募资", re.I)),
        ("expo", re.compile(r"\b(?:gen con|essen|spiel|dice con|origins|expo|tournament|convention|bgm)\b|展会|大赛|竞赛|大会|上海站", re.I)),
        ("submission", re.compile(r"征集|投稿|征稿|submission|contest", re.I)),
        ("review", re.compile(r"\b(?:review|first look|playtest|impressions?|roundup)\b|评测|测评|试玩|上手", re.I)),
        ("report", re.compile(r"\b(?:earnings|revenue|q[1-4]|report|white paper|fiscal|market size)\b|财报|白皮书|研报|营收|增长", re.I)),
        ("product", re.compile(r"\b(?:expansion|edition|reprint|unveil|announce|new game|rulebook)\b|扩展|重印|新版|发售|桌面游戏", re.I)),
        ("brand", re.compile(r"\b(?:asmodee|hasbro|wizards|steamforged|awaken realms|cmon|renegade|cd projekt|partner)\b|出版|工作室|合作|团队", re.I)),
    ),
}

_NEGATIVE_RE = re.compile(
    r"\b(?:recall|lawsuit|dispute|controversy|tariff|ban|layoff|decline|fall|delay|cancel|refund|loss|deficit|solvency)\b|"
    r"召回|诉讼|争议|关税|禁令|裁员|下降|延迟|延期|取消|退款|亏损|偿付|风险|不合格",
    re.I,
)

_GTM_SECTION_LABELS: dict[str, str] = {
    "decision": "决策清单",
    "demand": "需求信号",
    "competitor": "竞品动作",
    "channel": "渠道与供给",
    "brands": "公开市场 TOP10",
}

_THEME_RULES: dict[str, tuple[tuple[str, re.Pattern[str], str], ...]] = {
    "furniture": (
        ("床垫/寝具", re.compile(r"mattress|bedding|pillow|sleep|sheet set|床垫|寝具|枕|睡眠|床品", re.I), "将床垫与寝具热议卖点转为两周内的产品对比页、门店话术或电商详情测试。"),
        ("地产/宏观需求", re.compile(r"housing|mortgage|home sales|construction|interest rate|inflation|地产|住房|房贷|利率|消费", re.I), "结合利率、成交与耐用品零售预期，校准季度备货与促销折扣节奏。"),
        ("新品/材质创新", re.compile(r"collection|launch|unveil|showroom|design|foam|material|新品|设计|材料|发布", re.I), "拆解新品价格带、材质卖点与供应链交期，评估是否纳入研发对标或选品。"),
        ("渠道/零售", re.compile(r"retail|retailer|store|sales|e-commerce|amazon|wayfair|ikea|渠道|零售|门店|电商", re.I), "对照天猫/抖音及 Amazon 美区榜单价格与评论走势，核对主推 SKU 定价梯度。"),
        ("法规/安全召回", re.compile(r"recall|safety|tariff|compliance|cpsc|lawsuit|regulation|召回|关税|合规|法规", re.I), "核对召回/关税适用地区、生效日期与检测认证要求，明确供应链预案责任人。"),
    ),
    "boardgame": (
        ("众筹/大作", re.compile(r"kickstarter|gamefound|backerkit|crowdfund|pledge|众筹|预售|摩点|新物集", re.I), "将高筹大作加入竞品池，拆解档位结构、晚筹比例、支持者画像与履约周期。"),
        ("新品/IP化", re.compile(r"expansion|edition|booster|new game|announce|ip|expansion|扩展|新版|卡牌|ip|授权", re.I), "跟踪 IP 改编与热门扩展定价，判断代理引进、本地化或联名内容窗口。"),
        ("零售/渠道", re.compile(r"retail|store|sales|market|amazon|philibert|icv2|零售|门店|渠道|畅销", re.I), "结合欧美零售与众筹口碑差异，区分重度买断桌游与大众家庭/TCG 渠道策略。"),
        ("法规/履约风险", re.compile(r"recall|safety|lawsuit|tariff|ban|delay|loss|solvency|召回|法规|关税|延迟|亏损|警示", re.I), "审查出版商财务稳健度、海外运费关税及延期风险，避免对高延迟项目过度预付。"),
        ("评测/玩家社区", re.compile(r"review|playtest|community|bgg|hotness|评测|试玩|社区|口碑", re.I), "提炼 BGG 与评测渠道的高频正负向反馈，辅助规则打磨与宣发卖点筛选。"),
    ),
}


def classify_item_topic(category: str, title: str, summary: str = "") -> tuple[str, str]:
    """Return deterministic `(topic_id, topic_label)` for an item across AI/furniture/boardgame."""
    text = f"{title} {summary}".strip()
    for topic_id, pattern in _TOPIC_RULES.get(category, ()):
        if pattern.search(text):
            return topic_id, TOPIC_LABELS.get(topic_id, topic_id)
    default_id = "industry" if category == "ai" else "market"
    return default_id, TOPIC_LABELS.get(default_id, default_id)


def annotate_digest_topics(digest: dict[str, Any]) -> dict[str, Any]:
    """Ensure every digest item carries `topic` and `topic_label` fields."""
    for cat_id, cat in (digest.get("categories") or {}).items():
        for item in cat.get("items") or []:
            tid, tlabel = classify_item_topic(cat_id, str(item.get("title") or ""), str(item.get("summary") or ""))
            item["topic"] = tid
            item["topic_label"] = tlabel
    return digest


def _zh_title(item: dict[str, Any]) -> str:
    return str(item.get("title_zh") or item.get("title") or "").strip()


def _zh_summary(item: dict[str, Any]) -> str:
    return str(item.get("summary_zh") or item.get("summary") or "").strip()


def _rank_items(items: list[dict[str, Any]], limit: int = 8) -> list[dict[str, Any]]:
    return sorted(
        items,
        key=lambda x: (
            1 if x.get("priority") == "P0" else 0,
            1 if x.get("tier") == "T1" else 0,
            str(x.get("published_at") or ""),
        ),
        reverse=True,
    )[:limit]


def _dedupe_cites(cites: list[dict[str, Any]], limit: int = 4) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for c in cites:
        url = str(c.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"source": str(c.get("source") or ""), "url": url, "title": str(c.get("title") or "")})
        if len(out) >= limit:
            break
    return out


def _infer_themes(category: str, items: list[dict[str, Any]]) -> list[tuple[str, str, list[dict[str, Any]]]]:
    matched_themes: list[tuple[str, str, list[dict[str, Any]]]] = []
    for label, pattern, action in _THEME_RULES.get(category, ()):
        hits = [
            it
            for it in items
            if pattern.search(f"{it.get('title', '')} {it.get('title_zh', '')} {it.get('summary', '')} {it.get('summary_zh', '')}")
        ]
        if hits:
            matched_themes.append((label, action, hits))
    matched_themes.sort(key=lambda t: (-len(t[2]), t[0]))
    return matched_themes


def _market_snapshot(category: str, cat_rankings: dict[str, Any] | None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Summarize top market rankings cleanly without inventing unverified numbers."""
    if not cat_rankings:
        return "当前未导入公开榜单快照，以下判断仅基于行业资讯线索。", [], []

    boards = cat_rankings.get("boards") or []
    retail_trends = [t for t in (cat_rankings.get("retail_trends") or []) if t.get("items")]
    rev_board = next((b for b in boards if b.get("id") == "total_revenue"), None) or (boards[0] if boards else None)
    new_rev_board = next((b for b in boards if b.get("id") == "new_revenue"), None)

    parts: list[str] = []
    cites: list[dict[str, Any]] = []
    top_rows: list[dict[str, Any]] = []

    if rev_board and rev_board.get("items"):
        top = rev_board["items"][0]
        label = top.get("name_zh") or top.get("name", "")
        amt = float(top.get("revenue") or 0)
        amt_text = f"¥{amt / 1e8:.2f}亿" if amt >= 1e8 else f"¥{amt / 1e4:.1f}万" if amt >= 1e4 else f"¥{amt:,.0f}"
        basis = "国内天猫/抖音/京东实测" if category == "furniture" else f"众筹({top.get('platform', '')})"
        parts.append(f"{basis}累计销额居首：《{label[:36]}》（{amt_text}）")
        if top.get("url"):
            cites.append({"source": top.get("platform") or basis, "url": top["url"], "title": label})
        top_rows.extend({**x, "_source_group": basis, "_metric_note": f"累计销额 ¥{float(x.get('revenue') or 0)/1e4:.1f}万 / 销量 {int(x.get('sales') or 0):,}"} for x in rev_board["items"][:5])

    if new_rev_board and new_rev_board.get("items"):
        top_new = new_rev_board["items"][0]
        label = top_new.get("name_zh") or top_new.get("name", "")
        amt = float(top_new.get("revenue") or 0)
        amt_text = f"¥{amt / 1e4:.1f}万" if amt >= 1e4 else f"¥{amt:,.0f}"
        parts.append(f"近365天新品居首：《{label[:36]}》（{amt_text}）")

    if retail_trends:
        t0 = retail_trends[0]
        item0 = t0["items"][0]
        r_label = item0.get("name_zh") or item0.get("name", "")
        parts.append(f"{t0.get('region') or t0.get('title')} #1：《{r_label[:34]}》")
        if item0.get("url"):
            cites.append({"source": t0.get("title", ""), "url": item0["url"], "title": r_label})
        for t in retail_trends[:2]:
            for row in (t.get("items") or [])[:3]:
                top_rows.append({
                    "name": row.get("name", ""),
                    "name_zh": row.get("name_zh", ""),
                    "url": row.get("url", ""),
                    "platform": t.get("region") or t.get("title", ""),
                    "_source_group": t.get("title", ""),
                    "_metric_note": f"#{row.get('rank')} · {row.get('meta', '')}",
                })

    if not parts:
        return "公开榜单暂未返回有效条目，以下判断基于行业资讯。", [], []
    return "；".join(parts) + "（榜单仅作渠道/众筹对照，不等于全市场总量）。", _dedupe_cites(cites), top_rows


def build_gtm_for_category(
    category_id: str,
    cat_data: dict[str, Any],
    cat_rankings: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Build concise 5-layer GTM analysis (`decision`, `demand`, `competitor`, `channel`, `brands`)."""
    if category_id not in ("furniture", "boardgame"):
        return None

    items = list(cat_data.get("items") or [])
    for it in items:
        if "topic" not in it:
            tid, tlbl = classify_item_topic(category_id, str(it.get("title") or ""), str(it.get("summary") or ""))
            it["topic"] = tid
            it["topic_label"] = tlbl

    snapshot_text, snapshot_cites, top_market_rows = _market_snapshot(category_id, cat_rankings)

    demand_items = [i for i in items if i.get("topic") in ("market", "report", "review")]
    competitor_items = [i for i in items if i.get("topic") in ("brand", "product", "crowdfunding")]
    channel_items = [i for i in items if i.get("topic") in ("market", "report", "expo", "regulation")]
    opportunity_items = [
        i
        for i in items
        if i.get("topic") in ("product", "crowdfunding", "brand", "expo")
        and not _NEGATIVE_RE.search(f"{i.get('title', '')} {i.get('summary', '')}")
    ]
    threat_items = [
        i
        for i in items
        if i.get("topic") == "regulation"
        or bool(_NEGATIVE_RE.search(f"{i.get('title', '')} {i.get('summary', '')}"))
    ]

    def build_layer(section: str, pool: list[dict[str, Any]], fallback_action: str, extra_cites: list[dict[str, Any]], extra_note: str = "") -> dict[str, Any]:
        themes = _infer_themes(category_id, pool)
        anchors = _rank_items(pool, 3)
        cites = _dedupe_cites([{"source": a.get("source"), "url": a.get("url"), "title": _zh_title(a)} for a in anchors] + extra_cites)
        theme_names = "、".join(t[0] for t in themes[:3]) if themes else "综合动态"
        headline = f"{_GTM_SECTION_LABELS[section]}：提取 {len(pool)} 条信号，集中在{theme_names}。"
        detail_text = extra_note.strip()
        if not detail_text and anchors:
            detail_text = "优先复核：" + "；".join(f"《{_zh_title(a)[:40]}》" for a in anchors[:2]) + "。"
        if not detail_text:
            detail_text = f"本期未提取到归入「{_GTM_SECTION_LABELS[section]}」层的有效信号。"
        recs: list[dict[str, Any]] = []
        if themes:
            t_name, t_action, _ = themes[0]
            recs.append({"priority": "P1", "timeline": "本周", "title": f"围绕「{t_name}」落实本周动作", "action": t_action, "reason": f"该主题在{ _GTM_SECTION_LABELS[section] }出现频次最高。", "citations": cites[:2]})
        if anchors:
            recs.append({"priority": "P1", "timeline": "本周", "title": f"复核《{_zh_title(anchors[0])[:32]}》", "action": fallback_action, "reason": f"高权重信源（{anchors[0].get('source', '')} / {anchors[0].get('tier', '')}）。", "citations": _dedupe_cites([{"source": anchors[0].get("source"), "url": anchors[0].get("url"), "title": _zh_title(anchors[0])}])})
        if section in ("decision", "channel") and snapshot_cites:
            recs.append({"priority": "P2", "timeline": "本月", "title": "交叉校验公开市场榜单", "action": "将公开零售/众筹头部榜与内部毛利、定价及交付能力对照，避免单纯追热点。", "reason": snapshot_text, "citations": snapshot_cites[:2]})
        evidence = [
            {
                "title": _zh_title(a),
                "title_orig": a.get("title", ""),
                "summary": _zh_summary(a),
                "source": a.get("source", ""),
                "tier": a.get("tier", ""),
                "url": a.get("url", ""),
                "impact": "high" if (a.get("priority") == "P0" or a.get("topic") == "regulation") else "medium",
                "topic_label": a.get("topic_label", ""),
            }
            for a in _rank_items(pool, 6)
        ]
        return {
            "id": section,
            "label": _GTM_SECTION_LABELS[section],
            "headline": headline,
            "detail": detail_text,
            "recommendations": recs[:3],
            "citations": cites,
            "evidence": evidence,
        }

    decision_pool = opportunity_items + [t for t in threat_items if t not in opportunity_items]
    decision_detail_parts = [f"识别 {len(opportunity_items)} 条机会线索与 {len(threat_items)} 条风险/合规线索"]
    top_opportunities = _rank_items(opportunity_items, 2)
    top_threats = _rank_items(threat_items, 2)
    if top_opportunities:
        decision_detail_parts.append(
            "优先机会：" + "；".join(f"《{_zh_title(item)[:38]}》" for item in top_opportunities)
        )
    if top_threats:
        decision_detail_parts.append(
            "优先风险：" + "；".join(f"《{_zh_title(item)[:38]}》" for item in top_threats)
        )
    decision_layer = build_layer(
        "decision",
        decision_pool,
        "针对头部机会与风险信号指定责任人与截止日期，完成合规、定价或选品复核。",
        snapshot_cites,
        "；".join(decision_detail_parts) + "。",
    )
    demand_layer = build_layer("demand", demand_items, "将其提炼为可验证的价格带、渠道或受众假设，做小规模对照验证。", [])
    competitor_layer = build_layer("competitor", competitor_items, "录入竞品动态跟踪表，标注价格带、上市节奏与关键渠道。", [])
    channel_layer = build_layer("channel", channel_items, "核对渠道政策、展会档期或关税时间表，更新采购与运营排期。", snapshot_cites, snapshot_text)

    brands_evidence = [
        {
            "title": row.get("name_zh") or row.get("name", ""),
            "title_orig": row.get("name", ""),
            "summary": row.get("_metric_note") or row.get("meta", ""),
            "source": row.get("_source_group") or row.get("platform", ""),
            "tier": "TOP10",
            "url": row.get("url", ""),
            "impact": "medium",
            "topic_label": "市场榜单",
        }
        for row in top_market_rows[:8]
    ]
    brands_layer = {
        "id": "brands",
        "label": "公开市场 TOP10",
        "headline": f"公开市场 TOP10：{snapshot_text}",
        "detail": "汇总已接入的电商/众筹榜单及海外零售实时排位，便于快速核对头部价格带与玩家反馈。",
        "recommendations": [
            {
                "priority": "P1",
                "timeline": "本周",
                "title": "对照榜首单品复核选品与定价",
                "action": "从公开榜单前 5 名提炼主价格带、材质/机制卖点及差评痛点，更新本周竞品对比库。",
                "reason": snapshot_text,
                "citations": snapshot_cites[:3],
            }
        ],
        "citations": snapshot_cites,
        "evidence": brands_evidence,
    }

    return {
        "note": "基于公开资讯与已接入市场榜单自动生成，动作建议需结合业务成本与原出处复核执行。",
        "market_snapshot": snapshot_text,
        "layers": [decision_layer, demand_layer, competitor_layer, channel_layer, brands_layer],
    }


def build_gtm_for_digest(digest: dict[str, Any], rankings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build `{category_id: gtm_payload}` for furniture & boardgame without mutating required digest schema."""
    rk = rankings or {}
    out: dict[str, Any] = {}
    for cid in ("furniture", "boardgame"):
        cdata = (digest.get("categories") or {}).get(cid)
        if isinstance(cdata, dict):
            built = build_gtm_for_category(cid, cdata, rk.get(cid))
            if built:
                out[cid] = built
    return out
