#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""仓库根路径的唯一锚点。

所有模块曾经各自用 ``Path(__file__).resolve().parent`` 推导仓库根；模块一旦移入
子包，该表达式会退化为包目录，数据读写会静默指向错误位置。因此仓库根只允许在
本文件定义一次，其余模块一律 ``from core.paths import ROOT``。

P4：根级数据产物外置。仓库只保留 schema、生成器与前端资源；运行期数据统一放在
``artifacts/``（不入库，见 .gitignore），由 ``scripts/artifacts_store.py`` 供给。
``INSUREAI_ARTIFACT_ROOT`` 可把该目录指向外部挂载（CI/本地均可），
用于在不改代码的前提下切换存储位置。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 根级数据产物的规范位置（P4）。默认 artifacts/，可用环境变量外置到任意目录。
ARTIFACTS = Path(os.environ.get("INSUREAI_ARTIFACT_ROOT") or (ROOT / "artifacts"))


def artifact(name: str) -> Path:
    """定位单个数据产物。

    ``artifacts/`` 是唯一写入位置；仓库根同名文件仅在迁移期作为只读回退，
    保证「代码先合、产物后迁」时不会静默读不到数据。
    """
    path = ARTIFACTS / name
    if path.exists():
        return path
    legacy = ROOT / name
    return legacy if legacy.exists() else path
