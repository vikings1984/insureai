#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通道 6：搜狗微信搜索（发现微信公众号深度文章，来源=公众号账号名）。

链路：搜索页 → /link 跳转（JS 片段拼接真实 URL）→ 文章页
og:title / og:description / 公众号账号名（js_name）。
"""

import html
import re
import time
import urllib.parse

from .common import TIMEOUT, clean_text, is_insurance_relevant, is_stock_noise, to_iso
from .sogou import _sogou_session, parse_sogou_results, resolve_sogou_link

SOGOU_WECHAT_QUERIES = [
    "保险 深度 观察", "巨灾保险 试点", "养老保险 个人养老金",
    "保险科技 人工智能", "保险 理赔 案例", "保险资管 投资",
]


def parse_wechat_article(page):
    """解析微信公众号文章页。返回 (title, summary, account, date)。"""
    def _og(prop):
        m = re.search(r'property=["\']og:' + prop + r'["\'][^>]+content=["\']([^"\']+)["\']', page) or \
            re.search(r'content=["\']([^"\']+)["\'][^>]+property=["\']og:' + prop + r'["\']', page)
        return html.unescape(m.group(1)).strip() if m else ""
    title = _og("title")
    summary = _og("description")
    m = re.search(r'id="js_name"[^>]*>\s*([^<]+?)\s*<', page)
    account = clean_text(m.group(1)) if m else ""
    dm = re.search(r"createTime\s*=\s*'(\d{4}-\d{2}-\d{2})", page) or \
        re.search(r'published_time["\']\s*content=["\'](\d{4}-\d{2}-\d{2})', page)
    date = dm.group(1) if dm else ""
    return title, summary, account, date


def fetch_wechat(per_q=2):
    """搜狗微信搜索：发现微信公众号深度文章。返回标准条目字典列表。

    链路：搜索页 → /link 跳转（JS 片段拼接真实 URL）→ 文章页
    og:title / og:description / 公众号账号名（js_name）。
    """
    opener = _sogou_session()
    items = []
    for kw in SOGOU_WECHAT_QUERIES:
        try:
            url = "https://weixin.sogou.com/weixin?type=2&query=" + urllib.parse.quote_plus(kw)
            page = opener.open(url, timeout=TIMEOUT).read().decode("utf-8", "ignore")
            if "验证码" in page or "antispider" in page:
                print("  ⚠ 搜狗微信触发反爬验证，跳过该通道")
                break
            for href, title in parse_sogou_results(page)[:per_q + 2]:
                if not is_insurance_relevant(title, "") or is_stock_noise(title):
                    continue
                real = resolve_sogou_link(opener, href, url)
                if not real.startswith("https://mp.weixin.qq.com"):
                    continue
                art_title, desc, account, date = "", "", "", ""
                try:
                    art = opener.open(real, timeout=TIMEOUT).read().decode("utf-8", "ignore")
                    art_title, desc, account, date = parse_wechat_article(art)
                except Exception:
                    continue
                # 以文章页 og 元数据为准（搜索页标题可能被截断）
                final_title = art_title or title
                if len(final_title) < 8:
                    continue
                pub = f"{date}T00:00:00+08:00" if date else to_iso(None)
                items.append({
                    "title": final_title,
                    "summary": desc[:200] or final_title,
                    "url": real,
                    "source_name": account or "微信公众号",
                    "source_type": "微信公众号",
                    "authority": 78,
                    "published_at": pub,
                    "language": "zh",
                })
            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠ 搜狗微信 '{kw}' 失败: {e}")
    return items


def collect(per_q=2):
    try:
        items = fetch_wechat(per_q=per_q)
        print(f"  💬 微信公众号: {len(items)} 条")
        return {"items": items, "health": {"微信公众号搜索": {"count": len(items), "ok": True}}}
    except Exception as e:
        print(f"  ⚠ 微信公众号采集失败: {e}")
        return {"items": [], "health": {"微信公众号搜索": {"count": 0, "ok": False}}}
