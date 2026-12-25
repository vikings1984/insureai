#!/usr/bin/env python3
"""S4 Semantic Alert 的纪律测试。

重点：两层收敛（Internal Diff → Semantic Alert）是否真把变化收敛为 ≤8 条、
delta 不伪造、首跑仅种子、validate fail-closed。
"""
from __future__ import annotations

import unittest

from engine.semantic_alert import (
    ALERT_TYPES,
    CHANGE_TYPES,
    MAX_ALERTS,
    STANDING_TYPES,
    VERSION,
    build,
    validate,
)


def _ev(event_id: str, trust: int = 60, evidence: int = 1, props: int = 0,
        review: bool = False, title: str = "t", topic: str = "ai_intelligent") -> dict:
    return {
        "event_id": event_id,
        "title": title,
        "topic": topic,
        "trust": {"level": "medium", "score": trust},
        "evidence": [{"x": i} for i in range(evidence)],
        "claims": {"proposition_count": props},
        "review_required": review,
    }


def _brief(event_id: str, priority: int = 50) -> dict:
    return {"event_id": event_id, "daily_priority": priority}


def _ceid(ids):
    return {i: i for i in ids}


class TestSeedFirstRun(unittest.TestCase):
    def test_seed_without_baseline_emits_current_attention(self):
        events = [_ev("e1", review=True), _ev("e2", review=True), _ev("e3")]
        brief = [_brief("e1", 90), _brief("e2", 80)]
        doc = build(events, [], [], brief, None, _ceid(["e1", "e2", "e3"]))
        self.assertEqual(doc["meta"]["baseline_present"], False)
        self.assertEqual(doc["meta"]["basis"], "seed_first_run")
        self.assertLessEqual(len(doc["semantic_alerts"]), MAX_ALERTS)
        # 待复核且无决策的事件应进入 standing 决策类（seed）—— 无基线时不得声称「发生变化」
        types = [a["type"] for a in doc["semantic_alerts"]]
        self.assertIn("STANDING_DECISION", types)
        self.assertNotIn("DECISION_REQUIRED", types)
        for a in doc["semantic_alerts"]:
            self.assertEqual(a["basis"], "seed")
        validate(doc)  # 不抛即通过

    def test_seed_no_fabricated_delta(self):
        """首跑无基线：internal_diffs 必须为空（不得伪造变化）。"""
        doc = build([_ev("e1", review=True)], [], [], [_brief("e1", 90)], None, _ceid(["e1"]))
        self.assertEqual(doc["internal_diffs"], [])
        self.assertTrue(any(o["dimension"] == "历史基线（delta 类告警）" for o in doc["open_questions"]))


