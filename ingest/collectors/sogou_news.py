#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通道 5：搜狗资讯垂直搜索（联网搜索发现的独立报道，域名级来源）。

与东方财富（聚合媒体）、协会官网（一手行业源）形成第三类「搜索引擎发现」渠道。
关键词按天轮换（每日 3 词防 IP 限流），触发反爬自动跳过该通道。
"""

import time
import urllib.parse

from .common import TIMEOUT, host, is_insurance_relevant, is_stock_noise, to_iso
from .sogou import _rotate_queries, _sogou_session, parse_sogou_results, resolve_sogou_link

SOGOU_NEWS_QUERIES = [
    "保险 监管 政策", "保险公司 产品 发布", "保险 理赔 服务",
    "养老保险 金", "健康险 新规", "车险 改革", "再保险 巨灾", "保险科技 数字化",
]


def fetch_sogou_news(per_q=3):
    """搜狗资讯垂直搜索。返回标准条目字典列表（真实源 URL，来源取域名）。"""
    opener = _sogou_session()
    items = []
    for kw in _rotate_queries(SOGOU_NEWS_QUERIES, 3):
        try:
            url = "https://news.sogou.com/news?query=" + urllib.parse.quote_plus(kw)
            page = opener.open(url, timeout=TIMEOUT).read().decode("utf-8", "ignore")
            if "验证码" in page or "antispider" in page:
                print("  ⚠ 搜狗资讯触发反爬验证，跳过该通道")
                break
            for href, title in parse_sogou_results(page)[:per_q]:
                if not is_insurance_relevant(title, "") or is_stock_noise(title):
                    continue
                real = resolve_sogou_link(opener, href, url)
                if not real:
                    continue
                items.append({
                    "title": title,
                    "summary": title,          # 资讯页摘要不稳定，标题兜底
                    "url": real,
                    "source_name": host(real),
                    "source_type": "媒体",
                    "authority": 76,
                    "published_at": to_iso(None),
                    "language": "zh",
                })
            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠ 搜狗资讯 '{kw}' 失败: {e}")
    return items


def collect(per_q=3):
    try:
        items = fetch_sogou_news(per_q=per_q)
        print(f"  🔎 联网源(搜狗资讯): {len(items)} 条")
        return {"items": items, "health": {"搜狗资讯搜索": {"count": len(items), "ok": True}}}
    except Exception as e:
        print(f"  ⚠ 搜狗资讯采集失败: {e}")
        return {"items": [], "health": {"搜狗资讯搜索": {"count": 0, "ok": False}}}
