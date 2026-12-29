#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""InsureAI Intelligence Data Contract."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import ARTIFACTS, ROOT
INTEL = ARTIFACTS / "intelligence.json"
CONTRACT_VERSION = 1
# v8：决策卡新增 context 六要素 + decisions_by_role 八角色分组（P1-2）。
EXPECTED_VERSION = 8

# Single source of truth for versioned pipeline artifacts. Generators and the
# validation script both read from this map, so a version bump in a generator
# can never silently drift out of sync with the pipeline's contract gate.
ARTIFACT_VERSIONS = {
    "claims.json": 3,
    "knowledge_graph.json": 3,
    "decision_stability.json": 1,
    "decision_history.json": 1,
    "decision_credibility.json": 3,
    "daily_risk_radar.json": 4,
    "owner_risk_view.json": 2,
    "trend_attribution.json": 1,
    "radar.json": 2,
    "review_queue.json": 3,
    "change_impact.json": 1,
    "audit_ledger.json": 1,
    "feedback_attribution.json": 1,
    "module_health.json": 1,
    "module_health_trend.json": 1,
    "optimization_backlog.json": 3,
    "optimization_backlog_history.json": 2,
}

# Single source of truth for the production release channel and cross-artifact
# schema identities. Generators, the production workflow, and release provenance
# all read from here, so a channel/schema rename in a generator can never drift
# out of sync with the CI contract gates.
RELEASE_CHANNEL = "cloudflare_workers"

SCHEMA_VERSIONS = {
    "release_manifest": 1,
    "release_provenance": 1,
    "release_provenance_schema": "release-provenance-v1",
    "audit_ledger_schema": "audit-ledger-v1",
}

# Single source of truth for the 4-tier source authority hierarchy.
# source_tiers.py maps domain/source_type onto these tiers; trust.py,
# claims.py and intelligence.py all weight by these values, so a tier
# re-definition can never drift across scoring modules.
SOURCE_TIERS = {
    1: {"label": "监管/政府/交易所/公司公告/法院", "authority": 95, "trust_weight": 1.0},
    2: {"label": "国际通讯社/权威财经媒体", "authority": 82, "trust_weight": 0.8},
    3: {"label": "行业媒体/专业研究机构", "authority": 68, "trust_weight": 0.55},
    4: {"label": "博客/转载/聚合/社交媒体", "authority": 40, "trust_weight": 0.3},
}

EVENT_REQUIRED = {"event_id", "title", "event_type", "entities", "topic", "published_at", "source_count", "article_count", "article_ids", "scores", "insight", "trust", "claims"}
SCORE_KEYS = {"relevance", "impact", "novelty", "actionability", "confidence", "intelligence_score"}

# 八角色行动映射与决策上下文六要素。定义在契约层，decision.py 反向引用；
# 契约是数据的形状，决策引擎只是这些形状的生产者，不能让契约依赖业务实现。
ROLE_ACTIONS = {
    "executive": {"acquisition": "评估战略与资本影响", "regulatory": "检查监管暴露与经营影响", "capital": "复核资本配置与竞争格局", "market_entry": "评估市场与竞争响应"},
    "product": {"product": "评估产品机会、条款与定价影响", "regulatory": "检查产品合规与审批路径", "market_entry": "评估竞争产品与渠道响应"},
    "underwriting": {"claims_loss": "复核风险假设、核保规则与损失暴露", "rating": "复核风险评级与承保边界", "regulatory": "检查核保规则的监管影响"},
    "actuarial": {"claims_loss": "复核损失趋势、赔付假设与定价影响", "rating": "复核风险分层与资本假设", "capital": "评估资本与偿付能力影响", "market_entry": "评估市场变化对假设的影响"},
    "investment": {"capital": "评估资本流向与投资影响", "acquisition": "关注交易估值与资本结构", "rating": "复核信用风险变化", "regulatory": "检查监管约束对资产配置的影响"},
    "technology": {"product": "评估技术能力与系统优先级", "market_entry": "评估数字渠道和技术竞争变化", "regulatory": "检查数据、AI 与系统治理影响"},
    "claims": {"claims_loss": "复核理赔流程、损失趋势与资源配置", "product": "检查理赔条款与客户体验影响", "regulatory": "检查理赔合规要求"},
    "distribution": {"market_entry": "评估渠道竞争与客户触达变化", "product": "评估产品渠道适配", "regulatory": "检查销售与分销合规影响"},
}
CONTEXT_FIELDS = ("business_impact", "affected_functions", "potential_opportunity", "potential_risk", "what_to_monitor", "recommended_next_step")

