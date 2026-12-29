#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P4 数据产物仓（artifact store）运维入口。

背景
----
仓库根级曾直接提交 76 个数据产物（最大 event_replays.json ≈ 30 MB，合计约 110 MB）。
它们每天被流水线整包重写，导致仓库体积与 clone 成本持续膨胀，而真正需要版本管理的
只有 schema 与生成器。P4 把这些产物移出 Git 跟踪，改由本脚本在需要时「取回」。

布局
----
- 产物：``artifacts/*.json``（.gitignore 忽略，不入库）
- 清单：``artifacts.lock.json``（入库，记录每个产物的 sha256 + 字节数）
- 包：``artifacts.bundle.tar.gz``（传输用，不入库）

子命令
------
- ``pack``     由 ``artifacts/`` 生成 ``artifacts.lock.json`` 与 bundle
- ``verify``   校验 ``artifacts/`` 与 lock 完全一致（内容未漂移）
- ``restore``  在 ``artifacts/`` 不完整时从远端取回 bundle 并解包
- ``publish``  把 bundle 上传到 GitHub Release（默认 tag ``artifacts-latest``）
- ``status``   打印是否就绪（供 CI 前置判断）

远端只需 GitHub 自身（Release + ``GITHUB_TOKEN``），无需新增第三方服务或凭据。
也可以用 ``INSUREAI_ARTIFACT_BUNDLE`` 直接指向本地/网络上的 bundle 文件，
或用 ``INSUREAI_ARTIFACT_ROOT`` 把产物目录指向已挂载的外部目录（此时 restore 为空操作）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.paths import ARTIFACTS  # noqa: E402

LOCK = ROOT / "artifacts.lock.json"
BUNDLE = ROOT / "artifacts.bundle.tar.gz"
DEFAULT_TAG = "artifacts-latest"
LOCK_VERSION = 1


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _artifact_files() -> list[Path]:
    if not ARTIFACTS.is_dir():
        return []
    return sorted(p for p in ARTIFACTS.glob("*.json") if p.is_file())


def load_lock() -> dict:
    if not LOCK.exists():
        return {}
    return json.loads(LOCK.read_text(encoding="utf-8")).get("files", {})


def pack() -> dict:
    files = _artifact_files()
    entries = {p.name: {"sha256": _sha256(p), "bytes": p.stat().st_size} for p in files}
    lock = {
        "version": LOCK_VERSION,
        "description": "根级数据产物的内容指纹（P4 外置）。产物本身不入库，此清单保证内容可校验。",
        "count": len(entries),
        "total_bytes": sum(e["bytes"] for e in entries.values()),
        "files": entries,
    }
    LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with tarfile.open(BUNDLE, "w:gz") as tar:
        for p in files:
            tar.add(p, arcname=f"artifacts/{p.name}")
    return {
        "count": len(entries),
        "total_bytes": lock["total_bytes"],
        "bundle": str(BUNDLE),
        "bundle_bytes": BUNDLE.stat().st_size if BUNDLE.exists() else 0,
    }


def verify() -> dict:
    lock = load_lock()
    if not lock:
        return {"ok": False, "reason": "artifacts.lock.json 缺失或为空"}
    actual = {p.name: _sha256(p) for p in _artifact_files()}
    missing = sorted(set(lock) - set(actual))
    extra = sorted(set(actual) - set(lock))
    drift = sorted(n for n in set(lock) & set(actual) if lock[n]["sha256"] != actual[n])
    return {
        "ok": not (missing or extra or drift),
        "expected": len(lock),
        "actual": len(actual),
        "missing": missing,
        "unexpected": extra,
        "drift": drift,
    }


def _bundle_source() -> str:
    return os.environ.get("INSUREAI_ARTIFACT_BUNDLE", "")


def _release_tag() -> str:
    return os.environ.get("INSUREAI_ARTIFACT_RELEASE", DEFAULT_TAG)


def restore(force: bool = False) -> dict:
    if ARTIFACTS.resolve() != (ROOT / "artifacts").resolve():
        return {"status": "skipped", "reason": f"INSUREAI_ARTIFACT_ROOT={ARTIFACTS}（外部挂载，无需取回）"}
    if not force and verify().get("ok"):
        return {"status": "present", "reason": "artifacts/ 已与 lock 一致"}

    source = _bundle_source()
    if not source:
        tag = _release_tag()
        tmp = ROOT / f".artifacts-restore-{os.getpid()}.tar.gz"
        cmd = ["gh", "release", "download", tag, "--pattern", BUNDLE.name, "--output", str(tmp), "--clobber"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(
                "无法取回数据产物：GitHub Release 上还没有 " + tag + " 的 " + BUNDLE.name + "\n"
                "  gh stderr: " + (proc.stderr or "").strip() + "\n"
                "  可用 INSUREAI_ARTIFACT_BUNDLE=<本地或 URL 上的 bundle> 指定其它来源，\n"
                "  或先在有产物的环境执行：python3 scripts/artifacts_store.py pack && "
                "python3 scripts/artifacts_store.py publish"
            )
        source = str(tmp)
    elif source.startswith(("http://", "https://")):
        tmp = ROOT / f".artifacts-restore-{os.getpid()}.tar.gz"
        proc = subprocess.run(["curl", "-fsSL", source, "-o", str(tmp)], capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"下载 bundle 失败: {source}: {proc.stderr.strip()}")
        source = str(tmp)

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source, "r:gz") as tar:
        for member in tar.getmembers():
            name = Path(member.name)
            if name.parts[:1] != ("artifacts",) or len(name.parts) != 2:
                raise SystemExit(f"bundle 内容非法（只允许 artifacts/<file>）: {member.name}")
            try:  # Python ≥3.12 的 data filter；3.11 无此参数
                tar.extract(member, ROOT, filter="data")
            except TypeError:
                tar.extract(member, ROOT)
    if str(source) != _bundle_source() and Path(source).name.startswith(".artifacts-restore-"):
        Path(source).unlink(missing_ok=True)
    result = verify()
    if not result.get("ok"):
        raise SystemExit("取回后与 lock 不一致: " + json.dumps(result, ensure_ascii=False))
    return {"status": "restored", "count": result["actual"]}


def publish() -> dict:
    if not BUNDLE.exists():
        raise SystemExit("bundle 不存在，先执行 pack")
    tag = _release_tag()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    exists = subprocess.run(["gh", "release", "view", tag], capture_output=True, text=True).returncode == 0
    if not exists:
        cmd = ["gh", "release", "create", tag, "--title", "数据产物（P4 外置）",
               "--notes", "根级数据产物 bundle；由 daily-collect 自动更新，产物本身不入库。",
               "--latest=false"]
        if repo:
            cmd += ["--repo", repo]
        subprocess.run(cmd, check=True)
    upload = ["gh", "release", "upload", tag, str(BUNDLE), "--clobber"]
    if repo:
        upload += ["--repo", repo]
    subprocess.run(upload, check=True)
    return {"status": "published", "tag": tag, "bundle_bytes": BUNDLE.stat().st_size}


def status() -> dict:
    return {
        "artifact_root": str(ARTIFACTS),
        "exists": ARTIFACTS.is_dir(),
        "files": len(_artifact_files()),
        "lock": str(LOCK) if LOCK.exists() else None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "verify": verify(),
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="InsureAI 数据产物仓（P4）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pack")
    sub.add_parser("verify")
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("--force", action="store_true")
    sub.add_parser("publish")
    sub.add_parser("status")
    args = ap.parse_args(argv)

    if args.cmd == "pack":
        print(json.dumps(pack(), ensure_ascii=False))
    elif args.cmd == "verify":
        result = verify()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    elif args.cmd == "restore":
        print(json.dumps(restore(force=args.force), ensure_ascii=False))
    elif args.cmd == "publish":
        print(json.dumps(publish(), ensure_ascii=False))
    elif args.cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
