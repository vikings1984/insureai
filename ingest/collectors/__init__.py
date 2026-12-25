#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集通道包（P2 拆分）：每条通道一个独立模块，``ingest/collect.py`` 只做编排。

通道模块统一契约（``collect(**kwargs) -> dict``）：

    {
      "items": [{"title", "summary", "url", "source_name", "source_type",
                 "authority", "published_at", "reason"?}, ...],
      "health": {source_name: {"count": int, "ok": bool}},
      "require_topic": bool,   # 可选，默认 True；收件箱为 False
      "processed": int,        # 仅收件箱：已处理条数
      "inbox_remaining": [...],# 仅收件箱：待下次处理的条目
    }

通道只负责「抓取 + 解析 + 归一为标准条目」，入册门控（去重/噪声/评分/主题）
仍由 ``ingest/collect.py::_ingest`` 统一执行，保证六条通道口径一致。

依赖方向：``ingest.collect → collectors.<channel> → collectors.common``，
无反向依赖、无环。
"""
