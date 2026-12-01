from __future__ import annotations

from typing import Dict, List, Optional

from .config import DEFAULT_THERMOMETER_WEIGHTS


def clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, val)), 1)


def get_zone_info(score: float) -> Dict[str, object]:
    if score <= 20:
        return {
            "zone": "極度恐慌（冰點）",
            "short_label": "冰點恐慌",
            "emoji": "🧊",
            "level": "ice",
            "max_day_trade_picks": 1,
            "chase_limit_delta": -0.01,
            "guidance": "市場極度悲觀，防範開盤恐慌殺盤。大幅縮減隔日沖部位，僅觀察超跌反彈與法人逆勢承接標的。",
        }
    if score <= 40:
        return {
            "zone": "偏冷保守",
            "short_label": "偏冷保守",
            "emoji": "🔵",
            "level": "cool",
            "max_day_trade_picks": 2,
            "chase_limit_delta": -0.005,
            "guidance": "市場人氣偏弱，隔日沖嚴控 1–2 檔並收緊停損，優先挑選法人逆勢連買的抗跌強勢股。",
        }
    if score <= 60:
        return {
            "zone": "中性均衡",
            "short_label": "中性均衡",
            "emoji": "⚪",
            "level": "neutral",
            "max_day_trade_picks": 4,
            "chase_limit_delta": 0.0,
            "guidance": "盤勢中性震盪，依標準紀律執行隔日沖與波段選股，重視個股籌碼與族群輪動。",
        }
    if score <= 80:
        return {
            "zone": "偏熱多頭（黃金操作區）",
            "short_label": "黃金多頭",
            "emoji": "🟠",
            "level": "warm",
            "max_day_trade_picks": 5,
            "chase_limit_delta": 0.005,
            "guidance": "市場動能充沛且尚未失控，為隔日沖與波段突破黃金操作區，按計畫執行並嚴守追高上限。",
        }
    return {
        "zone": "極度過熱（警戒）",
        "short_label": "過熱警戒",
        "emoji": "🔴",
        "level": "hot",
        "max_day_trade_picks": 3,
        "chase_limit_delta": -0.008,
        "guidance": "人氣極度亢奮，隔日開高走低與大戶倒貨機率大增！系統已自動下修追高上限，建議以 T1 獲利了結為主。",
    }


def compute_market_thermometer(
    turnover_billion: float,
    turnover_ma20_billion: float,
    taiex_change_pct: float,
    inst_5d_net_billion: float,
    inst_streak_days: int,
    margin_5d_change_billion: float,
    taiex_5d_change_pct: float,
    news_sentiment: float,
    rsi14: float,
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, object]:
    """Compute 0-100 Market Sentiment Thermometer from 5 factors."""
    w = weights or DEFAULT_THERMOMETER_WEIGHTS

    # 1. Volume factor (0-100): volume ratio vs 20-day avg adjusted by price direction
    vol_ratio = turnover_billion / max(turnover_ma20_billion, 1.0)
    if taiex_change_pct >= 0:
        vol_score = clamp(50.0 + (vol_ratio - 1.0) * 45.0 + min(taiex_change_pct * 6.0, 15.0))
    else:
        # High volume on down day cools confidence (distribution)
        vol_score = clamp(50.0 - (vol_ratio - 0.85) * 35.0 + max(taiex_change_pct * 8.0, -25.0))

    # 2. Institutional consecutive buy/sell (0-100)
    inst_score = clamp(50.0 + inst_5d_net_billion * 0.55 + inst_streak_days * 5.5)

    # 3. Margin financing change (0-100)
    # Moderate margin expansion in an uptrend is bullish; margin surge during sharp drop hurts confidence
    if taiex_5d_change_pct >= 0:
        if margin_5d_change_billion <= 12.0:
            margin_score = clamp(50.0 + margin_5d_change_billion * 2.8)
        else:
            # Overheated retail leverage
            margin_score = clamp(83.6 + (margin_5d_change_billion - 12.0) * 1.1)
    else:
        # Falling index + rising margin = retail catching falling knives (negative quality)
        if margin_5d_change_billion > 0:
            margin_score = clamp(45.0 - margin_5d_change_billion * 2.2)
        else:
            # Healthy deleveraging / washout
            margin_score = clamp(42.0 + abs(margin_5d_change_billion) * 1.2)

    # 4. News sentiment (0-100)
    news_score = clamp(news_sentiment)

    # 5. RSI14 (0-100)
    rsi_score = clamp(rsi14)

    total = clamp(
        w.get("volume", 0.20) * vol_score
        + w.get("institutional", 0.25) * inst_score
        + w.get("margin", 0.15) * margin_score
        + w.get("news", 0.20) * news_score
        + w.get("rsi", 0.20) * rsi_score
    )
    zone_info = get_zone_info(total)

    return {
        "score": total,
        "evening_score": total,
        "morning_delta": 0.0,
        "zone": zone_info["zone"],
        "short_label": zone_info["short_label"],
        "emoji": zone_info["emoji"],
        "level": zone_info["level"],
        "max_day_trade_picks": zone_info["max_day_trade_picks"],
        "chase_limit_delta": zone_info["chase_limit_delta"],
        "guidance": zone_info["guidance"],
        "factors": [
            {
                "key": "volume",
                "name": "成交量動能",
                "weight": round(w.get("volume", 0.20) * 100),
                "score": vol_score,
                "detail": f"成交值 {turnover_billion:.0f} 億（20日均量 {vol_ratio:.2f}x）",
            },
            {
                "key": "institutional",
                "name": "法人連買賣",
                "weight": round(w.get("institutional", 0.25) * 100),
                "score": inst_score,
                "detail": f"近5日淨額 {inst_5d_net_billion:+.1f} 億（連續 {inst_streak_days:+d} 日）",
            },
            {
                "key": "margin",
                "name": "融資變化",
                "weight": round(w.get("margin", 0.15) * 100),
                "score": margin_score,
                "detail": f"近5日融資 {margin_5d_change_billion:+.1f} 億",
            },
            {
                "key": "news",
                "name": "新聞風向",
                "weight": round(w.get("news", 0.20) * 100),
                "score": news_score,
                "detail": f"輿情情緒指數 {news_score:.0f}/100",
            },
            {
                "key": "rsi",
                "name": "RSI 動能",
                "weight": round(w.get("rsi", 0.20) * 100),
                "score": rsi_score,
                "detail": f"大盤 RSI(14) = {rsi14:.1f}",
            },
        ],
    }


