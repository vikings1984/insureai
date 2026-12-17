#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""仓库根路径的唯一锚点。

所有模块曾经各自用 ``Path(__file__).resolve().parent`` 推导仓库根；模块一旦移入
子包，该表达式会退化为包目录，数据读写会静默指向错误位置。因此仓库根只允许在
本文件定义一次，其余模块一律 ``from core.paths import ROOT``。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