class TestDeltaAlerts(unittest.TestCase):
    def test_stage_change_emits_event_stage_changed(self):
        base = {"e1": {"stage": "rumor", "trust_score": 60, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": None,
                       "review_required": False, "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        events = [_ev("e1", trust=60)]
        lifecycle = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t", "stage": "agreement"}]
        doc = build(events, lifecycle, [], [], base, _ceid(["e1"]))
        alerts = doc["semantic_alerts"]
        self.assertTrue(any(a["type"] == "EVENT_STAGE_CHANGED" for a in alerts))
        st = next(a for a in alerts if a["type"] == "EVENT_STAGE_CHANGED")
        self.assertEqual(st["severity"], "high")  # 阶段前移 = 高
        self.assertEqual(st["basis"], "delta")
        self.assertIn("rumor", st["rationale"])
        self.assertIn("agreement", st["rationale"])

    def test_trust_drop_emits_risk_increased(self):
        base = {"e1": {"stage": "n/a", "trust_score": 70, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": None,
                       "review_required": False, "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        doc = build([_ev("e1", trust=50)], [], [], [], base, _ceid(["e1"]))
        risk = next((a for a in doc["semantic_alerts"] if a["type"] == "RISK_INCREASED"), None)
        self.assertIsNotNone(risk)
        self.assertEqual(risk["severity"], "high")  # 降 20 ≥15
        self.assertEqual(risk["basis"], "delta")

    def test_evidence_increase_emits_material_changed(self):
        base = {"e1": {"stage": "n/a", "trust_score": 60, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": None,
                       "review_required": False, "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        doc = build([_ev("e1", evidence=4, props=2)], [], [], [], base, _ceid(["e1"]))
        mat = next((a for a in doc["semantic_alerts"] if a["type"] == "EVENT_MATERIAL_CHANGED"), None)
        self.assertIsNotNone(mat)
        self.assertEqual(mat["severity"], "high")  # 增量 3+2 >=3
        self.assertEqual(mat["basis"], "delta")

    def test_urgency_escalation_emits_decision_required(self):
        base = {"e1": {"stage": "n/a", "trust_score": 60, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": "watch",
                       "review_required": False, "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        doc = build([_ev("e1")], [], [{"event_id": "e1", "urgency": "now"}], [], base, _ceid(["e1"]))
        dec = next((a for a in doc["semantic_alerts"] if a["type"] == "DECISION_REQUIRED"), None)
        self.assertIsNotNone(dec)
        self.assertEqual(dec["severity"], "high")
        self.assertEqual(dec["basis"], "delta")
        self.assertIn("now", dec["rationale"])


class TestCapAndValidation(unittest.TestCase):
    def test_cap_at_eight(self):
        ids = [f"e{i}" for i in range(20)]
        base = {i: {"stage": "rumor", "trust_score": 60, "evidence_count": 1,
                   "proposition_count": 0, "decision_urgency": None,
                   "review_required": False, "daily_priority": 50, "event_id": i, "title": "t", "topic": "x"}
                for i in ids}
        lifecycle = [{"canonical_event_id": i, "identity_key": i, "title": "t", "stage": "agreement"} for i in ids]
        doc = build([_ev(i) for i in ids], lifecycle, [], [], base, _ceid(ids))
        self.assertLessEqual(len(doc["semantic_alerts"]), MAX_ALERTS)
        self.assertEqual(len(doc["semantic_alerts"]), MAX_ALERTS)

    def test_validate_rejects_over_cap(self):
        doc = build([_ev("e1", review=True)], [], [], [_brief("e1", 90)], None, _ceid(["e1"]))
        # 用 9 条合法告警覆盖（MAX_ALERTS=8），确保真实超限
        over = [{
            "type": "DECISION_REQUIRED", "canonical_event_id": f"x{i}",
            "event_id": f"x{i}", "title": f"t{i}", "topic": "ai_intelligent",
            "severity": "low", "rationale": "r", "basis": "seed", "changed_fields": [],
        } for i in range(MAX_ALERTS + 1)]
        doc["semantic_alerts"] = over
        doc["meta"]["alert_count"] = len(over)
        self.assertGreater(len(doc["semantic_alerts"]), MAX_ALERTS)
        with self.assertRaises(AssertionError):
            validate(doc)

    def test_validate_rejects_bad_type(self):
        doc = build([_ev("e1", review=True)], [], [], [_brief("e1", 90)], None, _ceid(["e1"]))
        doc["semantic_alerts"][0]["type"] = "NOT_A_TYPE"
        with self.assertRaises(AssertionError):
            validate(doc)

    def test_validate_rejects_missing_severity(self):
        doc = build([_ev("e1", review=True)], [], [], [_brief("e1", 90)], None, _ceid(["e1"]))
        doc["semantic_alerts"][0].pop("severity")
        with self.assertRaises(AssertionError):
            validate(doc)

    def test_alert_types_are_closed_set(self):
        self.assertEqual(ALERT_TYPES, {
            "EVENT_STAGE_CHANGED", "EVENT_MATERIAL_CHANGED",
            "RISK_INCREASED", "DECISION_REQUIRED",
            "STANDING_MATERIAL", "STANDING_DECISION", "STANDING_RISK",
        })


class TestChangeStandingSeparation(unittest.TestCase):
    """1.1：Change（真实 delta）与 Standing（当前重要但今日无变化）必须分离。"""

    def _canon(self, domain="regulatory"):
        return {"canonical_events": {"e1": {"domain": domain}}}

    def test_standing_types_are_distinct_from_change_types(self):
        self.assertTrue(STANDING_TYPES)
        self.assertFalse(CHANGE_TYPES & STANDING_TYPES, "change 与 standing 类型不得重叠")

    def test_no_delta_means_no_change_alert(self):
        """硬约束：internal_diffs 为空时不得产出任何 change 类告警。"""
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t",
                 "stage": "n/a", "status": "issued"}]
        doc = build([_ev("e1")], life, [], [], None, _ceid(["e1"]), canonical=self._canon())
        self.assertEqual(doc["meta"]["internal_diff_count"], 0)
        types = [a["type"] for a in doc["semantic_alerts"]]
        self.assertFalse([t for t in types if t in CHANGE_TYPES],
                         f"无 delta 却产出 change 类告警：{types}")

    def test_regulatory_standing_becomes_standing_type(self):
        """「当前处于 issued」是状态不是变化 → STANDING_MATERIAL，不得占用 MATERIAL_CHANGED。"""
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t",
                 "stage": "n/a", "status": "issued"}]
        doc = build([_ev("e1")], life, [], [], None, _ceid(["e1"]), canonical=self._canon())
        a = next(x for x in doc["semantic_alerts"] if x["canonical_event_id"] == "e1")
        self.assertEqual(a["type"], "STANDING_MATERIAL")
        self.assertEqual(a["admission"], "T1_system")
        self.assertIn(a["basis"], {"standing", "seed"})

    def test_class_counts_recorded(self):
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t",
                 "stage": "n/a", "status": "issued"}]
        doc = build([_ev("e1")], life, [], [], None, _ceid(["e1"]), canonical=self._canon())
        meta = doc["meta"]
        self.assertEqual(meta["change_alert_count"], 0)
        self.assertGreaterEqual(meta["standing_alert_count"], 1)
        self.assertEqual(
            meta["change_alert_count"] + meta["standing_alert_count"], meta["alert_count"]
        )

    def test_real_status_delta_still_emits_change(self):
        """真实 delta（unknown→effective）必须产出 change 类，且 basis=delta。"""
        base = {"e1": {"stage": "n/a", "status": "unknown", "trust_score": 60, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": None, "review_required": False,
                       "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t",
                 "stage": "n/a", "status": "effective"}]
        doc = build([_ev("e1")], life, [], [], base, _ceid(["e1"]), canonical=self._canon())
        self.assertGreater(doc["meta"]["internal_diff_count"], 0)
        a = next(x for x in doc["semantic_alerts"]
                 if x["canonical_event_id"] == "e1" and x["type"] == "EVENT_MATERIAL_CHANGED")
        self.assertEqual(a["basis"], "delta")

    def test_validate_rejects_change_without_delta(self):
        """validate 必须挡住「无 delta 却产出 change 类告警」。"""
        doc = {
            "version": VERSION, "generated_at": "x", "principle": "p",
            "meta": {"alert_count": 1, "internal_diff_count": 0},
            "internal_diffs": [],
            "semantic_alerts": [{
                "type": "EVENT_MATERIAL_CHANGED", "canonical_event_id": "e1",
                "severity": "high", "rationale": "r", "basis": "delta", "admission": "T1_system",
            }],
            "open_questions": [{"dimension": "d", "status": "s", "reason": "r"}],
        }
        with self.assertRaises(AssertionError):
            validate(doc)

    def test_validate_rejects_standing_change_type_mismatch(self):
        """change 类告警的 basis 必须 delta，不得为 standing。"""
        doc = {
            "version": VERSION, "generated_at": "x", "principle": "p",
            "meta": {"alert_count": 1, "internal_diff_count": 3},
            "internal_diffs": [{"canonical_event_id": "e1", "changes": []}],
            "semantic_alerts": [{
                "type": "EVENT_MATERIAL_CHANGED", "canonical_event_id": "e1",
                "severity": "high", "rationale": "r", "basis": "standing", "admission": "T1_system",
            }],
            "open_questions": [{"dimension": "d", "status": "s", "reason": "r"}],
        }
        with self.assertRaises(AssertionError):
            validate(doc)


class TestTwoTierAdmission(unittest.TestCase):
    """X2（评审修订）：系统级 T1 监管 + 个人级 T2 Watch 两层准入；NEW_SOURCE 留内部。"""

    def _canon(self, domain):
        return {"canonical_events": {"e1": {"domain": domain}}}

    def test_t1_regulatory_status_delta_is_system_high(self):
        base = {"e1": {"stage": "n/a", "status": "unknown", "trust_score": 60, "evidence_count": 1,
                       "proposition_count": 0, "decision_urgency": None, "review_required": False,
                       "daily_priority": 50, "event_id": "e1", "title": "t", "topic": "x"}}
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t", "stage": "n/a", "status": "issued"}]
        doc = build([_ev("e1")], life, [], [], base, _ceid(["e1"]), canonical=self._canon("regulatory"))
        a = next(x for x in doc["semantic_alerts"] if x["canonical_event_id"] == "e1")
        self.assertEqual(a["type"], "EVENT_MATERIAL_CHANGED")
        self.assertEqual(a["admission"], "T1_system")
        self.assertEqual(a["severity"], "high")
        self.assertEqual(a["basis"], "delta")
        self.assertIn("issued", a["rationale"])

    def test_t1_regulatory_standing_without_watch_admitted(self):
        """监管效力状态（issued/effective）即使无 Watch 命中也必须进首页（系统级 T1）。"""
        life = [{"canonical_event_id": "e1", "identity_key": "e1", "title": "t", "stage": "n/a", "status": "effective"}]
        doc = build([_ev("e1")], life, [], [], None, _ceid(["e1"]), canonical=self._canon("regulatory"))
        a = next((x for x in doc["semantic_alerts"] if x["canonical_event_id"] == "e1"), None)
        self.assertIsNotNone(a, "监管 T1 无 watch 命中也应进首页")
        self.assertEqual(a["admission"], "T1_system")
        # 1.1：standing 事实不得占用 change 语义
        self.assertEqual(a["type"], "STANDING_MATERIAL")

    def test_t2_personal_watch_admission(self):
        events = [_ev("e1", review=True)]
        doc_with = build(events, [], [], [_brief("e1", 90)], None, _ceid(["e1"]), watch_ceids={"e1"})
        a = next(x for x in doc_with["semantic_alerts"] if x["canonical_event_id"] == "e1")
        self.assertEqual(a["admission"], "T2_personal")
        doc_without = build(events, [], [], [_brief("e1", 90)], None, _ceid(["e1"]), watch_ceids=set())
        a0 = next(x for x in doc_without["semantic_alerts"] if x["canonical_event_id"] == "e1")
        self.assertEqual(a0["admission"], "T3_standard")

    def test_new_source_suppressed_not_on_home(self):
        """NEW_SOURCE 类内部信号不得上首页（Home 产品告警不含 NEW_SOURCE）。"""
        events = [_ev("e1", review=True)]
        doc = build(events, [], [], [_brief("e1", 90)], None, _ceid(["e1"]), suppress={"e1"})
        on_home = [a for a in doc["semantic_alerts"] if a["canonical_event_id"] == "e1"]
        self.assertEqual(on_home, [], "被抑制的 CE 不应出现在 Home 产品告警")
        self.assertGreaterEqual(doc["meta"]["suppressed"], 1)
        validate(doc)  # 不抛即通过

    def test_meta_carries_admission_and_suppressed(self):
        doc = build([_ev("e1", review=True)], [], [], [_brief("e1", 90)], None, _ceid(["e1"]))
        self.assertIn("admission_counts", doc["meta"])
        self.assertIn("suppressed", doc["meta"])
        self.assertIsInstance(doc["meta"]["admission_counts"], dict)


if __name__ == "__main__":
    unittest.main()
