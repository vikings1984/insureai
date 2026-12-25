#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
InsureAI 自动采集管道 (collect.py)
=====================================
零依赖（仅 Python 标准库）。让"发布资讯"的成本趋近于零。

两条采集通道（任一可用即可）：
  1) RSS/Atom 信源：在 SOURCES 中填入真实可用的订阅地址（中文保险站点多无公开 RSS，
     故默认仅作框架；请按需替换/扩充为已验证的 Feed）。
  2) 收件箱 ingestion：把你想收录的真实文章链接放进 inbox.json
     （[{ "url": "...", "source_name": "...", "source_type": "..." }]），
     管道会自动抓取标题/摘要、评分、分类、去重并合并。这是最可靠的主通道。

流程：抓取 → 评分(0-100) → 研究主题分类 → Levenshtein 去重(相似度≥0.82) →
      增量合并(不覆盖既有精选) → 重算 days / source_health → 写回 data.json。

容错：单个信源超时/失败不影响其他；全部失败则保留既有数据并仅刷新统计。

用法：
    python3 collect.py                # 执行采集并合并
    python3 collect.py --dry-run      # 仅预览将新增条目，不写文件
    python3 collect.py --limit 10     # 每个 RSS 信源最多取 10 条
"""

import json
import statistics
import sys
import os
import re
import time
import html
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

# ===================== 配置 =====================
from core.paths import ROOT
HERE = str(ROOT)
DATA_PATH = os.path.join(HERE, "data.json")
INBOX_PATH = os.path.join(HERE, "inbox.json")
TIMEOUT = 12
UA = "Mozilla/5.0 (compatible; InsureAIBot/1.0; +https://github.com/vikings1984/insureai)"

# 通道 1：RSS 信源（国际权威英文信源为主通道）
SOURCES = [
    {"name": "Insurance Journal", "type": "媒体", "authority": 84, "rss": "https://www.insurancejournal.com/feed/"},
    {"name": "Reinsurance News", "type": "媒体", "authority": 82, "rss": "https://www.reinsurancene.ws/feed/"},
    {"name": "Artemis (ILS)", "type": "媒体", "authority": 83, "rss": "https://www.artemis.bm/feed/"},
]

# 研究主题关键词
RESEARCH_TOPICS = {
    "ai_intelligent": ["人工智能", "AI", "大模型", "智能核保", "智能理赔", "智能体", "Agent", "科技",
                        "artificial intelligence", "generative ai", "insurtech", "automation"],
    "pension_finance": ["养老", "年金", "退休", "养老金", "第三支柱", "个人养老金", "pension", "annuity", "retirement"],
    "product_innovation": ["产品", "创新", "UBI", "惠民保", "参数化", "健康险", "医疗险", "重疾险", "车险",
                            "医疗", "医保", "保单", "寿险", "慢病", "product", "launch", "parametric",
                            "health insurance", "motor", "life insurance"],
    "channel_transformation": ["代理人", "银保", "渠道", "互联网保险", "线上化", "中介", "agent", "broker",
                                "distribution", "digital", "经代", "网销", "电销", "保险超市", "直播带货",
                                "短视频", "内容营销", "私域", "社群", "bancassurance", "online sales",
                                "telesales"],
    "capital_reinsurance": ["再保险", "巨灾", "偿付能力", "ILS", "续转", "资本", "并购", "投资", "险资", "资管",
                             "reinsurance", "catastrophe", "capital", "merger", "investment", "solvency"],
    "climate_catastrophe": ["气候", "自然灾害", "台风", "洪灾", "极端天气", "巨灾保险", "农业保险", "指数",
                             "climate", "natural catastrophe", "flood", "wildfire", "hurricane", "parametric",
                             "地震", "旱灾", "雪灾", "冰冻", "海啸", "泥石流", "山火", "高温", "寒潮",
                             "防灾", "减灾", "应急", "灾害预警", "巨灾模型", "灾害管理",
                             "drought", "earthquake", "tsunami"],
    "digital_transformation": ["数字化", "保险科技", "InsurTech", "核心系统", "区块链", "数据中台", "digital",
                                "blockchain", "core system", "data",
                                "云计算", "大数据", "信息系统", "电子化", "无纸化", "智能合约",
                                "SaaS", "云原生", "微服务", "数字转型", "数字保险", "科技赋能", "上云",
                                "DevOps", "IT架构",
                                "信息化", "技术架构", "科技投入"],
    "regulatory_change": ["监管", "合规", "C-ROSS", "IFRS 17", "金融监管总局", "行政处罚", "政策", "处罚",
                           "regulation", "compliance", "regulator", "ifrs 17", "policy", "fine",
                           "偿二代", "消费者权益保护", "消保", "反洗钱", "AML", "公司治理", "关联交易",
                           "内控", "监管科技", "RegTech", "consumer protection"],
}

SCORE_BOOST = [
    (["人工智能", "AI", "大模型", "智能体", "Agent", "insurtech", "generative ai"], 6),
    (["养老", "巨灾", "偿付能力", "气候", "碳中和", "reinsurance", "catastrophe", "solvency", "ils"], 5),
    (["监管", "合规", "处罚", "办法", "指引", "regulation", "compliance", "regulator", "fine"], 4),
    (["创新", "首发", "首个", "突破", "launch", "unveils", "parametric"], 3),
    (["产品", "渠道", "数字化", "product", "digital"], 2),
]

# 负向信号：人事/通稿/泛观点降分，避免「任命类」长期霸占高分
SCORE_PENALTY = [
    (["appoints", "appointed", "appointment", "names ", "出任", "任命", "履新", "就任", "加盟"], -8),
    (["wins award", "honored for", "honoured for", "获奖", "表彰"], -6),
    (["viewpoint", "opinion", "社论", "评论员"], -3),
]

# 评级/信用强信号 → 研究主题强制倾向资本与再保险
_RATING_TOPIC_KWS = [
    "am best", "moody", "fitch", "s&p", "standard & poor",
    "credit rating", "issuer credit", "financial strength",
    "评级", "信用评级", "展望",
]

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


# ===================== 中文保险资讯源（东方财富搜索 API） =====================
# 零额外依赖（标准库 urllib）。中文保险站点普遍无公开 RSS，故用搜索 API 补齐中文内容，
# 解决默认英文 RSS 与中文“保险日报”标题的错位。用 is_insurance_relevant 双重门控防噪声。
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


# ===================== 中文权威行业源（中国保险行业协会官网） =====================
# 独立于东方财富的「聚合」模式，直接抓取保险行业协会官网（行业协会/监管一手信源）。
# 标准库 urllib，零额外依赖；首页即保险资讯流，文章页 <meta description> 可作摘要。
# 与东方财富形成「聚合媒体 + 一手行业源」的真正渠道多样化。
IACHINA_HOME = "https://www.iachina.cn/"
IACHINA_HOST = "https://www.iachina.cn"


def _iachina_summary(url):
    """抓取协会文章页 <meta name=description> 作为摘要（失败则回退空串）。"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": IACHINA_HOME})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            t = r.read().decode("utf-8", "ignore")
        m = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']', t, re.I)
        if m:
            s = html.unescape(m.group(1)).strip()
            if len(s) >= 10:
                return s[:220]
    except Exception:
        pass
    return ""


