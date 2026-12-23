from __future__ import annotations

import datetime as dt
import os
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Tuple

POSITIVE_KW = [
    "利多", "新高", "創高", "上調", "調升", "強勁", "成長", "擴張", "加碼",
    "大漲", "突破", "受惠", "超預期", "買超", "亮眼", "走揚", "飆漲", "紅盤",
    "看旺", "漲停", "爆單", "急單", "回溫", "漲價", "缺貨", "調漲", "熱絡",
    "樂觀", "躍升", "反彈", "創佳績", "法說報喜",
]
NEGATIVE_KW = [
    "利空", "下滑", "下調", "降評", "賣壓", "調節", "重挫", "轉弱", "虧損",
    "警戒", "處置", "賣超", "下跌", "拉回", "收黑", "走低", "衰退", "承壓",
    "跌停", "砍單", "雜音", "跌價", "關稅", "制裁", "匯損", "利空衝擊", "暴跌",
    "疲軟", "觀望", "保守", "下修", "出貨遞延", "套牢",
]

THEME_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "id": "ai_server",
        "name": "AI 伺服器與輝達供應鏈",
        "keywords": ["AI", "輝達", "NVIDIA", "GB200", "GB300", "伺服器", "CoWoS", "算力", "資料中心", "雲端"],
        "codes": ["2330", "2317", "2382", "3231", "6669", "2376", "2356"],
    },
    {
        "id": "cooling_cpo",
        "name": "散熱、電源與 CPO 網通",
        "keywords": ["散熱", "液冷", "水冷", "CPO", "矽光子", "800G", "交換器", "電源", "BBU", "網通"],
        "codes": ["3017", "3324", "2308", "2301", "2345"],
    },
    {
        "id": "semi_asic",
        "name": "半導體、IC 設計與 ASIC",
        "keywords": ["半導體", "台積電", "先進製程", "2奈米", "ASIC", "晶圓", "費半", "晶片", "IC設計", "聯發科"],
        "codes": ["2330", "2454", "3661", "3443", "3034", "2303"],
    },
    {
        "id": "memory",
        "name": "記憶體報價與 HBM 循環",
        "keywords": ["記憶體", "DRAM", "NAND", "HBM", "美光", "報價", "南亞科", "華邦電"],
        "codes": ["2408", "2344"],
    },
    {
        "id": "power_green",
        "name": "重電、電網與綠能風電",
        "keywords": ["重電", "台電", "電網", "變壓器", "風電", "綠能", "上緯", "華城", "中興電", "儲能", "電力"],
        "codes": ["1519", "1513", "3708"],
    },
    {
        "id": "shipping_air",
        "name": "航運運價與航空旅運",
        "keywords": ["航運", "貨櫃", "運價", "SCFI", "紅海", "海運", "航空", "機票", "旅運", "油價", "長榮", "陽明"],
        "codes": ["2603", "2609", "2615", "2618", "2610"],
    },
    {
        "id": "finance",
        "name": "金融金控與利率殖利率",
        "keywords": ["金控", "金融", "降息", "升息", "聯準會", "Fed", "美債", "殖利率", "壽險", "配息", "高股息"],
        "codes": ["2881", "2882", "2891"],
    },
    {
        "id": "aipc_ems",
        "name": "AI PC 與消費電子代工",
        "keywords": ["AI PC", "筆電", "PC", "蘋果", "iPhone", "消費電子", "換機潮", "宏碁", "仁寶", "和碩"],
        "codes": ["2324", "2353", "4938"],
    },
]

RSS_SOURCES: List[Tuple[str, str]] = [
    ("Yahoo台股", "https://tw.stock.yahoo.com/rss?category=tw-market"),
    ("Yahoo國際", "https://tw.stock.yahoo.com/rss?category=intl-markets"),
    ("中央社財經", "https://feeds.feedburner.com/rsscna/finance"),
    (
        "Google臺股題材",
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote("台股 OR AI伺服器 OR 半導體 OR 記憶體 OR 航運 OR 重電")
        + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
    ),
]


def _ssl_ctx() -> ssl.SSLContext:
    ca = "/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
    return ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()


