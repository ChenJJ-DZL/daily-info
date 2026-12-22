"""Rule-based GTM synthesis from translated news and public market rankings."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

UTC = timezone.utc

SECTION_LABELS = {
    "decision": "决策清单",
    "demand": "需求信号",
    "competitor": "竞品动作",
    "channel": "渠道与供给",
    "brands": "公开市场 TOP10",
}

IMPACT_ORDER = {"high": 0, "medium": 1, "low": 2}

THEME_RULES = {
    "furniture": [
        (
            "床垫/寝具",
            r"mattress|bedding|pillow|sleep|sheet set|床垫|寝具|枕|睡眠|床品",
            "把床垫/寝具信号转成两周内的内容选题、门店陈列或电商页面测试。",
        ),
        (
            "地产/家居需求",
            r"housing|mortgage|home sales|construction|interest rate|housing start|地产|住房|房贷|利率|住宅|成交",
            "先核对利率、住房成交与耐用品需求的最新数据，再调整备货和促销节奏。",
        ),
        (
            "新品/设计",
            r"collection|launch|unveil|new product|showroom|design|新品|设计|系列|发布|亮相",
            "核对新品价格带、渠道与供应能力，判断是否跟进或纳入选品。",
        ),
        (
            "渠道/零售",
            r"retail|retailer|store|sales|e-commerce|amazon|渠道|零售|门店|电商|销售",
            "跟踪平台榜单与竞品价格，更新本周渠道动作和促销清单。",
        ),
        (
            "法规/成本",
            r"recall|safety|tariff|compliance|lawsuit|regulation|召回|关税|合规|法规|诉讼",
            "核对适用市场、生效日期、检测/召回要求和成本影响，指定负责人完成预案。",
        ),
    ],
    "boardgame": [
        (
            "众筹/大作",
            r"kickstarter|gamefound|crowdfund|backer|pledge|众筹|募资|支持者|头部项目",
            "把头部众筹项目加入竞品池，核对募资额、支持者、交付周期与零售转化风险。",
        ),
        (
            "新品/扩充",
            r"expansion|edition|booster|new game|announce|unveil|reveal|新品|扩充|新版|卡牌|模型",
            "跟踪新品/扩充的定价、预购与渠道，判断是否存在联名、分销或内容跟进机会。",
        ),
        (
            "零售/渠道",
            r"retail|store|sales|market|shop|amazon|零售|门店|渠道|市场|畅销",
            "结合公开零售榜与评论量识别热销品类，评估选品与渠道动作。",
        ),
        (
            "法规/争议",
            r"recall|safety|lawsuit|dispute|controversy|tariff|ban|召回|法规|争议|诉讼|关税",
            "跟进规则变化或争议对发行、渠道和社区口碑的风险，必要时调整合作与沟通口径。",
        ),
        (
            "评测/社区",
            r"review|preview|playtest|community|impression|评测|试玩|社区|口碑",
            "提炼评测中的高频好评与差评点，形成产品改进、选品或传播建议。",
        ),
    ],
}

NEGATIVE_RE = re.compile(
    r"\b(?:recall|lawsuit|dispute|controversy|tariff|ban|layoff|decline|fall|delay|cancel|refund)\b|"
    r"召回|诉讼|争议|关税|禁令|裁员|下降|延迟|取消|退款|风险",
    re.I,
)


def iso_now(now: datetime) -> str:
    return now.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def display_title(item: Dict[str, Any]) -> str:
    return item.get("titleZh") or item.get("title") or ""


def display_summary(item: Dict[str, Any]) -> str:
    return item.get("summaryZh") or item.get("summary") or ""


def item_citation(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "sourceName": item.get("sourceName", ""),
        "sourceNameZh": item.get("sourceNameZh") or item.get("sourceName", ""),
        "sourceUrl": item.get("sourceUrl", ""),
    }


def infer_themes(board: str, items: List[Dict[str, Any]]) -> List[Tuple[str, str, List[Dict[str, Any]]]]:
    results = []
    for label, pattern, action in THEME_RULES.get(board, []):
        regex = re.compile(pattern, re.I)
        matched = []
        for item in items:
            text = " ".join(
                [
                    item.get("title", ""),
                    item.get("titleZh", ""),
                    item.get("summary", ""),
                    item.get("summaryZh", ""),
                    item.get("details", ""),
                ]
            )
            if regex.search(text):
                matched.append(item)
        if matched:
            results.append((label, action, matched))
    results.sort(key=lambda row: (-len(row[2]), row[0]))
    return results


def top_items(items: List[Dict[str, Any]], limit: int = 3) -> List[Dict[str, Any]]:
    return sorted(
        items,
        key=lambda item: (
            0 if item.get("importance") == "must" else 1,
            -(datetime.fromisoformat((item.get("publishedAt") or "").replace("Z", "+00:00")).timestamp())
            if item.get("publishedAt")
            else 0,
        ),
    )[:limit]


def dedupe_citations(citations: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    seen = set()
    output = []
    for citation in citations:
        url = citation.get("sourceUrl")
        if not url or url in seen:
            continue
        seen.add(url)
        output.append(citation)
        if len(output) >= limit:
            break
    return output


def market_snapshot(board: str, rankings: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    rows = rankings.get("rows", []) if isinstance(rankings, dict) else []
    retail = [row for row in rows if row.get("listKey") == "retail_rank"]
    crowdfunding = [row for row in rows if row.get("listKey") == "crowdfunding"]
    if not retail and not crowdfunding:
        return "公开榜单本期未返回有效数据，以下判断仅基于资讯线索。", [], []
    parts = []
    citations = []
    top_rows = []
    if retail:
        row = retail[0]
        top_rows.append(row)
        parts.append(
            f"零售榜首位为《{row.get('titleZh') or row.get('title')}》（{row.get('rankText')}）"
        )
        citations.append(
            {
                "sourceName": row.get("sourceName", "Amazon"),
                "sourceNameZh": row.get("sourceNameZh") or row.get("sourceName", "Amazon"),
                "sourceUrl": row.get("sourceUrl", ""),
            }
        )
    if crowdfunding:
        row = crowdfunding[0]
        top_rows.append(row)
        parts.append(
            f"Kickstarter 过去 365 天榜首为《{row.get('titleZh') or row.get('title')}》，"
            f"公开募资 US${row.get('pledgedUsd') or 0:,.0f}、{row.get('backersCount') or 0:,} 名支持者"
        )
        citations.append(
            {
                "sourceName": row.get("sourceName", "Kickstarter"),
                "sourceNameZh": row.get("sourceNameZh") or row.get("sourceName", "Kickstarter"),
                "sourceUrl": row.get("sourceUrl", ""),
            }
        )
    return "；".join(parts) + "。公开榜单反映平台热度或募资，不代表全市场销量/GMV。", citations, top_rows


def make_recommendation(
    priority: str,
    timeline: str,
    title: str,
    action: str,
    reason: str,
    citations: List[Dict[str, Any]],
) -> Dict[str, Any]:
    return {
        "priority": priority,
        "timeline": timeline,
        "title": title,
        "action": action,
        "reason": reason,
        "citations": dedupe_citations(citations, 3),
    }


def build_gtm(
    board: str,
    items: List[Dict[str, Any]],
    rankings: Dict[str, Any],
    now: datetime,
) -> Dict[str, Any]:
    if board not in ("furniture", "boardgame"):
        return {}
    snapshot_text, snapshot_cites, top_market_rows = market_snapshot(board, rankings)

    def select(predicate) -> List[Dict[str, Any]]:
        return [item for item in items if predicate(item)]

    demand_items = select(lambda item: item.get("category") in {"market", "report"})
    competitor_items = select(lambda item: item.get("category") in {"brand", "product", "crowdfunding"})
    channel_items = select(lambda item: item.get("category") in {"market", "report", "expo", "regulation"})
    opportunity_items = select(
        lambda item: item.get("category") in {"product", "crowdfunding", "brand"}
        and not NEGATIVE_RE.search(f"{item.get('title', '')} {item.get('summary', '')}")
    )
    threat_items = select(
        lambda item: item.get("category") == "regulation"
        or bool(NEGATIVE_RE.search(f"{item.get('title', '')} {item.get('summary', '')}"))
    )

    layers: Dict[str, Dict[str, Any]] = {}
    rows: List[Dict[str, Any]] = []

    def layer_summary(
        section: str,
        selected: List[Dict[str, Any]],
        focus_phrase: str,
        extra_citations: List[Dict[str, Any]],
        extra_note: str = "",
    ) -> Dict[str, Any]:
        themes = infer_themes(board, selected)
        theme_labels = [theme[0] for theme in themes[:3]]
        anchors = top_items(selected, 3)
        citations = dedupe_citations(
            [item_citation(item) for item in anchors] + extra_citations, 5
        )
        headline = (
            f"{SECTION_LABELS[section]}：本期提取 {len(selected)} 条相关信号，"
            f"主要集中在{'、'.join(theme_labels) if theme_labels else '分散主题'}。"
        )
        detail_parts = []
        if anchors:
            detail_parts.append(
                "优先复核：" + "；".join(display_title(item) for item in anchors[:2]) + "。"
            )
        if extra_note:
            detail_parts.append(extra_note)
        recommendations = []
        if themes:
            top_theme, theme_action, _matched = themes[0]
            recommendations.append(
                make_recommendation(
                    "P1",
                    "本周",
                    f"围绕「{top_theme}」形成本周动作",
                    theme_action,
                    f"{top_theme} 是本层出现最多的主题。",
                    citations,
                )
            )
        if anchors:
            recommendations.append(
                make_recommendation(
                    "P1",
                    "本周",
                    f"复盘「{display_title(anchors[0])}」",
                    focus_phrase,
                    "该条在重要性、信源权重和时效排序中靠前。",
                    [item_citation(anchors[0])],
                )
            )
        if section in ("decision", "channel"):
            recommendations.append(
                make_recommendation(
                    "P2",
                    "本月",
                    "把公开榜单纳入周度市场校验",
                    "将 Amazon 平台榜与 Kickstarter 公开募资数据与内部选品/定价判断交叉验证；不要将平台排名直接当作全市场销量。",
                    snapshot_text,
                    snapshot_cites,
                )
            )
        if len(recommendations) < 3 and top_market_rows:
            market_row = top_market_rows[0]
            recommendations.append(
                make_recommendation(
                    "P2",
                    "本周",
                    f"对榜首信号《{market_row.get('titleZh') or market_row.get('title')}》做二次核验",
                    "核对价格带、渠道、评论量或众筹支持者结构，判断是否值得进入选品/竞品池。",
                    "公开榜单提供可复核的头部信号。",
                    [
                        {
                            "sourceName": market_row.get("sourceName", ""),
                            "sourceNameZh": market_row.get("sourceNameZh") or market_row.get("sourceName", ""),
                            "sourceUrl": market_row.get("sourceUrl", ""),
                        }
                    ],
                )
            )
        return {
            "label": SECTION_LABELS[section],
            "headline": headline,
            "detail": " ".join(detail_parts),
            "recommendations": recommendations,
            "citations": citations,
            "updatedAt": iso_now(now),
        }

    demand_summary = layer_summary(
        "demand",
        demand_items,
        "把该信号转成可验证的价格带、人群或渠道假设，再做小样本验证。",
        [],
    )
    competitor_summary = layer_summary(
        "competitor",
        competitor_items,
        "把该竞品动作写入跟踪表，记录发布时间、价格、渠道和后续反馈。",
        [],
    )
    channel_summary = layer_summary(
        "channel",
        channel_items,
        "核对本条渠道/展会/法规信号的时间表，并更新报价、上架或合规清单。",
        snapshot_cites,
        snapshot_text,
    )

    decision_selected = opportunity_items + threat_items
    decision_summary = layer_summary(
        "decision",
        decision_selected,
        "为最高优先级机会或威胁指定负责人、截止时间和验证指标，避免只停留在阅读层。",
        snapshot_cites,
        snapshot_text,
    )
    opportunity_titles = [display_title(item) for item in top_items(opportunity_items, 3)]
    threat_titles = [display_title(item) for item in top_items(threat_items, 3)]
    decision_summary["headline"] = (
        f"决策清单：本期识别 {len(opportunity_items)} 条机会线索与 {len(threat_items)} 条风险线索。"
        + (f"机会侧重点：{'；'.join(opportunity_titles[:2])}。" if opportunity_titles else "")
        + (f"风险侧重点：{'；'.join(threat_titles[:2])}。" if threat_titles else "")
    )
    extra_recommendations = []
    if opportunity_items:
        top_opportunity = top_items(opportunity_items, 1)[0]
        extra_recommendations.append(
            make_recommendation(
                "P1",
                "本周",
                "验证机会线索",
                f"围绕「{display_title(top_opportunity)}」核对原文中的规模、价格与渠道信息，决定是否进入小规模测试。",
                "该条属于本期优先机会线索。",
                [item_citation(top_opportunity)],
            )
        )
    if threat_items:
        top_threat = top_items(threat_items, 1)[0]
        extra_recommendations.append(
            make_recommendation(
                "P1",
                "本周",
                "缓释风险线索",
                f"围绕「{display_title(top_threat)}」核对适用市场、生效时间、成本或合规影响，形成负责人和截止时间明确的预案。",
                "该条属于本期优先风险线索。",
                [item_citation(top_threat)],
            )
        )
    decision_summary["recommendations"] = (
        extra_recommendations + decision_summary["recommendations"]
    )[:4]
    layers["decision"] = decision_summary
    layers["demand"] = demand_summary
    layers["competitor"] = competitor_summary
    layers["channel"] = channel_summary

    def add_item_rows(section: str, selected: List[Dict[str, Any]], predicate_kind: str) -> None:
        themes = infer_themes(board, selected)
        theme_action = themes[0][1] if themes else "回到原始来源复核并更新跟踪表。"
        for item in top_items(selected, 10):
            kind = predicate_kind
            if section == "decision":
                kind = "threat" if item in threat_items and item not in opportunity_items else "opportunity"
            rows.append(
                {
                    "kind": kind,
                    "section": section,
                    "impact": "high"
                    if item.get("category") == "regulation" or item.get("importance") == "must"
                    else "medium",
                    "name": display_title(item),
                    "nameOriginal": item.get("title", ""),
                    "conclusion": display_summary(item),
                    "conclusionOriginal": item.get("summary", ""),
                    "action": theme_action,
                    "basis": f"公开资讯：{item.get('sourceNameZh') or item.get('sourceName')}，{str(item.get('publishedAt', ''))[:10]}",
                    "sourceName": item.get("sourceName", ""),
                    "sourceNameZh": item.get("sourceNameZh") or item.get("sourceName", ""),
                    "sourceUrl": item.get("sourceUrl", ""),
                    "sourceTier": item.get("sourceTier", ""),
                    "updatedAt": item.get("publishedAt"),
                    "imageUrl": item.get("imageUrl", ""),
                }
            )

    add_item_rows("demand", demand_items, "demand_heat")
    add_item_rows("competitor", competitor_items, "competitor_launch")
    add_item_rows("channel", channel_items, "channel_landscape")
    add_item_rows("decision", decision_selected, "opportunity")

    ranking_rows = rankings.get("rows", []) if isinstance(rankings, dict) else []
    if board == "boardgame":
        brand_source = [row for row in ranking_rows if row.get("listKey") == "crowdfunding"][:10]
        brand_kind = "platform"
        brand_action = "将头部众筹项目纳入竞品/选题池，核对募资额、支持者、交付周期与零售转化风险。"
    else:
        brand_source = [row for row in ranking_rows if row.get("listKey") == "retail_rank"][:10]
        brand_kind = "furniture_brand"
        brand_action = "把零售榜头部单品纳入选品/竞品跟踪，核对价格带、评论量与渠道表现。"
    for row in brand_source:
        rows.append(
            {
                "kind": "crowdfunding_top" if board == "boardgame" else "retail_top",
                "section": "brands",
                "impact": "medium",
                "name": row.get("titleZh") or row.get("title", ""),
                "nameOriginal": row.get("titleOriginal") or row.get("title", ""),
                "conclusion": row.get("basis", ""),
                "conclusionOriginal": row.get("summaryOriginal", ""),
                "action": brand_action,
                "basis": f"公开榜单：{row.get('sourceNameZh') or row.get('sourceName', '')}",
                "sourceName": row.get("sourceName", ""),
                "sourceNameZh": row.get("sourceNameZh") or row.get("sourceName", ""),
                "sourceUrl": row.get("sourceUrl", ""),
                "sourceTier": "primary",
                "updatedAt": row.get("fetchedAt"),
                "imageUrl": row.get("imageUrl", ""),
            }
        )
    brand_headline = (
        f"公开市场 TOP10：{snapshot_text}"
        if brand_source
        else "公开市场 TOP10：本期榜单未返回有效数据。"
    )
    layers["brands"] = {
        "label": "公开市场 TOP10",
        "headline": brand_headline,
        "detail": (
            "该层以 Amazon 平台榜或 Kickstarter 公开募资额排序，明确标注为平台热度/募资信号，"
            "不冒充全市场品牌或销量排名。"
        ),
        "recommendations": [
            make_recommendation(
                "P1",
                "本周",
                "将 TOP10 转成竞品/选品观察清单",
                brand_action,
                "榜单来自公开平台页面和月度众筹快照，可逐条点击复核。",
                snapshot_cites,
            )
        ],
        "citations": dedupe_citations(
            snapshot_cites
            + [
                {
                    "sourceName": row.get("sourceName", ""),
                    "sourceNameZh": row.get("sourceNameZh") or row.get("sourceName", ""),
                    "sourceUrl": row.get("sourceUrl", ""),
                }
                for row in brand_source[:3]
            ],
            5,
        ),
        "updatedAt": iso_now(now),
    }

    return {
        "tier": "gtm_analysis",
        "note": (
            "GTM 看板由公开资讯与公开榜单自动汇总，包含分层总结与建议动作；"
            "建议需由负责人回到原始来源复核后执行，不构成投资或采购结论。"
        ),
        "marketSnapshot": snapshot_text,
        "layers": layers,
        "rows": rows,
    }