def fetch_iachina(per_art=10):
    """中国保险行业协会官网（权威行业源）。返回标准条目字典列表。"""
    items = []
    seen_paths = set()
    try:
        req = urllib.request.Request(IACHINA_HOME, headers={"User-Agent": UA, "Referer": IACHINA_HOME})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            home = r.read().decode("utf-8", "ignore")
    except Exception as e:
        print(f"  ⚠ 中国保险行业协会首页获取失败: {e}")
        return items
    # 仅取官网内部 /art/ 文章链接（排除首页混入的 nfra 等外链）
    links = re.findall(
        r'<a[^>]+href="(?:https?://www\.iachina\.cn)?(/art/[^"]+\.html)"[^>]*>(.*?)</a>',
        home, re.S)
    candidates = []
    for path, raw in links:
        if path in seen_paths:
            continue
        seen_paths.add(path)
        title = clean_text(raw)
        if len(title) < 10:
            continue
        # 协会官网几乎全为保险内容，仍用强信号二次门控防菜单/导航噪声
        if not is_insurance_relevant(title, ""):
            continue
        # 发布日期直接来自 URL 路径 /art/YYYY/M/D/
        dm = re.search(r'/art/(\d{4})/(\d{1,2})/(\d{1,2})/', path)
        pub_iso = (f"{int(dm.group(1)):04d}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
                   f"T00:00:00+08:00") if dm else to_iso(None)
        candidates.append({"title": title, "url": IACHINA_HOST + path, "published_at": pub_iso})
    # 取前 per_art 条，抓正文摘要（按首页顺序，大致最新在前）
    for c in candidates[:per_art]:
        summary = _iachina_summary(c["url"]) or c["title"]
        items.append({
            "title": c["title"],
            "summary": summary,
            "url": c["url"],
            "source_name": "中国保险行业协会",
            "source_type": "行业协会",
            "authority": 90,
            "published_at": c["published_at"],
            "language": "zh",
        })
    return items


# ===================== 搜狗搜索通道（联网资讯搜索 + 微信公众号文章） =====================
# 搜狗是唯一深度索引微信公众号文章的搜索引擎；资讯垂直频道补充聚合媒体之外的
# 独立报道。零依赖（标准库 urllib + CookieJar 会话），国内/CI 均可达。
# 与东方财富（聚合媒体）、协会官网（一手行业源）形成第三类「搜索引擎发现」渠道。
# 反爬要点：搜索页与跳转页须共享 Cookie（SNUID 等）；跳转页真实 URL 由 JS 片段拼接。

SOGOU_NEWS_QUERIES = [
    "保险 监管 政策", "保险公司 产品 发布", "保险 理赔 服务",
    "养老保险 金", "健康险 新规", "车险 改革", "再保险 巨灾", "保险科技 数字化",
]
SOGOU_WECHAT_QUERIES = [
    "保险 深度 观察", "巨灾保险 试点", "养老保险 个人养老金",
    "保险科技 人工智能", "保险 理赔 案例", "保险资管 投资",
]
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


def _rotate_queries(queries, count):
    """按天轮换查询词：每次运行只取 count 个，起点随日期偏移。

    降低单次请求量（防搜狗 IP 限流），跨天自动覆盖全部关键词。
    CI 每天 4 次运行，全部词组约 2 天轮完一遍。
    """
    day = time.gmtime().tm_yday
    start = day % len(queries)
    return (queries[start:] + queries[:start])[:count]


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
                    "source_name": _host(real),
                    "source_type": "媒体",
                    "authority": 76,
                    "published_at": to_iso(None),
                    "language": "zh",
                })
            time.sleep(0.5)
        except Exception as e:
            print(f"  ⚠ 搜狗资讯 '{kw}' 失败: {e}")
    return items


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


def infer_topic(title, summary):
    """标题加权计分；评级类强制 capital_reinsurance；无命中返回 None（不再默认 product_innovation）。"""
    title_l = (title or "").lower()
    sum_l = (summary or "").lower()
    # 评级强信号优先
    blob = title_l + " " + sum_l
    if any(k in blob for k in _RATING_TOPIC_KWS):
        return "capital_reinsurance"
    scores = {}
    for t, kws in RESEARCH_TOPICS.items():
        c = 0
        for kw in kws:
            k = kw.lower()
            if k in title_l:
                c += 2
            elif k in sum_l:
                c += 1
        if c:
            scores[t] = c
    return max(scores, key=scores.get) if scores else None


def score_item(title, summary, authority):
    text = (title + " " + summary).lower()
    s = authority
    for kws, boost in SCORE_BOOST:
        if any(k.lower() in text for k in kws):
            s += boost
    for kws, pen in SCORE_PENALTY:
        if any(k.lower() in text for k in kws):
            s += pen
    # 纯人事且无监管/资本强信号：上限 78
    is_hr = any(k in text for k in ("appoints", "appointed", "出任", "任命", "履新"))
    strong = any(k in text for k in (
        "regulation", "regulator", "solvency", "监管", "偿付能力",
        "am best", "评级",
    ))
    if is_hr and not strong:
        s = min(s, 78)
    return max(55, min(95, s))


def lev_ratio(a, b):
    a, b = a.lower(), b.lower()
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if la == 0 or lb == 0:
        return 0.0
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return 1.0 - prev[lb] / max(la, lb)


def is_dup(title, existing_titles, threshold=0.82):
    return any(lev_ratio(title, t) >= threshold for t in existing_titles)


