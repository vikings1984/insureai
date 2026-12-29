#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Human-in-the-loop review queue for InsureAI intelligence."""
from __future__ import annotations
import json
from pathlib import Path
from governance.trend_attribution import build_attribution
from core.contract import ARTIFACT_VERSIONS
from core.paths import ARTIFACTS, ROOT
INTEL = ARTIFACTS / 'intelligence.json'
QUEUE = ARTIFACTS / 'review_queue.json'
COUNTERFACTUAL = ARTIFACTS / 'counterfactual.json'
CHANGE_IMPACT = ARTIFACTS / 'change_impact.json'
EVIDENCE_AVAILABILITY = ARTIFACTS / 'evidence_availability.json'
TREND_ATTRIBUTION = ARTIFACTS / 'trend_attribution.json'

def _priority(event, decision, counterfactual=None, impact=None, evidence_availability=None, trend_attribution=None):
    score = int(event.get('scores', {}).get('intelligence_score') or 0); trust = (event.get('trust') or {}).get('level', 'low'); priority = 20
    if score >= 85: priority += 20
    if trust == 'low': priority += 25
    elif trust == 'medium': priority += 10
    if (event.get('trust') or {}).get('conflict'): priority += 30
    if float((event.get('claims') or {}).get('coverage') or 0) < 80: priority += 20
    conflicted_claims = sum(1 for x in (event.get('claims') or {}).get('claims', []) if x.get('verification_status') == 'conflicted')
    if conflicted_claims: priority += 40
    if decision and decision.get('urgency') == 'now' and trust != 'high': priority += 30
    if counterfactual and counterfactual.get('changed'): priority += 15
    if impact and impact.get('impact') in {'judgement_changed','event_set_changed'}:
        priority += {'low': 0, 'medium': 10, 'high': 30}.get(impact.get('risk'), 0)
    level = (evidence_availability or {}).get('level')
    if level == 'unavailable': priority += 20
    elif level == 'low': priority += 15
    elif level == 'medium': priority += 5
    classification = (trend_attribution or {}).get('classification')
    priority += {
        'persistent_worsening': 20, 'regressed': 20, 'single_spike': -10,
        'recovering': -5, 'recovered': -10, 'stable': -5, 'baseline': 0,
    }.get(classification, 0)
    return max(0, min(priority, 100))

def _candidate_reasons(event, decision, temporal, counterfactual, impact=None, evidence_availability=None, trend_attribution=None):
    reasons=[]; trust=event.get('trust') or {}; claims=event.get('claims') or {}; scores=event.get('scores') or {}
    if trust.get('conflict'): reasons.append({'type':'conflict','reason':'trust layer detected source conflict'})
    if float(claims.get('coverage') or 0) < 80: reasons.append({'type':'evidence','reason':f"claim evidence coverage={claims.get('coverage', 0)}"})
    conflicted = [x for x in claims.get('claims', []) if x.get('verification_status') == 'conflicted']
    if conflicted: reasons.append({'type':'claim_conflict','reason':f"{len(conflicted)} 条命题存在支持/矛盾证据冲突，需人工裁决"})
    if trust.get('level') == 'low' and int(scores.get('intelligence_score') or 0) >= 80: reasons.append({'type':'evidence','reason':'high-value event has low trust'})
    if decision and decision.get('urgency') == 'now' and trust.get('level') != 'high': reasons.append({'type':'decision','reason':'now recommendation without high trust'})
    signal=next((x for x in (temporal or {}).get('topic_signals', []) if x.get('topic') == event.get('topic')), None)
    if signal and signal.get('phase') in {'accelerating','forming'} and int(signal.get('current_period_count') or 0) < 3: reasons.append({'type':'trend','reason':'trend phase has fewer than 3 current-period events'})
    if int(event.get('article_count') or 0) == 1 and int(scores.get('intelligence_score') or 0) >= 80: reasons.append({'type':'event_cluster','reason':'high-impact single-article event; review cluster boundary'})
    if counterfactual and counterfactual.get('changed'): reasons.append({'type':'counterfactual','reason':f"decision changes when {counterfactual.get('scenario')} is removed"})
    if impact and impact.get('impact') in {'judgement_changed','event_set_changed'}: reasons.append({'type':'change_impact','reason':f"downstream judgement changed; risk={impact.get('risk','unknown')}"})
    level = (evidence_availability or {}).get('level')
    if level in {'low','unavailable'}: reasons.append({'type':'input_quality','reason':(evidence_availability or {}).get('reason','evidence availability is limited')})
    if trend_attribution:
        classification = trend_attribution.get('classification')
        if classification in {'persistent_worsening','regressed'}:
            reasons.append({'type':'trend_persistence','reason':trend_attribution.get('reason','persistent module deterioration')})
        elif classification == 'single_spike':
            reasons.append({'type':'trend_noise_guard','reason':trend_attribution.get('reason','single-period spike; persistence not established')})
    return reasons

