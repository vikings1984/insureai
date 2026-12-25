#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集通道共享基建：HTTP 抓取、HTML 清洗、时间归一化与内容门控。

本模块只依赖标准库，供 ``ingest/collectors/*`` 各通道复用；不 import 上层模块，
因此依赖方向恒为 ``ingest.collect → collectors.* → common``，不会成环。
"""

import html
import re
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

TIMEOUT = 12
UA = "Mozilla/5.0 (compatible; InsureAIBot/1.0; +https://github.com/vikings1984/insureai)"

# 强保险领域信号词（RSS 入册门控，剔除非保险新闻：泛事故/政务/体育等）
# 刻意排除 policy/claim/report/data/product/digital/capital 等过于泛化的词，
# 因为它们会误命中 "claims three lives"(船只倾覆)、"training requirement"(地方政务) 等噪声。
STRONG_INSURANCE_TERMS = [
    "insurance", "insurer", "insurers", "insured", "reinsurance", "reinsurer",
    "reinsurers", "underwrit", "premium", "premiums", "annuity", "annuities",
    "solvency", "insurtech", "parametric", "broker", "underwriter", "underwriters",
    "actuary", "actuaries", "catastrophe", "catastrophic", "ils", "captive",
    "treaty", "retrocession", "mga", "loss ratio", "combined ratio", "policyholder",
    "policyholders", "bancassurance", "indemnity", "ceding", "cedent",
    "facultative", "proportional", "excess of loss", "insurable", "broking",
    "peril", "lapse", "subrogation", "binding authority", "insurability",
    "保险", "再保险", "承保", "理赔", "保费", "保单", "偿付能力", "年金", "巨灾",
    "险资", "银保", "核保", "责任险", "财险", "寿险", "健康险", "车险", "农险",
    "投保人", "被保险人", "保险人", "精算", "经纪", "中介", "养老", "养老金",
    "代理", "投保", "给付", "免赔", "免责", "险企", "险业", "保险业", "再保",
    "惠民保", "参保", "保险资金", "险资", "保险科技", "智能核保", "智能理赔",
    "互联网保险", "保险代理人", "新能源车险", "健康险", "责任险", "财产险",
]


def is_insurance_relevant(title, summary):
    """RSS 入册门控：标题/摘要须含强保险领域信号，否则视为噪声不入册。"""
    text = (title + " " + summary).lower()
    return any(t in text for t in STRONG_INSURANCE_TERMS)


# ===================== 股市行情噪声过滤 =====================
# 这类内容以股价涨跌 / 资金流向为主题，仅因提及"保险板块"而被采集，
# 对保险从业者无业务参考价值，应在入册时即剔除。
# 关键词与 evaluate_sources.py 的 STOCK_NOISE_KEYWORDS 保持同步并扩展。

# 强信号：标题中出现即判定为行情噪声（无需组合）
STOCK_NOISE_STRONG = [
    # 板块行情
    "板块拉升", "板块走强", "板块反弹", "板块震荡", "板块大涨", "板块下跌",
    "板块暴涨", "板块暴跌", "板块异动", "板块飘红", "板块走低",
    # 涨跌停
    "涨停", "跌停",
    # 资金流向
    "融资客", "主力资金", "净买入", "净卖出", "净流入", "净流出",
    # 行情收评
    "收评", "A股收评", "A股收报",
]

# 弱信号组合：需同时命中「股价语境词」+「股市上下文词」才判定
STOCK_NOISE_PRICE = ["涨幅", "跌幅", "涨超", "跌超", "暴涨", "暴跌", "飘红", "走低", "拉升"]
STOCK_NOISE_CONTEXT = ["保险板块", "保险股", "保险概念", "险企个股", "创业板", "A股", "盘面"]


def is_stock_noise(title, summary=""):
    """检测是否为股市行情噪声。

    判定逻辑：
    1) 标题含强噪声关键词（板块行情 / 涨跌停 / 资金流向 / 收评）→ 直接判定
    2) 标题同时含「股价语境词」和「股市上下文词」→ 判定为行情噪声

    仅检查标题——行情噪声集中在标题中，避免误删摘要中提及股市的深度分析。
    """
    text = title or ""
    # 强信号
    if any(kw in text for kw in STOCK_NOISE_STRONG):
        return True
    # 弱信号组合
    has_price = any(kw in text for kw in STOCK_NOISE_PRICE)
    has_context = any(kw in text for kw in STOCK_NOISE_CONTEXT)
    return has_price and has_context


# ===================== 工具函数 =====================
def fetch_url(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _text(el):
    if el is None or el.text is None:
        return ""
    return html.unescape(el.text.strip())


def _strip(h):
    t = re.sub(r"<[^>]+>", " ", h or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()[:300]


def clean_text(t):
    """去除 HTML 标签与多余空白，用于中文搜索结果标题/摘要清洗（不截断）。"""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def extract_page(url):
    """从文章页抓取标题与摘要"""
    html_text = fetch_url(url)
    title = ""
    m = re.search(r"<meta[^>]+property=[\"']og:title[\"'][^>]+content=[\"']([^\"']+)[\"']", html_text, re.I)
    if not m:
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
    if m:
        title = html.unescape(m.group(1)).strip()
    desc = ""
    for pat in [r"property=[\"']og:description[\"'][^>]+content=[\"']([^\"']+)[\"']",
                r"name=[\"']description[\"'][^>]+content=[\"']([^\"']+)[\"']"]:
        mm = re.search(pat, html_text, re.I)
        if mm:
            desc = html.unescape(mm.group(1)).strip(); break
    return title, _strip(desc) or (title[:120] if title else "")


def to_iso(pub):
    if not pub:
        return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    try:
        dt = parsedate_to_datetime(pub)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except Exception:
        return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def host(url):
    m = re.search(r"https?://([^/]+)/?", url)
    return m.group(1) if m else url


# 兼容拆分前的私有名（collect_research.py 等历史调用）
_host = host