# 短英文/易歧义词用「词边界」匹配，避免子串误命中：
# "law"→lawyer/lawsuit、"life"→lifestyle/lifecycle、"motor"→motorway、
# "green"→greenhouse、"fine"→finance/define。CJK 关键词仍用子串匹配。
_BOUNDARY_KWS = {"law", "life", "motor", "green", "fine", "ai"}


def _kw_in(kw, text):
    kw = kw.lower()
    if kw in _BOUNDARY_KWS:
        return re.search(r"\b" + re.escape(kw) + r"\b", text) is not None
    return kw in text


def _category(title, summary):
    """分类逻辑（5 类）。industry 为兜底类——任何未命中具体规则的内容归入 industry，
    故具体类关键词必须足够精准，避免 industry 过度膨胀（分类均衡优化）。"""
    text = (title + " " + summary).lower()
    # 1) 监管（最具体，优先避免误归类）
    if any(_kw_in(k, text) for k in ["监管", "办法", "指引", "处罚", "合规", "政策", "regulation", "compliance",
                               "regulator", "fine", "ifrs", "行政处罚", "金融监管总局"]):
        return "regulation"
    # 2) 理赔（保险实务核心；用精准词，避免"案例/纠纷/判决"等泛词误命中）
    if any(_kw_in(k, text) for k in ["理赔", "赔付", "赔款", "索偿", "保险欺诈", "反欺诈", "车险理赔",
                               "健康险理赔", "医疗险理赔", "理赔服务", "理赔案例", "理赔纠纷",
                               "理赔时效", "快赔", "claim", "lawsuit", "settlement", "verdict", "claims"]):
        return "claims"
    # 3) 产品（产品创新/上市/备案）
    if any(_kw_in(k, text) for k in ["产品", "首发", "推出", "上线", "惠民保", "新能源车险", "重疾险",
                               "百万医疗", "养老年金", "防癌险", "宠物险", "专属商业养老",
                               "创新型产品", "备案", "新品", "产品升级", "产品上市",
                               "launch", "unveils", "introduces", "product"]):
        return "product"
    # 4) 研究（研报/分析/趋势）
    if any(_kw_in(k, text) for k in ["研报", "报告", "研究表明", "sigma", "白皮书", "咨询", "咨询报告",
                               "分析", "洞察", "趋势", "展望", "解读", "深度", "测算", "研究",
                               "report", "research", "whitepaper", "study"]):
        return "research"
    return "industry"