def _sha(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]

def _decision_errors(decision: dict, where: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(decision, dict):
        return [f"{where} must be a dict"]
    for key in ("event_id", "urgency", "guardrail"):
        if not decision.get(key):
            errors.append(f"{where} missing: {key}")
    if decision.get("urgency") not in {"now", "soon", "watch"}:
        errors.append(f"{where} invalid urgency: {decision.get('urgency')}")
    context = decision.get("context") or {}
    for field in CONTEXT_FIELDS:
        if not context.get(field):
            errors.append(f"{where} missing context: {field}")
    return errors


def validate(data: dict) -> list[str]:
    errors: list[str] = []
    if data.get("version") != EXPECTED_VERSION:
        errors.append(f"unsupported intelligence version: {data.get('version')}")
    events = data.get("events")
    if not isinstance(events, list) or not events:
        errors.append("events must be a non-empty list")
        return errors
    seen = set()
    for idx, event in enumerate(events):
        missing = EVENT_REQUIRED - set(event)
        if missing:
            errors.append(f"event[{idx}] missing: {sorted(missing)}")
        event_id = event.get("event_id")
        if not event_id or event_id in seen:
            errors.append(f"event[{idx}] invalid/duplicate event_id: {event_id}")
        seen.add(event_id)
        scores = event.get("scores") or {}
        missing_scores = SCORE_KEYS - set(scores)
        if missing_scores:
            errors.append(f"event[{idx}] missing scores: {sorted(missing_scores)}")
        for key in SCORE_KEYS:
            if key in scores and not isinstance(scores[key], (int, float)):
                errors.append(f"event[{idx}] score {key} is not numeric")
        claims = event.get("claims") or {}
        if not isinstance(claims.get("claims"), list):
            errors.append(f"event[{idx}] claims.claims must be a list")
        trust = event.get("trust") or {}
        if trust.get("level") not in {"high", "medium", "low"}:
            errors.append(f"event[{idx}] invalid trust level: {trust.get('level')}")
    decisions = data.get("decisions") or []
    if not isinstance(decisions, list):
        errors.append("decisions must be a list")
    else:
        for idx, decision in enumerate(decisions):
            errors.extend(_decision_errors(decision, f"decision[{idx}]"))
    by_role = data.get("decisions_by_role")
    if not isinstance(by_role, dict) or not by_role:
        errors.append("decisions_by_role must be a non-empty dict")
    else:
        for role, rows in by_role.items():
            if role not in ROLE_ACTIONS:
                errors.append(f"decisions_by_role unknown role: {role}")
                continue
            if not isinstance(rows, list):
                errors.append(f"decisions_by_role[{role}] must be a list")
                continue
            for idx, decision in enumerate(rows):
                errors.extend(_decision_errors(decision, f"decisions_by_role[{role}][{idx}]"))
    temporal = data.get("temporal") or {}
    if not isinstance(temporal.get("topic_signals"), list):
        errors.append("temporal.topic_signals must be a list")
    if not isinstance(temporal.get("entity_momentum"), list):
        errors.append("temporal.entity_momentum must be a list")
    return errors

def attach_contract(data: dict) -> dict:
    errors = validate(data)
    if errors:
        raise ValueError("; ".join(errors[:20]))
    data["data_contract"] = {
        "schema_version": CONTRACT_VERSION,
        "intelligence_version": data.get("version"),
        "producer": "insureai-intelligence-pipeline",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "components": {
            "events": _sha(data.get("events", [])),
            "trust": _sha(data.get("trust_stats", {})),
            "claims": _sha(data.get("claim_stats", {})),
            "temporal": _sha(data.get("temporal", {})),
            "decisions": _sha(data.get("decisions", [])),
            "decisions_by_role": _sha(data.get("decisions_by_role", {})),
            "radar": _sha(data.get("radar", {})),
        },
        "counts": {
            "events": len(data.get("events", [])),
            "decisions": len(data.get("decisions", [])),
            "decision_roles": len(data.get("decisions_by_role", {})),
            "topic_signals": len(data.get("temporal", {}).get("topic_signals", [])),
            "entity_momentum": len(data.get("temporal", {}).get("entity_momentum", [])),
        },
    }
    return data

def main() -> None:
    data = json.loads(INTEL.read_text(encoding="utf-8"))
    attach_contract(data)
    INTEL.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Data contract validated: schema", CONTRACT_VERSION)

if __name__ == "__main__":
    main()
