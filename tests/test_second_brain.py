import json
import tempfile
import unittest
from pathlib import Path

from engine import second_brain as SB


def _pm(watchlists, memory_entries=None, gaps=None, affinity=None):
    return {
        "version": "p2.5-v1.0",
        "watchlists": {"enabled_count": len(watchlists), "items": watchlists},
        "memory_entries": memory_entries or [],
        "entity_affinity": affinity or {},
        "gaps": gaps or [],
    }


def _wl(wid, hit_count=0, hit_topics=None):
    return {
        "id": wid, "name": wid, "topics": [], "keywords": [], "priority_boost": 7,
        "updated_at": None, "hit_count": hit_count, "hit_topics": hit_topics or {}, "hit_terms": [],
    }


def _brief_item(event_id, topic, matches):
    return {"event_id": event_id, "title": topic, "topic": topic, "entities": [], "watchlist_matches": matches}


class SecondBrainTests(unittest.TestCase):
    def test_role_config_is_three_and_exact(self):
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        roles = SB.role_views(pm, [])
        self.assertEqual(set(roles), set(SB.ROLE_CONFIG))
        for rid, r in roles.items():
            self.assertEqual([w["id"] for w in r["watchlists"]], SB.ROLE_CONFIG[rid]["watchlist_ids"])

    def test_role_view_filters_by_topic_and_watchlist(self):
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        # strategy 关心 capital_reinsurance / regulatory_change + 关注 ma/regulatory
        brief = [
            _brief_item("e1", "capital_reinsurance", ["ma"]),       # topic 命中
            _brief_item("e2", "product_innovation", []),            # 都不命中 → 排除
            _brief_item("e3", "regulatory_change", ["regulatory"]),  # topic 命中
            _brief_item("e4", "pension_finance", []),               # strategy 含 pension_finance → 命中
        ]
        roles = SB.role_views(pm, brief)
        strat = roles["strategy"]
        # strategy 应含 e1/e3/e4，不含 e2
        matched = [b for b in brief if (b["topic"] in set(strat["topics"]))
                   or (set(b["watchlist_matches"]) & set(strat["watchlist_ids"]))]
        self.assertEqual({m["event_id"] for m in matched}, {"e1", "e3", "e4"})
        self.assertNotIn("e2", {m["event_id"] for m in matched})

    def test_role_view_rejects_unknown_watchlist(self):
        # 配置声明了 ma，但记忆层没这个清单 → fail-closed 抛错
        pm = _pm([_wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        with self.assertRaises(ValueError):
            SB.role_views(pm, [])

    def test_entity_threads_sorted_by_time_and_bounded(self):
        graph = {
            "nodes": [
                {"id": "n1", "type": "Company", "name": "Foo"},
                {"id": "e1", "type": "Event", "name": "ev1", "title": "a", "topic": "x", "published_at": "2026-01-01"},
                {"id": "e2", "type": "Event", "name": "ev2", "title": "b", "topic": "x", "published_at": "2026-03-01"},
                {"id": "e3", "type": "Event", "name": "ev3", "title": "c", "topic": "x", "published_at": "2025-12-01"},
                {"id": "e4", "type": "Event", "name": "ev4", "title": "d", "topic": "x", "published_at": "2026-02-01"},
            ],
            "edges": [
                {"source": "n1", "target": "e1", "relationship": "PARTICIPATES_IN"},
                {"source": "n1", "target": "e2", "relationship": "PARTICIPATES_IN"},
                {"source": "n1", "target": "e3", "relationship": "PARTICIPATES_IN"},
                {"source": "n1", "target": "e4", "relationship": "LINKS_TO"},  # 非 PARTICIPATES_IN → 排除
            ],
        }
        threads = SB.build_entity_threads(graph, ["Foo"])
        self.assertEqual(len(threads), 1)
        t = threads[0]
        self.assertEqual(t["entity"], "Foo")
        self.assertEqual(t["event_count"], 3)
        # 事件引用已收敛为 canonical_event_id（无 registry 时回退到 name）
        self.assertEqual([e["canonical_event_id"] for e in t["events"]], ["ev3", "ev1", "ev2"])
        self.assertEqual(t["first_seen"], "2025-12-01")
        self.assertEqual(t["last_seen"], "2026-03-01")

    def test_entity_threads_resolves_canonical_event_id_via_fk(self):
        """§9.5 FK：图节点只带原始 event_id / name 时，经 by_event_id 解析到 canonical_event_id。"""
        graph = {
            "nodes": [
                {"id": "n1", "type": "Company", "name": "Foo"},
                {"id": "e1", "type": "Event", "name": "ev1", "event_id": "evt_1",
                 "title": "a", "topic": "x", "published_at": "2026-01-01"},
                {"id": "e2", "type": "Event", "name": "ev2", "canonical_event_id": "cev_2",
                 "event_id": "evt_2", "title": "b", "topic": "x", "published_at": "2026-02-01"},
            ],
            "edges": [
                {"source": "n1", "target": "e1", "relationship": "PARTICIPATES_IN"},
                {"source": "n1", "target": "e2", "relationship": "PARTICIPATES_IN"},
            ],
        }
        by_event_id = {"ev1": "cev_1", "evt_1": "cev_1"}
        threads = SB.build_entity_threads(graph, ["Foo"], by_event_id)
        ceids = [e["canonical_event_id"] for e in threads[0]["events"]]
        self.assertIn("cev_1", ceids)   # 经 by_event_id 解析
        self.assertIn("cev_2", ceids)   # 节点自带 canonical_event_id 优先

    def test_entity_threads_capped_per_thread(self):
        events = [{"id": f"e{i}", "type": "Event", "name": f"ev{i}", "title": f"t{i}",
                   "topic": "x", "published_at": f"2026-01-{i:02d}"} for i in range(1, 13)]
        nodes = [{"id": "n1", "type": "Company", "name": "Foo"}] + events
        edges = [{"source": "n1", "target": ev["id"], "relationship": "PARTICIPATES_IN"} for ev in events]
        graph = {"nodes": nodes, "edges": edges}
        threads = SB.build_entity_threads(graph, ["Foo"])
        self.assertLessEqual(len(threads[0]["events"]), SB.MAX_EVENTS_PER_THREAD)
        self.assertLessEqual(threads[0]["event_count"], SB.MAX_EVENTS_PER_THREAD)

    def test_open_questions_records_no_signal_and_no_decisions(self):
        # ma 命中 0 → no_signal；operations/risk 角色无决策 → no_decisions
        pm = _pm([_wl("ma", 0), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)],
                 memory_entries=[{"event_id": "d1", "topic": "capital_reinsurance"}])
        roles = SB.role_views(pm, [_brief_item("d1", "capital_reinsurance", ["ma"])])
        oq = SB.open_questions(pm, roles)
        dims = [o["dimension"] for o in oq]
        self.assertIn("关注清单 ma 无信号", dims)
        self.assertIn("角色 operations 决策覆盖", dims)
        self.assertIn("角色 risk 决策覆盖", dims)

    def test_validate_fail_closed(self):
        doc = SB.build({}, {"items": []}, {"brief": []}, _pm([_wl("ma"), _wl("regulatory"), _wl("health"), _wl("ai")]))
        SB.validate(doc)  # 不应抛
        # 缺 open_questions
        bad = json.loads(json.dumps(doc))
        del bad["open_questions"]
        with self.assertRaises(AssertionError):
            SB.validate(bad)
        # open_questions 为空
        bad2 = json.loads(json.dumps(doc))
        bad2["open_questions"] = []
        with self.assertRaises(AssertionError):
            SB.validate(bad2)
        # roles 多一档
        bad3 = json.loads(json.dumps(doc))
        bad3["roles"]["ghost"] = bad3["roles"]["strategy"]
        with self.assertRaises(AssertionError):
            SB.validate(bad3)

    def test_build_is_deterministic(self):
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        a = SB.build({}, {"items": []}, {"brief": []}, pm)
        b = SB.build({}, {"items": []}, {"brief": []}, pm)
        a.pop("generated_at"); b.pop("generated_at")
        self.assertEqual(a, b)

    def test_build_emits_frozen_role_set(self):
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        doc = SB.build({}, {"items": []}, {"brief": []}, pm)
        # 角色冻结（§9.5）：输出必须显式声明冻结集，且恰好三档
        self.assertEqual(doc["role_freeze"], list(SB.ROLE_FROZEN))
        self.assertEqual(set(doc["roles"]), set(SB.ROLE_FROZEN))

    def test_role_freeze_enforced_by_validate(self):
        """§9.5 角色冻结：role_freeze 或 roles 一旦漂移（多/少/换档）必须 fail-closed。"""
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        doc = SB.build({}, {"items": []}, {"brief": []}, pm)
        SB.validate(doc)  # 冻结集自洽，应通过

        # 角色集多出 ghost 档 → 拒绝
        bad = json.loads(json.dumps(doc))
        bad["roles"]["ghost"] = bad["roles"]["strategy"]
        with self.assertRaises(AssertionError):
            SB.validate(bad)

        # role_freeze 顺序/集合被篡改 → 拒绝
        bad2 = json.loads(json.dumps(doc))
        bad2["role_freeze"] = ["risk", "operations", "strategy", "ghost"]
        with self.assertRaises(AssertionError):
            SB.validate(bad2)

    def test_entity_threads_require_canonical_event_id(self):
        """FK 升级：实体时间线事件缺 canonical_event_id 必须 fail-closed。"""
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        doc = SB.build({}, {"items": []}, {"brief": []}, pm)
        bad = json.loads(json.dumps(doc))
        bad["entity_threads"] = [{"entity": "X", "type": "Company",
                                  "event_count": 1, "events": [{"title": "n", "topic": "x"}]}]
        with self.assertRaises(AssertionError):
            SB.validate(bad)

    def test_empty_threads_recorded_and_explained(self):
        """回归：时间线合法空（决策历史滑出 KG 滚动窗口）必须记录 no_derivable_threads，validate 放行。"""
        affinity = {"acted_entities": [{"key": "众安保险", "count": 3}]}
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)], affinity=affinity)
        # 图谱只有实体节点、无关联事件 → threads 合法为空
        graph = {"nodes": [{"id": "e1", "type": "Company", "name": "众安保险"},
                           {"id": "ev1", "type": "Event", "title": "x", "topic": "t"}],
                 "edges": []}
        doc = SB.build({}, {"items": []}, {"brief": []}, pm, graph=graph)
        self.assertEqual(doc["entity_threads"], [])
        explained = [q for q in doc["open_questions"] if q.get("status") == "no_derivable_threads"]
        self.assertEqual(len(explained), 1)
        SB.validate(doc)  # 带解释的空：放行

    def test_unexplained_empty_threads_fails_closed(self):
        """无解释的空时间线 = 构建断裂，validate 必须 fail-closed。"""
        pm = _pm([_wl("ma", 3), _wl("regulatory", 2), _wl("health", 1), _wl("ai", 5)])
        doc = SB.build({}, {"items": []}, {"brief": []}, pm)
        # build 会补解释；模拟解释被剥掉的断裂态
        bad = json.loads(json.dumps(doc))
        bad["entity_threads"] = []
        bad["open_questions"] = [q for q in bad["open_questions"] if q.get("status") != "no_derivable_threads"]
        with self.assertRaises(AssertionError):
            SB.validate(bad)


class SecondBrainProductionTests(unittest.TestCase):
    """端到端守护：必须能吃真实提交的 artifact 跑通（合成 fixture 从没暴露过生产形状）。"""

    def test_build_on_production_artifacts(self):
        root = Path(__file__).resolve().parents[1]
        needed = ["p2_state.json", "review_queue.json", "p2_daily_brief.json",
                  "p2_personal_memory.json", "knowledge_graph.json"]
        if not all((root / f).exists() for f in needed):
            self.skipTest("生产 artifact 不全")
        doc = SB.run(persist=False)
        self.assertEqual(set(doc["roles"]), set(SB.ROLE_CONFIG))
        self.assertGreater(len(doc["entity_threads"]), 0)
        self.assertGreater(len(doc["open_questions"]), 0)
        SB.validate(doc)


if __name__ == "__main__":
    unittest.main()