# ===================== 主流程 =====================
def run(dry_run=False, per_source_limit=10):
    data = load_existing()
    existing = data.get("news", [])
    existing_titles = [n.get("title", "") for n in existing]
    collected = []
    source_health = {}
    source_stats = {}  # P1-2：每信源 ingested/dup/noise/non_relevant 计数（供 Source Health 计算）
    next_id = max((n.get("id", 0) for n in existing), default=0) + 1

    # 通道 1：RSS
    for src in SOURCES:
        name = src["name"]
        try:
            raw = parse_feed(fetch_url(src["rss"]))
            ok = bool(raw)
        except Exception as e:
            raw = []; ok = False
            print(f"  ⚠ RSS {name} 失败: {e}")
        source_health[name] = {"count": len(raw), "ok": ok}
        for it in raw[:per_source_limit]:
            _ingest(it["title"], it["summary"], it["link"], src["name"], src["type"],
                    src["authority"], to_iso(it["published"]), existing_titles, collected,
                    require_topic=True, stats=source_stats)
            next_id += 1

    # 通道 2：收件箱
    inbox = load_inbox()
    if inbox:
        print(f"  📥 收件箱: {len(inbox)} 条待处理")
        processed = []
        for entry in inbox:
            url = entry.get("url")
            if not url:
                continue
            try:
                title, desc = extract_page(url)
                sname = entry.get("source_name") or _host(url)
                stype = entry.get("source_type") or "媒体"
                auth = entry.get("authority", 85)
                _ingest(title, desc, url, sname, stype, auth,
                        entry.get("published_at") or to_iso(None),
                        existing_titles, collected, reason=entry.get("reason"),
                        stats=source_stats)
                processed.append(entry)
            except Exception as e:
                print(f"  ⚠ 收件箱条目失败 {url}: {e}")
        if processed and not dry_run:
            save_inbox([e for e in inbox if e not in processed])  # 清空已处理
    else:
        print("  📭 收件箱为空")

    # 通道 3：中文搜索 API（东方财富，零额外依赖）— 补齐中文内容，解决中英文错位
    try:
        zh_items = fetch_eastmoney(per_kw=3)
        for it in zh_items:
            _ingest(it["title"], it["summary"], it["url"], it["source_name"], it["source_type"],
                    it["authority"], it["published_at"], existing_titles, collected,
                    require_topic=True, stats=source_stats)
        source_health["东方财富搜索"] = {"count": len(zh_items), "ok": True}
        print(f"  🈶 中文源(东方财富): {len(zh_items)} 条")
    except Exception as e:
        source_health["东方财富搜索"] = {"count": 0, "ok": False}
        print(f"  ⚠ 中文源采集失败: {e}")

    # 通道 4：中国保险行业协会官网（权威行业一手源，独立于东方财富聚合）
    try:
        ia_items = fetch_iachina(per_art=10)
        for it in ia_items:
            _ingest(it["title"], it["summary"], it["url"], it["source_name"], it["source_type"],
                    it["authority"], it["published_at"], existing_titles, collected,
                    require_topic=True, stats=source_stats)
        source_health["中国保险行业协会"] = {"count": len(ia_items), "ok": True}
        print(f"  🏛 中文源(保险行业协会): {len(ia_items)} 条")
    except Exception as e:
        source_health["中国保险行业协会"] = {"count": 0, "ok": False}
        print(f"  ⚠ 保险行业协会采集失败: {e}")

    # 通道 5：搜狗资讯搜索（联网搜索发现的独立报道，域名级来源）
    try:
        sg_items = fetch_sogou_news(per_q=3)
        for it in sg_items:
            _ingest(it["title"], it["summary"], it["url"], it["source_name"], it["source_type"],
                    it["authority"], it["published_at"], existing_titles, collected,
                    require_topic=True, stats=source_stats)
        source_health["搜狗资讯搜索"] = {"count": len(sg_items), "ok": True}
        print(f"  🔎 联网源(搜狗资讯): {len(sg_items)} 条")
    except Exception as e:
        source_health["搜狗资讯搜索"] = {"count": 0, "ok": False}
        print(f"  ⚠ 搜狗资讯采集失败: {e}")

    # 通道 6：搜狗微信搜索（公众号深度文章，来源=公众号账号名）
    try:
        wx_items = fetch_wechat(per_q=2)
        for it in wx_items:
            _ingest(it["title"], it["summary"], it["url"], it["source_name"], it["source_type"],
                    it["authority"], it["published_at"], existing_titles, collected,
                    require_topic=True, stats=source_stats)
        source_health["微信公众号搜索"] = {"count": len(wx_items), "ok": True}
        print(f"  💬 微信公众号: {len(wx_items)} 条")
    except Exception as e:
        source_health["微信公众号搜索"] = {"count": 0, "ok": False}
        print(f"  ⚠ 微信公众号采集失败: {e}")

    # 通道落盘：不可变 Raw Snapshot（P0-4）——在写 data.json 之前为每个新 item 落盘，
    # 使任意 Evidence 可经 Article → Snapshot → Original URL 回溯（方案 §4.3 / 附录 B）。
    if not dry_run:
        try:
            from ingest.snapshot import build_snapshot, persist_snapshot
            for c in collected:
                snap = build_snapshot(
                    c.get("title", ""), c.get("summary", ""), c.get("source_url", ""),
                    c.get("source_name", ""), c.get("source_type", ""), c.get("published_at"),
                )
                c["snapshot_id"] = persist_snapshot(snap)
        except Exception as e:
            print(f"  ⚠ Snapshot 落盘失败（不影响采集）: {e}")

    # 合并
    merged = existing + collected
    # 存量噪声清洗：剔除历史采集的股市行情噪声（板块行情/涨跌停/资金流向/收评）
    before_noise = len(merged)
    merged = [n for n in merged if not is_stock_noise(n.get("title", ""), n.get("summary", ""))]
    removed_noise = before_noise - len(merged)
    if removed_noise:
        print(f"  🗑 股市行情噪声清洗: 剔除 {removed_noise} 条")
    merged.sort(key=lambda x: x.get("published_at", ""), reverse=True)
    # 分类均衡优化：用最新 _category 逻辑对所有条目重跑分类，
    # 使历史条目的分类随逻辑改进而修正（改进可持久化到每日 CI）。
    for n in merged:
        n["category"] = _category(n.get("title", ""), n.get("summary", ""))
        # 同步刷新自动推荐理由与研究主题（人工在 inbox 写死的 reason 若需保留可加 curated 标记；此处统一重算以纠历史错配）
        n["research_topic"] = infer_topic(n.get("title", ""), n.get("summary", ""))
        n["reason"] = auto_reason(
            n.get("title", ""), n.get("summary", ""),
            n.get("source_name", ""), n.get("source_type", ""),
            n.get("category", "industry"), n.get("ai_score", 70),
            n.get("research_topic"),
        )
        # 对存量条目轻量重算分（authority 不可得时用原分作下限参考）
        try:
            n["ai_score"] = score_item(
                n.get("title", ""), n.get("summary", ""),
                max(60, int(n.get("ai_score") or 70)),
            )
        except Exception:
            pass

    # 体积控制：保留近 120 天，或高分，或有精选痕迹
    RETAIN_DAYS = 120
    RETAIN_MIN_SCORE = 80
    if "--no-prune" not in sys.argv:
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        cutoff = (_dt.now(_tz.utc) - _td(days=RETAIN_DAYS)).strftime("%Y-%m-%d")
        before = len(merged)

        def _keep(n):
            d = (n.get("published_at") or "")[:10]
            if d >= cutoff:
                return True
            if (n.get("ai_score") or 0) >= RETAIN_MIN_SCORE:
                return True
            if n.get("date_verified") or n.get("is_research_report"):
                return True
            return False

        merged = [n for n in merged if _keep(n)]
        removed = before - len(merged)
        if removed:
            print(f"  🗜 历史裁剪: 剔除 {removed} 条（保留近{RETAIN_DAYS}天/高分/精选）")

    for i, n in enumerate(merged, 1):
        n["id"] = i

    _sync_sources(data, merged)
    days = _rebuild_days(merged)
    _merge_source_health(data, source_health, merged, source_stats)

    if dry_run:
        print(f"\n[dry-run] 将新增 {len(collected)} 条，合并后共 {len(merged)} 条。")
        for c in collected[:12]:
            print(f"  + [{c['ai_score']}] {c['title'][:42]}")
        return

    # 英文资讯免费翻译为中文（标题/摘要补充 title_zh/summary_zh，带持久化缓存）
    try:
        from ingest import translate
        translate.translate_news(merged, budget=40)
    except Exception as e:
        print(f"  ⚠ 翻译通道失败（不影响采集）: {e}")

    data["news"] = merged
    data["days"] = days
    data["version"] = bump_version(data.get("version", "2.2.2"))
    data["last_updated"] = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"\n✅ 采集完成：新增 {len(collected)} 条，合并后共 {len(merged)} 条，版本 {data['version']}")
    print(f"   days 天数: {len(days)}；source_health 信源: {len(data.get('source_health', {}))}")


# ---- 自动推荐理由生成（内容感知、低模板化）----
_CATEGORY_CN = {
    "regulation": "监管动态",
    "product": "产品创新",
    "industry": "行业动态",
    "research": "研究洞察",
    "claims": "理赔服务",
}