def _score_title(title: str) -> Tuple[float, str]:
    pos = sum(1 for kw in POSITIVE_KW if kw in title)
    neg = sum(1 for kw in NEGATIVE_KW if kw in title)
    score = 50.0 + pos * 14.0 - neg * 15.0
    score = round(max(10.0, min(95.0, score)), 1)
    if score >= 60.0:
        direction = "bullish"
    elif score <= 42.0:
        direction = "bearish"
    else:
        direction = "neutral"
    return score, direction


def fetch_proactive_news(limit_per_feed: int = 15) -> List[Dict[str, Any]]:
    """Actively collect latest Taiwan stock & catalyst news from multiple RSS feeds."""
    articles: List[Dict[str, Any]] = []
    seen_titles = set()
    ctx = _ssl_ctx()

    for source_name, url in RSS_SOURCES:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) TWStockNewsBot/1.0"},
            )
            with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            for item in root.findall(".//item")[:limit_per_feed]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                if not title or title in seen_titles:
                    continue
                seen_titles.add(title)
                score, direction = _score_title(title)
                articles.append(
                    {
                        "source": source_name,
                        "title": title,
                        "link": link,
                        "pub_date": pub,
                        "sentiment_score": score,
                        "direction": direction,
                    }
                )
        except Exception:
            continue

    return articles


