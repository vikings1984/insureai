#!/usr/bin/env python3
"""Run the real analytical/release pipeline without committing or publishing.

This mirrors the build order used by daily-collect.yml while skipping the final
git commit/push. It is the end-to-end smoke test that unit suites cannot provide.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ANALYTICAL_STEPS = [
    [sys.executable, "-m", "engine.intelligence"],
    # P0-1 修复：冒烟测试此前遗漏 claims_build.py，导致 contract 门禁在全新产物上
    # 必然失败（intelligence.json 缺 per-event claims）。补上与真实 daily-collect
    # 管线一致的步骤，使门禁可被冒烟测试复现并通过。
    [sys.executable, "-m", "engine.claims_build"],
    [sys.executable, "-m", "engine.trust_build"],
    [sys.executable, "-m", "engine.temporal_build"],
    [sys.executable, "calibration.py"],
    [sys.executable, "-m", "decision.decision_build"],
    [sys.executable, "-m", "decision.decision_stability"],
    [sys.executable, "-m", "decision.decision_credibility"],
    [sys.executable, "-m", "decision.counterfactual"],
    [sys.executable, "-m", "engine.scenario"],
    [sys.executable, "-m", "decision.scenario_matrix"],
    [sys.executable, "-m", "decision.action_triggers"],
    [sys.executable, "-m", "decision.execution_readiness"],
    [sys.executable, "-m", "decision.change_impact"],
    [sys.executable, "-m", "core.contract"],
    [sys.executable, "evaluation.py"],
    [sys.executable, "production_replay.py"],
    [sys.executable, "review.py"],
    [sys.executable, "feedback_attribution.py"],
    [sys.executable, "module_health.py"],
    [sys.executable, "module_health_trend.py"],
    [sys.executable, "trend_attribution.py"],
    [sys.executable, "optimization_backlog.py"],
    [sys.executable, "-m", "decision.daily_risk_radar"],
    [sys.executable, "-m", "decision.owner_risk_view"],
    [sys.executable, "p2_intelligence.py"],
    [sys.executable, "-m", "ingest.freshness"],
    [sys.executable, "evidence_availability.py"],
    [sys.executable, "prerender.py", "--site-url", os.environ.get("SITE_URL", "https://vikings1984.github.io/insureai")],
    [sys.executable, "scripts/inject_ui_assets.py"],
    [sys.executable, "scripts/quality_score.py"],
]

RELEASE_STEPS = [
    [sys.executable, "release_manifest.py"],
    [sys.executable, "audit_ledger.py"],
    [sys.executable, "release_manifest.py"],
    [sys.executable, "audit_ledger.py"],
    [sys.executable, "release_provenance.py"],
]


def run_step(command: list[str]) -> None:
    label = " ".join(command[1:])
    print(f"\n=== {label} ===", flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def smoke_collect(limit: int) -> None:
    run_step([sys.executable, "-m", "ingest.collect", "--dry-run", "--limit", str(limit)])


def validate_release() -> None:
    import json

    manifest = json.loads((ROOT / "release_manifest.json").read_text(encoding="utf-8"))
    provenance = json.loads((ROOT / "release_provenance.json").read_text(encoding="utf-8"))
    audit = json.loads((ROOT / "audit_ledger.json").read_text(encoding="utf-8"))
    gate = manifest.get("production_quality_gate") or {}

    assert manifest["quality_status"] == "passed", manifest
    assert manifest["deployment_status"] == "pending", manifest
    assert gate["status"] == "passed", gate
    assert audit["production_quality_gate"]["status"] == "passed", audit
    assert provenance["quality"]["production_gate_status"] == "passed", provenance
    assert provenance["artifacts"]["release_manifest_sha256"], provenance
    assert provenance["artifacts"]["audit_ledger_sha256"], provenance
    print("\nFULL PIPELINE SMOKE: PASS")
    print(f"audit stages={len(audit.get('stages', []))} gate={gate['status']} deployment={manifest['deployment_status']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect-limit", type=int, default=3)
    parser.add_argument("--skip-collect", action="store_true")
    args = parser.parse_args()

    if not args.skip_collect:
        smoke_collect(args.collect_limit)
    for command in ANALYTICAL_STEPS:
        run_step(command)
    for command in RELEASE_STEPS:
        run_step(command)
    validate_release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