# 主题关键词 -> (短标签, [价值说明从句池，无句末标点])。
# 命中不同关键词即生成不同理由；同一主题给 2–3 句从句池，按标题稳定校验和选句，
# 避免“同一主题千篇一律”。从句尽量点出“为什么值得看”。
# 顺序即优先级：理赔服务置于监管合规之前，避免 "lawsuit" 被 "law" 子串误标为监管。
_THEME_HINTS = [
    # 人事优先，避免被评级/地缘宽词误吃
    (("appoints", "appointed", "appointment", "names as", "出任", "任命", "履新", "就任", "新任"), "人事与组织", [
        "人事变动反映公司战略重心与治理结构调整",
        "关键岗位更替往往预示业务线或区域扩张节奏变化",
        "管理层调整是观察险企下一阶段经营重点的窗口",
    ]),
    # 评级：去掉单独的 upgrade/positive/stable/negative/revised 等宽词
    (("评级", "outlook to", "credit rating", "issuer credit", "financial strength",
      "downgrade", "affirmed", "am best", "moody's", "moody", "s&p", "fitch",
      "标普", "穆迪", "惠誉", "信用评级"), "评级与信用观察", [
        "评级机构对保险公司的信用与展望调整，直接影响融资成本与市场信心",
        "信用展望的下调或上调，往往预示险企资本与盈利端的边际变化",
        "评级行动是观察行业信用风险与资本充足度的重要窗口",
    ]),
    # 地缘：去掉单独的 attack/vessel/shipping 等易误伤词
    (("geopolitical", "sanctions", "hormuz", "strait of", "naval blockade",
      "战争险", "制裁", "地缘政治", "军事冲突"), "地缘政治与战争风险", [
        "地缘冲突与航运袭击事件考验特殊风险与战争险的定价及承保边界",
        "区域性冲突推高航运与能源风险，特殊险种的供给与价格随之波动",
        "战争与制裁风险外溢，倒逼再保险与货主重新审视风险敞口",
    ]),
    (("mutual", "mutuals", "reciprocal", "brotherhood"), "相互保险", [
        "相互保险组织的资本结构与会员治理模式，为中小险企提供差异化参照",
        "会员制治理下的盈余分配机制，影响相互保险的长期经营稳定性",
        "相互保险在农险、信保等细分领域展现出独特的风控优势",
    ]),
    (("美国财险", "美国财产险", "US property", "commercial insurance", "property insurance", "property and casualty"), "美国财险市场", [
        "美国财产险市场的费率、承保与诉讼环境变化，具跨境参照价值",
        "美国巨灾与责任险的费率周期，常领先反映全球财险定价趋势",
        "美国各州诉讼环境与监管取向，影响财险承保利润与产品供给",
    ]),
    (("新能源车险", "新能源汽车", "EV", "electric", "motor"), "新能源车险", [
        "新能源车的赔付结构与风险特征不同于燃油车，定价与风控模型正在重构",
        "三电系统与自动驾驶数据，正在重塑车险的定价与理赔逻辑",
        "新能源车险的高赔付率，倒逼险企重构精算与渠道策略",
    ]),
    (("养老", "养老金", "年金", "长护", "专属商业养老", "第三支柱", "pension", "retirement", "annuity", "longevity"), "养老与长期护理", [
        "应对人口老龄化的第三支柱与长护险制度建设进入加速期",
        "个人养老金与商业长护的税优与产品供给，决定银发金融的覆盖深度",
        "长寿风险与照护成本上升，推动养老与健康管理服务加速融合",
    ]),
    (("健康险", "医疗险", "重疾", "百万医疗", "防癌", "带病体", "health", "medical", "life"), "健康险", [
        "健康险从规模扩张转向精细化定价、带病体拓展与健康管理服务",
        "医保外补充保障与带病体产品，是健康险下一个增长锚点",
        "健康险正从赔付款转向“保险+健康服务”的全周期经营",
    ]),
    (("巨灾", "农险", "指数保险", "农业保险", "气候风险", "参数化", "catastrophe", "nat cat", "cat bond", "parametric", "climate", "flood", "hurricane", "wildfire", "cyclone"), "巨灾与农业保险", [
        "气候风险上升推动指数化、参数化理赔在农险与巨灾险中普及",
        "极端天气频发抬升巨灾损失，再保资本与公共机制亟需协同",
        "参数化理赔以触发即赔替代定损，显著提升农险与巨灾的时效性",
    ]),
    (("偿付能力", "资本", "充足率", "风险综合评级", "solvency", "capital"), "偿付能力", [
        "资本约束直接决定险企的展业空间与产品设计节奏",
        "偿付能力充足率波动，折射出险企资产配置与风险偏好的变化",
        "偿二代二期下资本口径收紧，倒逼险企优化业务结构与投资",
    ]),
    (("理赔", "赔付", "反欺诈", "欺诈", "快赔", "代位", "claims", "settlement", "lawsuit", "fraud"), "理赔服务", [
        "理赔时效与反欺诈能力是客户体验与险企风控的核心",
        "快赔与线上理赔重塑客户触点，也考验险企的数据与风控底座",
        "理赔反欺诈从规则走向模型，直接改善综合成本率",
    ]),
    (("大模型", "智能体", "人工智能", "智能核保", "智能理赔", "保险科技", "数字化", "insurtech", "automation",
      "ai", "generative ai", "artificial intelligence"), "保险科技与 AI", [
        "大模型与智能体正重塑核保、理赔与客户服务的作业方式",
        "AI 在反欺诈与精算中的应用，正在压缩保险作业的边际成本",
        "保险科技从渠道线上化走向核心作业智能化",
    ]),
    (("监管", "办法", "指引", "行政处罚", "合规", "金融监管总局", "监管规则", "regulat", "compliance", "law", "ruling", "法案"), "监管合规", [
        "监管规则持续细化，划定业务创新的合规边界",
        "行政处罚与合规检查趋严，倒逼险企夯实内控与消保",
        "监管沙盒与规则更新，为产品创新留出边际空间",
    ]),
    (("渠道", "中介", "代理人", "银保", "互联网保险", "broker", "agency"), "渠道变革", [
        "互联网与中介渠道占比提升，倒逼传统代理人渠道转型",
        "银保与经代渠道的利益重构，改变保费结构与费差贡献",
        "短视频与内容化获客，正在改写保险销售渠道的流量逻辑",
    ]),
    (("再保险", "sigma", "瑞再", "慕再", "reinsurance", "retro", "treaty", "retrocession"), "再保险", [
        "再保险续约价格与资本供需，决定直保公司的风险转移成本",
        "再保险周期的松紧，直接传导到直保的承保能力与费率",
        "巨灾损失累积推动再保条款收紧，影响直保资本效率",
    ]),
    (("出口信用", "信用保险", "一带一路", "credit insurance", "trade credit"), "信用保险", [
        "信用保险为外贸与跨境投资提供风险缓冲",
        "全球贸易摩擦与买方违约上升，抬升出口信保的赔付与需求",
        "政策性出口信保的覆盖面，关系外贸企业的接单信心",
    ]),
    (("康养", "居家养老", "医养"), "康养与医养结合", [
        "康养与医养结合正成为“保险+服务”生态的主要落地方向",
        "养老社区与居家照护的支付闭环，是险企布局康养的关键",
        "保险资金对接康养设施，形成长周期资产负债联动",
    ]),
    (("ILS", "cat bond", "spread", "层"), "保险连接证券(ILS)", [
        "巨灾债券与参数化转移工具，为再保险资本提供另类供给",
        "ILS 市场扩容，为巨灾风险提供传统再保之外的资本出口",
        "参数化与侧挂车等结构化工具，提升巨灾资本的流动性",
    ]),
    (("cyber", "勒索", "网络安全"), "网络安全保险", [
        "勒索与数据风险上升，推动网络安全险承保规则重构",
        "关键基础设施频遭攻击，网络安全险的保单条款持续收紧",
        "网安险从责任补偿走向“保险+安全服务”的前置防御",
    ]),
    (("ESG", "green", "sustainab", "绿色"), "气候与 ESG", [
        "气候与 ESG 议题正重塑保险资金投向与风险敞口",
        "绿色资产与转型风险定价，成为险资配置的新约束",
        "ESG 披露趋严，倒逼险企把可持续纳入承保与投资全流程",
    ]),
    (("insurtech", "startup", "融资", "funding", "venture"), "保险科技融资", [
        "保险科技创企与融资动向，反映行业数字化投入方向",
        "创企融资冷暖，是保险科技商业化拐点的先行指标",
        "资本向特定赛道集中，预示下一阶段数字化的重点场景",
    ]),
]

