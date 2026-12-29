#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""InsureAI Workers 精简构建（F-03）。

把前端静态资源 + 首屏分片打包进 dist/，剔除体积最大的分析产物
（19 个 JSON，合计约 30 MB），这些文件改由 GitHub Pages CDN 提供
（运行时由 data-cdn.js 把对应 fetch 路由到 Pages）。

dist/ 不进仓库（见 .gitignore）。

前置条件：engine/intelligence_shards.py 已在仓库根生成分片
（deploy-cloudflare.yml 的 "Build intelligence shards" 步骤负责）。
本脚本只负责把分片从仓库根移入 dist/，并清理仓库根的分片。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # scripts/.. → 仓库根
DIST = ROOT / "dist"
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(ROOT))
from core.paths import ARTIFACTS  # noqa: E402

# 随构建复制到 dist 的前端资源（allowlist，避免把大 JSON / 生成物目录带进去）
COPY_DIRS = ["css", "js", "assets"]
COPY_ROOT_FILES = ["og-image.png", "sitemap.xml", "rss.xml"]

# 站点上由 Pages CDN 提供、不进 Workers 的大文件（键为站点路径，与 data-cdn.js 一致）。
# P4 后所有数据产物都在 artifacts/ 下，这里只列首屏之外按需加载的那些。
EXTERNAL_JSON = {
    "artifacts/intelligence.json", "artifacts/knowledge_graph.json", "artifacts/claims.json",
    "artifacts/data.json", "artifacts/research.json", "artifacts/kg_viz.json",
    "artifacts/canonical_events.json", "artifacts/second_brain.json",
    "artifacts/p2_personal_memory.json", "artifacts/p2_daily_brief.json",
    "artifacts/p2_state.json", "artifacts/p2_alerts.json",
    "artifacts/decisions_pending.json", "artifacts/review_queue.json",
    "artifacts/event_replays.json", "artifacts/action_triggers.json",
    "artifacts/owner_risk_view.json", "artifacts/execution_readiness.json",
    "artifacts/executive_terminal.json",
}

CDN_INJECT = '<script src="data-cdn.js"></script>'


def _rm_dist() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)


def _copy_frontend() -> None:
    # 顶层 HTML（不含 archive / benchmarks 等子目录里的旧副本）
    for html in ROOT.glob("*.html"):
        shutil.copy2(html, DIST / html.name)
    # 目录整体拷贝
    for d in COPY_DIRS:
        src = ROOT / d
        if src.is_dir():
            shutil.copytree(src, DIST / d)
    # 顶层 JS（浏览器脚本，含 data-cdn.js）
    for js in ROOT.glob("*.js"):
        shutil.copy2(js, DIST / js.name)
    # 顶层小文件（SEO / 标识）
    for f in COPY_ROOT_FILES:
        src = ROOT / f
        if src.exists():
            shutil.copy2(src, DIST / f)
    # 站点发布清单随 dist 一起走（inject_ui_assets 从 cwd 读 release_marker）
    manifest = ARTIFACTS / "release_manifest.json"
    if manifest.exists():
        shutil.copy2(manifest, DIST / manifest.name)


def _move_shards() -> int:
    # 分片与其它数据产物同住 artifacts/；首屏分片随 Workers 上传（小、且要低延迟），
    # 因此复制到 dist/artifacts/ 保持与 artifacts/ 相同的 URL 命名空间。
    target = DIST / "artifacts"
    target.mkdir(parents=True, exist_ok=True)
    moved = 0
    for name in ("intelligence.summary.json", "intelligence.events.json"):
        src = ARTIFACTS / name
        if src.exists():
            shutil.copy2(src, target / name)
            moved += 1
    for src in ARTIFACTS.glob("intelligence.detail.*.json"):
        shutil.copy2(src, target / src.name)
        moved += 1
    # 清理 artifacts/ 里的分片（不入库，见 .gitignore）
    subprocess.run(
        [sys.executable, str(ROOT / "engine" / "intelligence_shards.py"), "--clean"],
        check=False, capture_output=True,
    )
    return moved


def _inject_cdn_head() -> None:
    for html in DIST.glob("*.html"):
        text = html.read_text(encoding="utf-8")
        if "data-cdn.js" in text:
            continue
        if "<head>" in text:
            text = text.replace("<head>", "<head>\n  " + CDN_INJECT, 1)
        elif "<HEAD>" in text:
            text = text.replace("<HEAD>", "<HEAD>\n  " + CDN_INJECT, 1)
        else:
            # 无 <head>：插到最前
            text = CDN_INJECT + "\n" + text
        html.write_text(text, encoding="utf-8")


def _inject_ui_assets() -> None:
    # 在 dist 上运行现有注入脚本（注入 feature UI 标签 + release marker）
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "inject_ui_assets.py")],
        cwd=str(DIST), capture_output=True, text=True,
    )
    if r.returncode != 0:
        print("inject_ui_assets 失败:", r.stderr.strip(), file=sys.stderr)
        sys.exit(1)
    print(r.stdout.strip())


def _verify() -> None:
    idx = DIST / "index.html"
    assert idx.exists(), "dist/index.html 缺失"
    t = idx.read_text(encoding="utf-8")
    assert "data-cdn.js" in t, "data-cdn.js 未注入 dist/index.html"
    assert "insureai-release-marker" in t, "release marker 未注入 dist/index.html"
    # 外置大文件不应出现在 dist（按站点路径比对，含 artifacts/ 前缀）
    leaked = [str(p.relative_to(DIST)).replace("\\", "/") for p in DIST.rglob("*.json")
              if str(p.relative_to(DIST)).replace("\\", "/") in EXTERNAL_JSON]
    assert not leaked, f"外置文件泄漏进 dist: {leaked}"
    # 首屏分片应存在
    assert (DIST / "artifacts" / "intelligence.summary.json").exists(), "首屏分片缺失"


def main() -> int:
    _rm_dist()
    _copy_frontend()
    moved = _move_shards()
    _inject_cdn_head()
    _inject_ui_assets()
    _verify()
    size_mb = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file()) / 1_048_576
    print(
        f"Workers dist 构建完成: {size_mb:.2f} MB | 分片 {moved} 个 | "
        f"外置大文件 {len(EXTERNAL_JSON)} 个改走 Pages CDN"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
