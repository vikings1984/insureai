#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通道 1：RSS/Atom 信源（国际权威英文信源为主通道）。

在 SOURCES 中填入真实可用的订阅地址（中文保险站点多无公开 RSS，
故默认仅作框架；请按需替换/扩充为已验证的 Feed）。
"""

from xml.etree import ElementTree as ET

from .common import _strip, _text, fetch_url, to_iso

SOURCES = [
    {"name": "Insurance Journal", "type": "媒体", "authority": 84, "rss": "https://www.insurancejournal.com/feed/"},
    {"name": "Reinsurance News", "type": "媒体", "authority": 82, "rss": "https://www.reinsurancene.ws/feed/"},
    {"name": "Artemis (ILS)", "type": "媒体", "authority": 83, "rss": "https://www.artemis.bm/feed/"},
]


def parse_feed(content):
    items = []
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return items
    for it in root.iter("item"):
        items.append({
            "title": _text(it.find("title")),
            "link": _text(it.find("link")),
            "summary": _strip(_text(it.find("description")) or _text(it.find("summary"))),
            "published": _text(it.find("pubDate")) or _text(it.find("dc:date")),
        })
    if not items:
        ns = "{http://www.w3.org/2005/Atom}"
        for en in root.iter(ns + "entry"):
            link = ""
            for l in en.findall(ns + "link"):
                if l.get("href"):
                    link = l.get("href"); break
            items.append({
                "title": _text(en.find(ns + "title")),
                "link": link,
                "summary": _strip(_text(en.find(ns + "summary"))),
                "published": _text(en.find(ns + "updated")),
            })
    return items


def collect(per_source_limit=10):
    """抓取全部 RSS 信源。单个信源失败不影响其他；health.count 为门控前原始条数。"""
    items = []
    health = {}
    for src in SOURCES:
        name = src["name"]
        try:
            raw = parse_feed(fetch_url(src["rss"]))
            ok = bool(raw)
        except Exception as e:
            raw = []; ok = False
            print(f"  ⚠ RSS {name} 失败: {e}")
        health[name] = {"count": len(raw), "ok": ok}
        for it in raw[:per_source_limit]:
            items.append({
                "title": it["title"],
                "summary": it["summary"],
                "url": it["link"],
                "source_name": src["name"],
                "source_type": src["type"],
                "authority": src["authority"],
                "published_at": to_iso(it["published"]),
            })
    return {"items": items, "health": health}
