#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""搜狗通道共享传输层（资讯搜索与微信搜索复用）。

搜狗是唯一深度索引微信公众号文章的搜索引擎；资讯垂直频道补充聚合媒体之外的
独立报道。零依赖（标准库 urllib + CookieJar 会话），国内/CI 均可达。
反爬要点：搜索页与跳转页须共享 Cookie（SNUID 等）；跳转页真实 URL 由 JS 片段拼接。
"""

import html
import re
import time
import urllib.request

from .common import TIMEOUT, clean_text

SOGOU_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _sogou_session():
    """带 Cookie 的会话 opener（搜索页与 /link 跳转页须共享 Cookie）。"""
    import http.cookiejar
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [("User-Agent", SOGOU_UA), ("Accept-Language", "zh-CN,zh;q=0.9")]
    return opener


def parse_sogou_results(page):
    """解析搜狗结果页 <h3><a> 标题块。返回 [(href, title)]，href 为相对 /link 跳转地址。"""
    out = []
    for href, inner in re.findall(
            r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        # 高亮标签替换会在中文字间引入空格，须剔除还原完整词组
        title = re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])', '',
                       clean_text(html.unescape(inner)))
        # 过滤空/过短与导航项
        if len(title) >= 8 and "搜狗" not in title[:6]:
            out.append((html.unescape(href).replace(" ", "%20"), title))
    return out


def resolve_sogou_link(opener, href, referer):
    """跟随搜狗 /link 跳转页，拼接 JS 片段得到真实文章 URL。失败返回空串。"""
    link_url = "https://weixin.sogou.com" + href if href.startswith("/") else href
    req = urllib.request.Request(link_url, headers={"Referer": referer})
    page = opener.open(req, timeout=TIMEOUT).read().decode("utf-8", "ignore")
    url = "".join(re.findall(r"url \+= '([^']*)'", page))
    return url if url.startswith("http") else ""


def _rotate_queries(queries, count):
    """按天轮换查询词：每次运行只取 count 个，起点随日期偏移。

    降低单次请求量（防搜狗 IP 限流），跨天自动覆盖全部关键词。
    CI 每天 4 次运行，全部词组约 2 天轮完一遍。
    """
    day = time.gmtime().tm_yday
    start = day % len(queries)
    return (queries[start:] + queries[:start])[:count]