def build_news_intelligence(
    evaluations: List[Dict[str, Any]],
    price_plans_by_code: Dict[str, Dict[str, Any]],
    live_fetch: bool = True,
) -> Dict[str, Any]:
    """Synthesize active news themes, bullish catalyst recommendations, and bearish risk alerts."""
    articles = fetch_proactive_news() if live_fetch else []

    eval_by_code = {str(e["code"]): e for e in evaluations}
    # If offline/no RSS returned, synthesize from individual stock latest bar headlines
    if not articles:
        for e in evaluations:
            news_a = e.get("analysts", {}).get("news", {})
            hl = str(news_a.get("headline", "")).strip()
            if hl:
                sc, direc = _score_title(hl)
                articles.append(
                    {
                        "source": "盤後個股訊號",
                        "title": hl,
                        "link": "",
                        "pub_date": "",
                        "sentiment_score": sc,
                        "direction": direc,
                    }
                )

    # Match articles to themes and direct stock mentions
    theme_hits: Dict[str, List[Dict[str, Any]]] = {t["id"]: [] for t in THEME_DEFINITIONS}
    stock_news_hits: Dict[str, List[Dict[str, Any]]] = {c: [] for c in eval_by_code}

    for art in articles:
        t_upper = art["title"].upper()
        matched_codes: List[str] = []
        matched_themes: List[str] = []

        # Direct stock name or code match
        for code, ev in eval_by_code.items():
            name = str(ev["name"])
            if name in art["title"] or code in art["title"]:
                stock_news_hits[code].append(art)
                matched_codes.append(f"{code} {name}")

        # Theme keyword match
        for th in THEME_DEFINITIONS:
            if any(kw.upper() in t_upper for kw in th["keywords"]):
                theme_hits[th["id"]].append(art)
                matched_themes.append(th["name"])
                for c in th["codes"]:
                    if c in stock_news_hits and art not in stock_news_hits[c]:
                        stock_news_hits[c].append(art)

        art["matched_themes"] = matched_themes[:2]
        art["matched_stocks"] = matched_codes[:4]

    # Build Theme Radar cards
    themes_out: List[Dict[str, Any]] = []
    for th in THEME_DEFINITIONS:
        hits = theme_hits[th["id"]]
        valid_codes = [c for c in th["codes"] if c in eval_by_code]
        if not valid_codes:
            continue

        if hits:
            avg_sent = round(sum(a["sentiment_score"] for a in hits) / len(hits), 1)
            top_headlines = [a["title"] for a in hits[:3]]
        else:
            # Fallback to sector average stock momentum if no headline hit
            avg_chg = sum(float(eval_by_code[c]["change_pct"]) for c in valid_codes) / len(valid_codes)
            avg_sent = round(max(20.0, min(85.0, 50.0 + avg_chg * 6.5)), 1)
            top_headlines = [f"族群平均漲跌幅 {avg_chg:+.2f}%（持續監控盤後題材消息）"]

        if avg_sent >= 56.0:
            outlook = "bullish"
            outlook_label = "📈 題材偏多看漲"
        elif avg_sent <= 45.0:
            outlook = "bearish"
            outlook_label = "📉 題材偏空警戒"
        else:
            outlook = "neutral"
            outlook_label = "⚖️ 題材中性輪動"

        themes_out.append(
            {
                "id": th["id"],
                "name": th["name"],
                "news_count": len(hits),
                "sentiment_score": avg_sent,
                "outlook": outlook,
                "outlook_label": outlook_label,
                "top_headlines": top_headlines,
                "stocks": [
                    {
                        "code": c,
                        "name": eval_by_code[c]["name"],
                        "close": eval_by_code[c]["close"],
                        "change_pct": eval_by_code[c]["change_pct"],
                    }
                    for c in valid_codes[:6]
                ],
            }
        )

    themes_out.sort(key=lambda x: (x["news_count"], abs(x["sentiment_score"] - 50.0)), reverse=True)

    # Score every stock for News Catalyst Bullish vs Bearish recommendation
    scored_stocks: List[Dict[str, Any]] = []
    for code, ev in eval_by_code.items():
        hits = stock_news_hits.get(code, [])
        if hits:
            news_sent = round(sum(a["sentiment_score"] for a in hits) / len(hits), 1)
            catalysts = [a["title"] for a in hits[:2]]
        else:
            news_sent = float(ev["analysts"]["news"]["score"])
            catalysts = [str(ev["analysts"]["news"]["headline"])]

        chg = float(ev["change_pct"])
        total_sc = float(ev["total_score"])
        # Blend news catalyst score + price/chip alignment
        bull_rank = round(news_sent * 0.50 + total_sc * 0.35 + max(-15.0, min(15.0, chg * 2.5)), 1)
        bear_rank = round((100.0 - news_sent) * 0.50 + (100.0 - total_sc) * 0.35 + max(-15.0, min(15.0, -chg * 2.5)), 1)

        plan = price_plans_by_code.get(code, {})
        scored_stocks.append(
            {
                "code": code,
                "name": ev["name"],
                "sector": ev["sector"],
                "close": ev["close"],
                "change_pct": chg,
                "total_score": total_sc,
                "news_score": news_sent,
                "news_count": len(hits),
                "bull_rank": bull_rank,
                "bear_rank": bear_rank,
                "catalysts": catalysts,
                "entry_low": plan.get("entry_low", ev["close"]),
                "entry_high": plan.get("entry_high", ev["close"]),
                "target_1": plan.get("target_1", ev["close"]),
                "stop_loss": plan.get("stop_loss", ev["close"]),
                "chip_trend_tags": ev["analysts"]["chip"].get("chip_trend_tags", []),
            }
        )

    bullish_picks = sorted(scored_stocks, key=lambda x: x["bull_rank"], reverse=True)[:5]
    for p in bullish_picks:
        p["verdict"] = "📈 看漲題材推薦"
        p["action"] = f"題材與技術面偏多（消息 {p['news_score']} 分／綜合 {p['total_score']} 分），留意 {p['entry_low']}～{p['entry_high']} 承接、目標 {p['target_1']}、停損 {p['stop_loss']}。"

    bull_codes = {p["code"] for p in bullish_picks}
    bear_candidates = [s for s in scored_stocks if s["code"] not in bull_codes]
    bearish_alerts = sorted(bear_candidates, key=lambda x: x["bear_rank"], reverse=True)[:5]
    for p in bearish_alerts:
        p["verdict"] = "📉 看跌／避險警戒"
        p["action"] = f"消息面偏弱或動能轉冷（消息 {p['news_score']} 分／漲跌 {p['change_pct']:+.2f}%），短線避開追高，若跌破防守位 {p['stop_loss']} 嚴格控管風險。"

    avg_market_news = round(sum(a["sentiment_score"] for a in articles) / len(articles), 1) if articles else 50.0
    bull_news_cnt = sum(1 for a in articles if a["direction"] == "bullish")
    bear_news_cnt = sum(1 for a in articles if a["direction"] == "bearish")

    return {
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_articles": len(articles),
        "bullish_news_count": bull_news_cnt,
        "bearish_news_count": bear_news_cnt,
        "market_news_sentiment": avg_market_news,
        "themes": themes_out,
        "bullish_picks": bullish_picks,
        "bearish_alerts": bearish_alerts,
        "headlines": articles[:18],
    }
