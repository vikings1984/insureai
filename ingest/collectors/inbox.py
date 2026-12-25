#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通道 2：收件箱 ingestion。

把想收录的真实文章链接放进 inbox.json
（``[{"url": "...", "source_name": "...", "source_type": "..."}]``），
管道自动抓取标题/摘要、评分、分类、去重并合并。这是最可靠的「人工点名」主通道。
"""

import json
import os

from core.paths import ROOT

from .common import extract_page, host, to_iso

INBOX_PATH = os.path.join(str(ROOT), "inbox.json")


def load_inbox():
    try:
        with open(INBOX_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save_inbox(items):
    with open(INBOX_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def collect():
    """处理收件箱条目。返回标准条目 + 待保留的未处理条目（供上层决定是否落盘）。"""
    items = []
    processed = []
    inbox = load_inbox()
    if inbox:
        print(f"  📥 收件箱: {len(inbox)} 条待处理")
        for entry in inbox:
            url = entry.get("url")
            if not url:
                continue
            try:
                title, desc = extract_page(url)
                items.append({
                    "title": title,
                    "summary": desc,
                    "url": url,
                    "source_name": entry.get("source_name") or host(url),
                    "source_type": entry.get("source_type") or "媒体",
                    "authority": entry.get("authority", 85),
                    "published_at": entry.get("published_at") or to_iso(None),
                    "reason": entry.get("reason"),
                })
                processed.append(entry)
            except Exception as e:
                print(f"  ⚠ 收件箱条目失败 {url}: {e}")
    else:
        print("  📭 收件箱为空")
    return {
        "items": items,
        "health": {},
        # 人工点名条目不做强保险信号门控（信任人工判断）
        "require_topic": False,
        "processed": len(processed),
        "inbox_remaining": [e for e in inbox if e not in processed],
    }