def build_review_queue(data, counterfactual_cases=None, impact_cases=None, evidence_availability=None, trend_attribution=None):
    decisions={str(x.get('event_id')):x for x in data.get('decisions',[]) if x.get('event_id')}; temporal=data.get('temporal') or {}; cf_by_event={}
    for row in counterfactual_cases or []:
        if row.get('changed'): cf_by_event.setdefault(str(row.get('event_id')), row)
    impact_by_event={str(row.get('event_id')):row for row in impact_cases or [] if row.get('event_id')}
    candidates=[]; events=data.get('events',[]) if isinstance(data.get('events'),list) else []
    modules=(trend_attribution or {}).get('modules', {}) if isinstance(trend_attribution,dict) else {}
    for event in events:
        event_id=str(event.get('event_id')); decision=decisions.get(event_id); cf=cf_by_event.get(event_id); impact=impact_by_event.get(event_id)
        module_name=str(event.get('module') or event.get('event_type') or '')
        module_attr=modules.get(module_name)
        reasons=_candidate_reasons(event,decision,temporal,cf,impact,evidence_availability,module_attr)
        if not reasons: continue
        candidates.append({'event_id':event.get('event_id'),'title':event.get('title'),'event_type':event.get('event_type') or 'industry_update','topic':event.get('topic'),'priority':_priority(event,decision,cf,impact,evidence_availability,module_attr),'status':'pending','reasons':reasons[:6],'article_ids':event.get('article_ids',[]),'source_count':event.get('source_count',0),'trust_level':(event.get('trust') or {}).get('level','low'),'intelligence_score':(event.get('scores') or {}).get('intelligence_score',0),'decision':{'urgency':decision.get('urgency'),'action':decision.get('action'),'decided_at':decision.get('decided_at')} if decision else None,'change_impact':impact if impact else None,'evidence_availability':evidence_availability if evidence_availability else None,'trend_attribution':module_attr if module_attr else None})
    candidates.sort(key=lambda x:(x['priority'],x.get('intelligence_score',0)),reverse=True)
    return {'version':ARTIFACT_VERSIONS['review_queue.json'],'principle':'人工复核优先处理不确定性高、潜在影响大、持续恶化或发生回归的样本；单次尖峰不会被误报为持续问题；该层不改写业务判断','generated_count':len(candidates),'items':candidates[:100]}

def _read_optional(path: Path, key: str | None = None):
    if not path.exists(): return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value.get(key, {}) if key and isinstance(value, dict) else value
    except (json.JSONDecodeError,OSError): return {}

def write_queue(data):
    cases=_read_optional(COUNTERFACTUAL,'cases'); impacts=_read_optional(CHANGE_IMPACT,'impacted_events'); evidence=_read_optional(EVIDENCE_AVAILABILITY)
    trend=_read_optional(TREND_ATTRIBUTION)
    if not trend.get('modules'):
        trend=build_attribution()
    queue=build_review_queue(data,cases,impacts,evidence,trend)
    # P1-4：队列每日重建，但人工复核状态必须继承（已指派/已裁决/已升级不得被覆盖丢失）。
    # 状态机在 review_state.json 中持久化；此处合并后把真实 status 写回队列项。
    # 状态机异常绝不能阻断队列生成，故 try/except 保护。
    try:
        from review import review_state as _rs
        state=_rs.load_state()
        _rs.sync_items(state, queue.get('items') or [])
        _rs.save_state(state)
    except Exception as e:
        print(f"  ⚠ review_state 同步跳过（不影响队列生成）: {e}")
    QUEUE.write_text(json.dumps(queue,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); return queue

def main():
    data=json.loads(INTEL.read_text(encoding='utf-8')); queue=write_queue(data); print(f"Review queue generated: {len(queue['items'])} pending candidates")
if __name__=='__main__': main()