# 分类兜底价值说明（未命中具体主题时使用）
_CAT_VALUE = {
    "regulation": "对行业合规经营与业务边界具有指引意义",
    "product": "反映保险产品在保障责任与形态上的创新方向",
    "claims": "关乎理赔体验与保险欺诈治理的实务进展",
    "research": "提供数据与方法论，可作为研判行业走势的参考",
    "industry": "反映保险市场格局与经营环境的最新变化",
}

# 来源级主题提示：对标题/摘要未命中关键词、但来源本身有稳定定位的条目（如英文聚合源）兜底，
# 避免落入泛化分类句。只给定位高度聚焦的来源兜底；综合性门户不兜底，防止千篇一律。
_SOURCE_HINTS = {
    "Reinsurance News": ("再保险", "再保险续约价格与资本供需，决定直保公司的风险转移成本"),
    "Artemis (ILS)": ("保险连接证券(ILS)", "巨灾债券与参数化工具，为再保险资本提供另类供给"),
    "瑞士再保险": ("再保险", "瑞再的 sigma 报告与巨灾数据，是直保产品设计的风标"),
    "慕尼黑再保险": ("再保险", "慕再的巨灾与定价观点，对再保险周期有指示意义"),
}

# 多种开篇句式，按标题稳定校验和选择，保证重跑幂等、且不同条目句式不一
_OPENERS_THEME = [
    "本文聚焦{label}，{clause}。",
    "围绕{label}，{clause}。",
    "{label}是本期值得关注的方向：{clause}。",
    "从{label}切入，{clause}。",
    "聚焦{label}这一议题，{clause}。",
    "就{label}而言，{clause}。",
]
_OPENERS_CAT = [
    "这是一条{ccat}资讯，{clause}。",
    "{ccat}方面，{clause}。",
    "本期{ccat}值得留意：{clause}。",
    "从{ccat}视角看，{clause}。",
]

# 高相关度时的关注提示（仅高分添加；用句式池避免每条都出现造成新模板）
_ATTENTION_HIGH = [
    "内容相关度高，建议优先关注。",
    "信息密度高，值得重点阅读。",
    "对把握行业动向具有较高价值。",
]
_ATTENTION_MID = [
    "具有较高行业参考价值。",
    "可作为了解行业动态的切入。",
    "值得从业人员留意。",
]


def _stable_idx(s, n=4):
    """稳定校验和（不依赖 hash seed），保证脚本多次运行选择一致、CI 幂等。"""
    return sum(ord(c) for c in s) % n


def _match_theme(title, summary):
    """多候选打分：标题命中×2、摘要×1；得分<2 不套主题，避免宽词误配。"""
    title_l = (title or "").lower()
    sum_l = (summary or "").lower()
    best_label, best_clause, best_score = None, None, -1
    for kws, label, clauses in _THEME_HINTS:
        score = 0
        for k in kws:
            if _kw_in(k, title_l):
                score += 2
            elif _kw_in(k, sum_l):
                score += 1
        if score > best_score:
            best_score = score
            best_label = label
            best_clause = clauses[_stable_idx(title, len(clauses))]
    if best_score < 2:
        return None, None
    return best_label, best_clause


def _source_prefix(sname, stype):
    """为权威/一手来源生成自然的前置表述；普通媒体省略以免模板化。"""
    if not sname:
        return ""
    notable = (stype in ("监管机构", "监管", "协会", "研究机构", "咨询")
               or any(k in sname for k in ("总局", "协会", "研究院", "再保险", "学会", "银保监")))
    return f"据{sname}披露，" if notable else ""


def auto_reason(title, summary, sname, stype, category, ai_score, topic=None):
    """为自动采集条目生成内容感知、低模板化的推荐理由。

    以文章标题/摘要中的真实主题词驱动，配合分类价值与来源可信度；
    句式按标题稳定校验和变化，保证 CI 重跑幂等、且不同条目读感不一。
    """
    cat_cn = _CATEGORY_CN.get(category, "行业动态")
    label, clause = _match_theme(title, summary)
    if not label:
        sh = _SOURCE_HINTS.get(sname)
        if sh:
            label, clause = sh
    if label:
        lead = _OPENERS_THEME[_stable_idx(title, len(_OPENERS_THEME))].format(label=label, clause=clause)
    else:
        lead = _OPENERS_CAT[_stable_idx(title, len(_OPENERS_CAT))].format(
            ccat=cat_cn, clause=_CAT_VALUE.get(category, _CAT_VALUE["industry"]))
    prefix = _source_prefix(sname, stype)
    # 关注尾句仅留给真正高分条目（>=92，约前 12%），避免逐条出现沦为模板噪声。
    if ai_score >= 92:
        tail = _ATTENTION_HIGH[_stable_idx(title, len(_ATTENTION_HIGH))]
    else:
        tail = ""
    return (prefix + lead + tail).strip()


