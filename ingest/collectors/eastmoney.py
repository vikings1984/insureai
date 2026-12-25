#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通道 3：东方财富搜索 API（中文聚合媒体，零额外依赖）。

中文保险站点普遍无公开 RSS，故用搜索 API 补齐中文内容，
解决默认英文 RSS 与中文「保险日报」标题的错位。用 is_insurance_relevant 双重门控防噪声。
"""

import json
import re
import urllib.parse
import urllib.request

from .common import TIMEOUT, UA, clean_text, is_insurance_relevant, to_iso

# 关键词覆盖全部 8 大研究主题 + 主要产品线，确保中文内容分类均衡、无主题盲区。
EASTMONEY_KEYWORDS = [
    ("保险", "industry"),
    ("再保险", "capital_reinsurance"),
    ("养老金融", "pension_finance"),
    ("车险", "product_innovation"),
    ("健康险", "product_innovation"),
    ("保险监管", "regulation"),
    ("保险科技", "digital_transformation"),
    ("巨灾保险", "climate_catastrophe"),
    ("农业保险", "industry"),                # 农险领域
    ("保险资金", "capital_reinsurance"),     # 资管/投资维度
    ("保险AI", "ai_intelligent"),            # AI 智能化
    ("智能核保", "ai_intelligent"),          # AI 智能化（核保场景）
    ("互联网保险", "channel_transformation"),# 渠道转型
    ("保险代理人", "channel_transformation"),# 渠道转型（代理人）
    ("惠民保", "product_innovation"),        # 产品创新（城市定制医疗险）
    ("新能源车险", "product_innovation"),    # 产品创新（新能源车）
    # —— 弱分类专属搜索词（claims/product 占比偏低，加权提升覆盖）——
    ("保险理赔", "claims"),                  # 理赔实务（弱分类）
    ("重疾险", "product_innovation"),        # 产品创新
    ("百万医疗", "product_innovation"),       # 产品创新
    ("养老年金", "pension_finance"),         # 养老
    ("防癌险", "product_innovation"),         # 产品创新
]

# 分类均衡优化：弱分类(理赔/产品)搜索词加权，提升其采集覆盖（默认 per_kw=3）。
EASTMONEY_KW_WEIGHT = {
    "惠民保": 5, "新能源车险": 5, "保险理赔": 6, "重疾险": 5,
    "百万医疗": 5, "养老年金": 5, "防癌险": 5,
    "健康险": 4, "车险": 4, "养老金融": 4,
}
EASTMONEY_API = "https://search-api-web.eastmoney.com/search/jsonp?cb=jQuery&param="


def fetch_eastmoney(per_kw=3):
    """通过东方财富搜索 API 获取中文保险资讯。返回标准条目字典列表。
    每个关键词的每页条数由 EASTMONEY_KW_WEIGHT 覆盖（弱分类加权）。"""
    items = []
    for kw, _hint in EASTMONEY_KEYWORDS:
        kw_per = EASTMONEY_KW_WEIGHT.get(kw, per_kw)
        param = json.dumps({
            "uid": "", "keyword": kw, "type": ["cmsArticleWebOld"],
            "client": "web", "clientType": "web", "clientVersion": "curr",
            "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default",
                       "pageIndex": 1, "pageSize": kw_per, "preTag": "", "postTag": ""}}
        }, ensure_ascii=False)
        url = EASTMONEY_API + urllib.parse.quote(param)
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://search.eastmoney.com/"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                txt = r.read().decode("utf-8", "ignore")
            m = re.search(r"jQuery[\w]*\((.*)\)", txt, re.S)
            if not m:
                continue
            data = json.loads(m.group(1))
            arts = data.get("result", {}).get("cmsArticleWebOld", [])
            for a in arts:
                title = clean_text(a.get("title", ""))
                if not title or len(title) < 6:
                    continue
                content = clean_text(a.get("content", ""))
                # 搜索召回噪声二次门控：搜索 API 会返回与关键词弱相关的结果
                # （如「智能核保」召回「星尘智能完成股改」），须含强保险信号才入册。
                if not is_insurance_relevant(title, content):
                    continue
                pub = (a.get("date", "") or "")[:10]
                pub_iso = (pub + "T00:00:00+08:00") if pub else to_iso(None)
                items.append({
                    "title": title,
                    "summary": content[:200] or title,
                    "url": a.get("url", ""),
                    "source_name": a.get("mediaName", "东方财富"),
                    "source_type": "api",
                    "authority": 82,
                    "published_at": pub_iso,
                    "language": "zh",
                })
        except Exception as e:
            print(f"  ⚠ 东方财富搜索 '{kw}' 失败: {e}")
    return items


def collect(per_kw=3):
    try:
        items = fetch_eastmoney(per_kw=per_kw)
        print(f"  🈶 中文源(东方财富): {len(items)} 条")
        return {"items": items, "health": {"东方财富搜索": {"count": len(items), "ok": True}}}
    except Exception as e:
        print(f"  ⚠ 中文源采集失败: {e}")
        return {"items": [], "health": {"东方财富搜索": {"count": 0, "ok": False}}}