def calibrate_morning_thermometer(
    evening_thermo: Dict[str, object],
    global_ctx: Dict[str, object],
) -> Dict[str, object]:
    """Adjust evening thermometer for 06:00 morning report using US markets & TX night session."""
    sox_pct = float(global_ctx.get("sox_pct", 0.0))
    tsm_adr_pct = float(global_ctx.get("tsm_adr_pct", 0.0))
    tx_night_pct = float(global_ctx.get("tx_night_pct", 0.0))
    overnight_news = float(global_ctx.get("overnight_news_sentiment", 50.0))

    delta = round(
        tx_night_pct * 3.8
        + tsm_adr_pct * 1.4
        + sox_pct * 1.1
        + (overnight_news - 50.0) * 0.12,
        1,
    )
    delta = max(-18.0, min(18.0, delta))

    base_score = float(evening_thermo["score"])
    new_score = clamp(base_score + delta)
    zone_info = get_zone_info(new_score)

    updated = dict(evening_thermo)
    updated["score"] = new_score
    updated["evening_score"] = base_score
    updated["morning_delta"] = round(new_score - base_score, 1)
    updated["zone"] = zone_info["zone"]
    updated["short_label"] = zone_info["short_label"]
    updated["emoji"] = zone_info["emoji"]
    updated["level"] = zone_info["level"]
    updated["max_day_trade_picks"] = zone_info["max_day_trade_picks"]
    updated["chase_limit_delta"] = zone_info["chase_limit_delta"]
    updated["guidance"] = zone_info["guidance"]
    return updated


def compute_stock_thermometer(
    vol_ratio: float,
    change_pct: float,
    inst_streak: int,
    margin_change_lots: float,
    news_sentiment: float,
    rsi14: float,
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, object]:
    """Stock-level 0-100 popularity thermometer using the same 5-factor framework."""
    w = weights or DEFAULT_THERMOMETER_WEIGHTS

    vol_score = clamp(50.0 + (vol_ratio - 1.0) * 35.0 + (change_pct * 2.5 if change_pct >= 0 else change_pct * 4.0))
    inst_score = clamp(50.0 + inst_streak * 11.0)
    margin_score = clamp(50.0 + (margin_change_lots / 250.0) * 15.0)
    news_score = clamp(news_sentiment)
    rsi_score = clamp(rsi14)

    total = clamp(
        w.get("volume", 0.20) * vol_score
        + w.get("institutional", 0.25) * inst_score
        + w.get("margin", 0.15) * margin_score
        + w.get("news", 0.20) * news_score
        + w.get("rsi", 0.20) * rsi_score
    )
    zone_info = get_zone_info(total)
    return {
        "score": total,
        "short_label": zone_info["short_label"],
        "emoji": zone_info["emoji"],
        "level": zone_info["level"],
        "factors": {
            "volume": vol_score,
            "institutional": inst_score,
            "margin": margin_score,
            "news": news_score,
            "rsi": rsi_score,
        },
    }