def _ingest(title, summary, url, sname, stype, authority, published, existing_titles, collected, reason=None, require_topic=False, stats=None):
    def _bump(k):
        if stats is not None:
            d = stats.setdefault(sname, {})
            d[k] = d.get(k, 0) + 1
    if not title or is_dup(title, existing_titles + [c["title"] for c in collected]):
        _bump("dup")
        return
    # 股市行情噪声过滤：剔除板块行情/涨跌停/资金流向/收评等非业务资讯
    if is_stock_noise(title, summary):
        _bump("noise")
        return
    topic = infer_topic(title, summary)
    if require_topic and not is_insurance_relevant(title, summary):
        _bump("non_relevant")
        return  # RSS 噪声过滤：不含强保险领域信号则不收录（剔除非保险新闻）
    cat = _category(title, summary)
    sc = score_item(title, summary, authority)
    collected.append({
        "id": 0,
        "title": title,
        "summary": summary or title,
        "source_name": sname,
        "source_type": stype,
        "source_url": url,
        "importance": 4,
        "ai_score": sc,
        "tags": "",
        "category": cat,
        "published_at": published,
        "reason": reason or auto_reason(title, summary, sname, stype, cat, sc, topic),
        "date_verified": False,
        "research_topic": topic,  # 可为 None，不再默认 product_innovation
        "is_research_report": stype in ("研究机构", "咨询"),
    })
    _bump("ingested")
    existing_titles.append(title)


def _host(url):
    m = re.search(r"https?://([^/]+)/?", url)
    return m.group(1) if m else url


def _sync_sources(data, merged):
    """确保 news 中出现的所有 source_name 都在 sources 列表中"""
    sources = data.get("sources", [])
    known = {s.get("name") for s in sources}
    for n in merged:
        name = n.get("source_name")
        if name and name not in known:
            sources.append({
                "name": name,
                "type": n.get("source_type", "媒体"),
                "score": 80,
                "update_freq": "不定期",
                "last_update": datetime.now().strftime("%Y-%m-%d"),
                "status": "active",
            })
            known.add(name)
    data["sources"] = sources


def _rebuild_days(news):
    days = {}
    for n in news:
        d = n.get("published_at", "")[:10]
        if not d:
            continue
        rec = days.setdefault(d, {"total": 0, "curated": 0, "highlights": 0,
                                  "avg_score": 0.0, "categories": {}, "sources": set()})
        rec["total"] += 1
        if n.get("source_url"):
            rec["curated"] += 1
        if n.get("ai_score", 0) >= 80:
            rec["highlights"] += 1
        cat = n.get("category", "industry")
        rec["categories"][cat] = rec["categories"].get(cat, 0) + 1
        if n.get("source_name"):
            rec["sources"].add(n["source_name"])
    for d, rec in days.items():
        same = [x for x in news if x.get("published_at", "")[:10] == d]
        rec["avg_score"] = round(sum(x.get("ai_score", 0) for x in same) / len(same), 1)
        rec["sources"] = sorted([s for s in rec["sources"] if s])
    return days


# ── P1-2 freshness 衰减窗口分档 ──────────────────────────────────────────
# 背景：统一 30 天线性衰减会把低频权威源（监管局、行业协会、季度研究报告）
# 按「日更源」的标准衡量，从而误判为「陈旧」。故按信源声明的 update_freq 分档。
#
# 设计原则：**只放宽、不收紧**。最终窗口恒 >= DEFAULT_FRESHNESS_WINDOW_DAYS，
# 因此任何信源的 freshness 都不会因本机制而下降（零回归风险）。
# 收紧高频源（如把「每日」压到 7 天）会误伤最活跃的源，属独立决策，此处不做。
FRESHNESS_WINDOW_BY_FREQ = {
    "每日": 30, "每天": 30, "日更": 30,
    "每周": 30, "周更": 30,
    "每月": 60, "月更": 60,
    "每季": 120, "季度": 120, "季更": 120,
}
DEFAULT_FRESHNESS_WINDOW_DAYS = 30
# 观测层（用于 update_freq 缺失或为「不定期」的信源）：从存量发布日估计真实节奏
OBSERVED_GAP_MIN_SAMPLES = 3        # 不同发布日少于 3 个不发观测窗口
OBSERVED_GAP_RECENT_DATES = 10      # 只用最近 10 个发布日，反映当前节奏
OBSERVED_GAP_BREAK_DAYS = 365       # 间隔超过此值视为「停更断档」：只取断点之后的日期
OBSERVED_GAP_TOLERANCE = 2.0        # 观测中位间隔 × 2 作为容忍窗口
OBSERVED_WINDOW_MIN_DAYS = 30       # 下限：不劣于默认窗口
OBSERVED_WINDOW_MAX_DAYS = 180      # 上限：超过半年未更新一律归零

_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _published_day(value):
    """从 published_at 取出 YYYY-MM-DD；非法或缺失返回 ''。"""
    raw = str(value or "")[:10]
    return raw if _ISO_DAY_RE.match(raw) else ""


def observed_publish_gap_days(published_days):
    """按该信源存量条目的发布日，估计典型更新间隔（天，取中位数）。

    入参为 YYYY-MM-DD 字符串的可迭代对象（自动去重、排序）。
    只取最近 OBSERVED_GAP_RECENT_DATES 个发布日，以反映「当前」节奏而非历史平均值；
    若其中存在超过 OBSERVED_GAP_BREAK_DAYS 的间隔，视为该信源曾长期停更后恢复，
    只保留最后一个断点之后的日期（否则会用几年前的日更节奏衡量现在这个月更源）。
    样本不足或全部同日发布时返回 None —— 调用方回退默认窗口。
    """
    days = sorted({d for d in (published_days or []) if d})
    if len(days) < OBSERVED_GAP_MIN_SAMPLES:
        return None
    days = days[-OBSERVED_GAP_RECENT_DATES:]

    def _diff(prev, cur):
        try:
            return (datetime.strptime(cur, "%Y-%m-%d") - datetime.strptime(prev, "%Y-%m-%d")).days
        except ValueError:
            return None

    # 从后往前找到最后一个停更断点，只保留其后的一段活跃期
    for i in range(len(days) - 1, 0, -1):
        delta = _diff(days[i - 1], days[i])
        if delta is not None and delta > OBSERVED_GAP_BREAK_DAYS:
            days = days[i:]
            break
    if len(days) < OBSERVED_GAP_MIN_SAMPLES:
        return None

    gaps = [d for d in (_diff(a, b) for a, b in zip(days, days[1:])) if d and d > 0]
    if not gaps:
        return None
    return float(statistics.median(gaps))


def freshness_window_days(update_freq=None, observed_gap=None):
    """返回该信源的 freshness 线性衰减窗口（天）。

    三层取最大值，保证单调放宽：
      1) 声明档位（data.json sources[].update_freq：每日/每周/每月/每季）
      2) 观测间隔自适应（存量发布日的中位间隔 × 容忍系数，clamp 到 [30, 180]）
      3) 默认 DEFAULT_FRESHNESS_WINDOW_DAYS
    """
    declared = FRESHNESS_WINDOW_BY_FREQ.get(str(update_freq or "").strip(), 0)
    observed = 0
    if observed_gap and observed_gap > 0:
        observed = int(round(observed_gap * OBSERVED_GAP_TOLERANCE))
        observed = max(OBSERVED_WINDOW_MIN_DAYS, min(OBSERVED_WINDOW_MAX_DAYS, observed))
    return max(DEFAULT_FRESHNESS_WINDOW_DAYS, declared, observed)


def _merge_source_health(data, fetched, news, source_stats=None):
    """计算每个信源的 Source Health 六项指标（P1-2）。

    输入：
      fetched       : 采集通道 fetch 结果 {name: {count, ok}}
      news          : 合并后的全量条目（merged）
      source_stats  : 本轮 _ingest 记账 {name: {ingested, dup, noise, non_relevant}}
    输出（写入 data["source_health"][name]）：
      availability       可用性    : fetch 成功为 1.0
      freshness          新鲜度    : 最新发布日距今归一化，衰减窗口按信源分档
      parse_success      解析成功率 : 本轮 ingested / 本轮 attempted
      content_quality    内容质量  : merged 平均 ai_score 归一化(/100)
      duplicate_ratio    重复率    : 本轮 dup / 本轮 attempted
      insurance_relevance保险相关度: 本轮 ingested / (ingested + non_relevant)
    末轮无新条目的信源（attempted==0）：parse_success / insurance_relevance 不做事负面判定（置 1.0），
    仅依据存量 merged 计算 freshness / content_quality。

    freshness 窗口见 freshness_window_days()：声明档位 → 观测自适应 → 默认回退，
    取最大值，只放宽不收紧。
    """
    source_stats = source_stats or {}
    sh = data.get("source_health", {})

    # 信源声明的更新频率（data.json sources[].update_freq），供 freshness 分档
    freq_by_name = {}
    for s in data.get("sources") or []:
        if isinstance(s, dict) and s.get("name"):
            freq_by_name[s["name"]] = s.get("update_freq")

    # 按信源聚合 merged：条数、最新发布日、平均 ai_score、去重后的发布日集合
    agg = {}
    for n in news:
        name = n.get("source_name", "")
        if not name:
            continue
        a = agg.setdefault(name, {"count": 0, "latest": "", "score_sum": 0.0, "days": set()})
        a["count"] += 1
        pub = n.get("published_at", "") or ""
        if pub > a["latest"]:
            a["latest"] = pub
        day = _published_day(pub)
        if day:
            a["days"].add(day)
        try:
            a["score_sum"] += float(n.get("ai_score", 0) or 0)
        except (TypeError, ValueError):
            pass

    now = datetime.now()
    for name in set(list(fetched.keys()) + list(agg.keys()) + list(source_stats.keys())):
        f = fetched.get(name)
        ok = bool(f["ok"]) if f else True  # 未出现在 fetched（如收件箱来源）视为可用
        st = source_stats.get(name, {})
        ingested = st.get("ingested", 0)
        dup = st.get("dup", 0)
        noise = st.get("noise", 0)
        non_relevant = st.get("non_relevant", 0)
        attempted = ingested + dup + noise + non_relevant

        # 1) 可用性
        availability = 1.0 if ok else 0.0

        # 2) 新鲜度：最新发布日距今天数归一化，衰减窗口按信源分档（见 freshness_window_days）
        a = agg.get(name)
        latest = (a or {}).get("latest", "")
        pub_dt = None
        if latest:
            raw = latest.replace("Z", "")
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
                try:
                    pub_dt = datetime.strptime(raw[:19] if "T" in raw else raw[:10], fmt)
                    break
                except ValueError:
                    pub_dt = None
        window = freshness_window_days(
            freq_by_name.get(name),
            observed_publish_gap_days((a or {}).get("days")) if a else None,
        )
        if pub_dt:
            days = max(0, (now - pub_dt).days)
            freshness = max(0.0, 1.0 - days / float(window))
        else:
            freshness = 0.0

        # 3) 解析成功率
        parse_success = (ingested / attempted) if attempted > 0 else 1.0

        # 4) 内容质量：merged 平均 ai_score 归一化
        a = agg.get(name)
        if a and a["count"] > 0:
            content_quality = round(a["score_sum"] / a["count"] / 100.0, 4)
        else:
            content_quality = 0.0

        # 5) 重复率
        duplicate_ratio = (dup / attempted) if attempted > 0 else 0.0

        # 6) 保险相关度
        rel_denom = ingested + non_relevant
        insurance_relevance = (ingested / rel_denom) if rel_denom > 0 else 1.0

        sh[name] = {
            "count": agg.get(name, {}).get("count", 0),
            "ok": ok,
            "availability": round(availability, 4),
            "freshness": round(freshness, 4),
            "freshness_latest": latest[:10] if latest else "",
            # 实际使用的衰减窗口（天），供排障与口径核对
            "freshness_window": window,
            "parse_success": round(parse_success, 4),
            "content_quality": round(content_quality, 4),
            "duplicate_ratio": round(duplicate_ratio, 4),
            "insurance_relevance": round(insurance_relevance, 4),
        }
    data["source_health"] = sh


def load_existing():
    try:
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"news": [], "sources": [], "days": {}, "version": "2.3.0"}


def load_inbox():
    try:
        with open(INBOX_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []


def save_inbox(items):
    with open(INBOX_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def bump_version(v):
    parts = v.split(".")
    try:
        parts[2] = str(int(parts[2]) + 1)
    except (IndexError, ValueError):
        return "2.3.0"
    return ".".join(parts[:3]) if len(parts) >= 3 else "2.3.0"


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    limit = 10
    for a in sys.argv:
        if a.startswith("--limit="):
            limit = int(a.split("=")[1])
    print(f"=== InsureAI 采集管道 (dry={dry}, limit={limit}) ===")
    t0 = time.time()
    run(dry_run=dry, per_source_limit=limit)
    print(f"耗时 {time.time() - t0:.1f}s")
