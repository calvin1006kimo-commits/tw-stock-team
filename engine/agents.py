from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .config import DEFAULT_ANALYST_WEIGHTS, DEFAULT_STRATEGY_PARAMS
from .indicators import compute_bar_indicators, round_tw_tick
from .thermometer import clamp, compute_stock_thermometer


def _inst_streak(bars: List[Dict[str, Any]]) -> int:
    if not bars:
        return 0
    last_net = bars[-1]["foreign_net_lots"] + bars[-1]["trust_net_lots"] + bars[-1]["dealer_net_lots"]
    streak = 0
    if last_net >= 0:
        for b in reversed(bars):
            if (b["foreign_net_lots"] + b["trust_net_lots"] + b["dealer_net_lots"]) >= 0:
                streak += 1
            else:
                break
    else:
        for b in reversed(bars):
            if (b["foreign_net_lots"] + b["trust_net_lots"] + b["dealer_net_lots"]) < 0:
                streak -= 1
            else:
                break
    return streak


def analyze_chips(bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """1. 籌碼分析師 (Chip Analyst): 0-100 sub-score + multi-day inflow/outflow trend analysis."""
    last = bars[-1]
    chip_pending = str(last.get("broker_top_buyer", "")) == "今日籌碼待15:30公布"
    eff_bars = bars[:-1] if (chip_pending and len(bars) > 5) else bars
    eff_last = eff_bars[-1]

    recent3 = eff_bars[-3:]
    recent5 = eff_bars[-5:]
    prior5 = eff_bars[-10:-5] if len(eff_bars) >= 10 else eff_bars[:-5]

    f5 = sum(b["foreign_net_lots"] for b in recent5)
    t5 = sum(b["trust_net_lots"] for b in recent5)
    d5 = sum(b["dealer_net_lots"] for b in recent5)
    net5 = f5 + t5 + d5
    net3 = sum(b["foreign_net_lots"] + b["trust_net_lots"] + b["dealer_net_lots"] for b in recent3)
    prior_net5 = sum(b["foreign_net_lots"] + b["trust_net_lots"] + b["dealer_net_lots"] for b in prior5) if prior5 else 0.0
    margin5 = sum(float(b.get("margin_change_lots", 0.0)) for b in recent5)

    avg_vol = max(sum(b["volume_lots"] for b in recent5) / len(recent5), 1.0)
    inst_ratio = net5 / (avg_vol * 5.0)
    streak = _inst_streak(eff_bars)
    dt_ratio = float(eff_last.get("broker_daytrade_ratio", 0.15))

    score = 50.0
    score += max(-22.0, min(26.0, inst_ratio * 220.0))
    score += max(-12.0, min(15.0, streak * 3.5))
    if t5 > 0:
        score += 5.0  # 投信站買方加分

    trend_tags: List[str] = []
    # Multi-day chip inflection & concentration detection
    if prior_net5 < 0 and net3 > 0:
        score += 10.0
        trend_tags.append("🔥 法人由賣轉買")
    elif net3 > 0 and (prior_net5 <= 0 or (net3 / 3.0) > (prior_net5 / 5.0) * 1.25):
        score += 7.0
        trend_tags.append("🚀 法人買盤加速")
    elif streak <= -2:
        score -= 7.0
        trend_tags.append("🔴 法人連續調節")

    if net5 > 0 and margin5 < 0:
        score += 8.0
        trend_tags.append("🧲 籌碼集中(法人買+融資減)")
    elif net5 < 0 and margin5 > avg_vol * 0.04:
        score -= 9.0
        trend_tags.append("⚠️ 籌碼發散(法人賣+融資增)")
    elif margin5 > avg_vol * 0.10:
        score -= 4.0
        trend_tags.append("融資短線急增")

    if dt_ratio > 0.45:
        score -= 8.0
        trend_tags.append(f"⚠️ 當沖過熱({dt_ratio*100:.0f}%)")
    elif dt_ratio < 0.25 and net5 > 0:
        score += 3.0

    if not trend_tags:
        trend_tags.append("籌碼中性整理")

    score = clamp(score)
    reasons: List[str] = []
    if streak >= 2:
        reasons.append(f"三大法人連 {streak} 日買超（近5日淨買 {net5:+,.0f} 張，外資 {f5:+,.0f} / 投信 {t5:+,.0f}）")
    elif streak <= -2:
        reasons.append(f"三大法人連 {abs(streak)} 日賣超（近5日淨賣 {net5:+,.0f} 張，外資 {f5:+,.0f} / 投信 {t5:+,.0f}）")
    else:
        reasons.append(f"近3日法人 {net3:+,.0f} 張、近5日 {net5:+,.0f} 張（外資 {f5:+,.0f} / 投信 {t5:+,.0f}）")

    reasons.append(f"近5日融資變化 {margin5:+,.0f} 張，趨勢判定：{'、'.join(trend_tags)}")
    if chip_pending:
        reasons.insert(0, "⏳ 今日三大法人尚未公布（15:30後更新），以下沿用截至前一交易日之實盤籌碼")
    reasons.append(f"當沖佔比 {dt_ratio*100:.1f}%（資料：{eff_last.get('broker_top_buyer', '三大法人')}）")

    return {
        "agent": "籌碼分析師",
        "score": score,
        "inst_streak": streak,
        "inst_3d_lots": round(net3, 0),
        "inst_5d_lots": round(net5, 0),
        "foreign_5d_lots": round(f5, 0),
        "trust_5d_lots": round(t5, 0),
        "margin_5d_lots": round(margin5, 0),
        "chip_trend_tags": trend_tags,
        "daytrade_ratio": dt_ratio,
        "top_broker": last.get("broker_top_buyer", ""),
        "summary": "；".join(reasons),
    }


def analyze_chart(bars: List[Dict[str, Any]], ind: Dict[str, Any]) -> Dict[str, Any]:
    """2. 線圖技術分析師 (Chart & Technical Analyst): 0-100 sub-score."""
    i = len(bars) - 1
    last = bars[i]
    prev = bars[i - 1] if i > 0 else last
    close = last["close"]
    ma5 = ind["ma5"][i] or close
    ma10 = ind["ma10"][i] or close
    ma20 = ind["ma20"][i] or close
    ma60 = ind["ma60"][i] or close
    rsi14 = ind["rsi14"][i]
    k9 = ind["k9"][i]
    d9 = ind["d9"][i]
    hist = ind["macd_hist"][i]
    prev_hist = ind["macd_hist"][i - 1] if i > 0 else hist

    score = 48.0
    tags: List[str] = []

    if close > ma5 > ma10 > ma20:
        score += 20.0
        tags.append("短中期均線多頭排列")
    elif close > ma5 and close > ma20:
        score += 11.0
        tags.append("站上 5MA 與月線支撐")
    elif close < ma20:
        score -= 12.0
        tags.append("位於月線下方整理")

    # Candlestick body & breakout check
    high20 = max(b["high"] for b in bars[max(0, i - 19) : i]) if i > 0 else last["high"]
    if close >= high20 * 0.995:
        score += 12.0
        tags.append("創近20日波段新高")
    if last["close"] > last["open"] and (last["close"] - last["open"]) / max(last["open"], 1.0) > 0.018:
        score += 8.0
        tags.append("實體紅K表態")
    elif last["close"] < last["open"] and (last["open"] - last["close"]) / max(last["open"], 1.0) > 0.02:
        score -= 10.0
        tags.append("長黑K吞噬轉弱")

    if k9 > d9 and k9 < 82:
        score += 6.0
        tags.append(f"KD 黃金交叉向上（K={k9:.0f}）")
    if hist > 0 and hist >= prev_hist:
        score += 6.0
        tags.append("MACD 紅柱擴大")
    if rsi14 > 80:
        score -= 6.0
        tags.append(f"RSI={rsi14:.0f} 短線乖離偏大")
    elif 55 <= rsi14 <= 75:
        score += 5.0

    # Key support & resistance
    support = round_tw_tick(max(min(ma5, ma10), last["low"] * 0.985))
    resistance = round_tw_tick(max(high20, last["high"] * 1.03))
    score = clamp(score)

    return {
        "agent": "線圖技術分析師",
        "score": score,
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "rsi14": rsi14,
        "k9": k9,
        "d9": d9,
        "macd_hist": hist,
        "support": support,
        "resistance": resistance,
        "summary": "、".join(tags) if tags else f"均線糾結整理（RSI {rsi14:.1f}），觀察關鍵支撐 {support}",
    }


def analyze_price_volume(bars: List[Dict[str, Any]], ind: Dict[str, Any]) -> Dict[str, Any]:
    """3. 價量分析師 (Price-Volume Analyst): 0-100 sub-score."""
    i = len(bars) - 1
    last = bars[i]
    prev = bars[i - 1] if i > 0 else last
    chg_pct = ((last["close"] - prev["close"]) / max(prev["close"], 0.01)) * 100.0
    vol_ma5 = ind["vol_ma5"][i] or last["volume_lots"]
    vol_ma20 = ind["vol_ma20"][i] or last["volume_lots"]
    vol_ratio_5 = last["volume_lots"] / max(vol_ma5, 1.0)
    vol_ratio_20 = last["volume_lots"] / max(vol_ma20, 1.0)
    close_pos = (last["close"] - last["low"]) / max(last["high"] - last["low"], 0.01)

    score = 50.0
    notes: List[str] = []

    if chg_pct > 1.2 and vol_ratio_5 >= 1.25:
        score += min(24.0, 12.0 + (vol_ratio_5 - 1.0) * 10.0)
        notes.append(f"價漲量增（漲 {chg_pct:+.2f}%、量能為 5 日均量 {vol_ratio_5:.2f}x）")
    elif chg_pct > 0 and vol_ratio_5 >= 0.9:
        score += 10.0
        notes.append(f"溫和放量收紅（{chg_pct:+.2f}%、量比 {vol_ratio_5:.2f}x）")
    elif chg_pct < -1.5 and vol_ratio_5 >= 1.3:
        score -= 18.0
        notes.append(f"爆量下殺警訊（{chg_pct:+.2f}%、量比 {vol_ratio_5:.2f}x）")
    else:
        notes.append(f"量能平穩（漲跌 {chg_pct:+.2f}%、量比 {vol_ratio_5:.2f}x）")

    if close_pos >= 0.78:
        score += 12.0
        notes.append("收盤逼近當日最高點，尾盤買盤積極")
    elif close_pos <= 0.25:
        score -= 10.0
        notes.append("收在日內相對低點，上影線賣壓較重")

    if chg_pct >= 5.5 and close_pos >= 0.85:
        score += 8.0
        notes.append("強勢攻擊格局，具備隔日動能延續條件")

    score = clamp(score)
    return {
        "agent": "價量分析師",
        "score": score,
        "change_pct": round(chg_pct, 2),
        "vol_ratio_5": round(vol_ratio_5, 2),
        "vol_ratio_20": round(vol_ratio_20, 2),
        "close_position": round(close_pos, 2),
        "summary": "；".join(notes),
    }


def analyze_news(stock_meta: Dict[str, Any], bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """4. 消息題材分析師 (News & Catalyst Analyst): 0-100 sub-score."""
    last = bars[-1]
    sent = float(last.get("news_sentiment", 50.0))
    headline = str(last.get("news_headline", "") or f"{stock_meta['name']} 盤後無重大異常公告")
    is_attn = bool(stock_meta.get("is_attention", 0))
    score = sent - (6.0 if is_attn else 0.0)
    score = clamp(score)

    notes = [f"題材族群：{stock_meta['sector']}", headline]
    if is_attn:
        notes.append("⚠️ 列為注意股，需留意波動與處置風險")

    return {
        "agent": "消息題材分析師",
        "score": score,
        "headline": headline,
        "is_attention": is_attn,
        "summary": "｜".join(notes),
    }


def analyze_global_night(global_ctx: Dict[str, Any]) -> Dict[str, Any]:
    """5. 國際與夜盤分析師 (Global & Night-Session Analyst)."""
    tx_night = float(global_ctx.get("tx_night_pct", 0.0))
    sox = float(global_ctx.get("sox_pct", 0.0))
    tsm = float(global_ctx.get("tsm_adr_pct", 0.0))

    if tx_night >= 0.5 and sox >= 0.5:
        bias = "bullish"
        label = "盤前偏多（慎防開高不追）"
    elif tx_night <= -0.5 or sox <= -1.2:
        bias = "bearish"
        label = "盤前偏空（防守降檔）"
    else:
        bias = "neutral"
        label = "盤前中性（個股表現）"

    return {
        "agent": "國際與夜盤分析師",
        "bias": bias,
        "label": label,
        "summary": global_ctx.get("summary", ""),
        "sp500_pct": global_ctx.get("sp500_pct", 0.0),
        "nasdaq_pct": global_ctx.get("nasdaq_pct", 0.0),
        "sox_pct": sox,
        "tsm_adr_pct": tsm,
        "tx_night_pct": tx_night,
        "usdtwd": global_ctx.get("usdtwd", 32.15),
        "headlines": global_ctx.get("headlines", []),
    }


def evaluate_stock_full(
    stock_meta: Dict[str, Any],
    bars: List[Dict[str, Any]],
    analyst_weights: Optional[Dict[str, float]] = None,
    thermo_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Run all 4 core analysts on one stock and return unified evaluation."""
    w = analyst_weights or DEFAULT_ANALYST_WEIGHTS
    ind = compute_bar_indicators(bars)
    i = len(bars) - 1
    last = bars[i]

    chip = analyze_chips(bars)
    chart = analyze_chart(bars, ind)
    pv = analyze_price_volume(bars, ind)
    news = analyze_news(stock_meta, bars)

    total_score = round(
        w.get("chip", 0.30) * chip["score"]
        + w.get("chart", 0.25) * chart["score"]
        + w.get("price_volume", 0.25) * pv["score"]
        + w.get("news", 0.20) * news["score"],
        1,
    )

    stock_thermo = compute_stock_thermometer(
        vol_ratio=pv["vol_ratio_20"],
        change_pct=pv["change_pct"],
        inst_streak=chip["inst_streak"],
        margin_change_lots=float(last.get("margin_change_lots", 0.0)),
        news_sentiment=news["score"],
        rsi14=chart["rsi14"],
        weights=thermo_weights,
    )

    return {
        "code": stock_meta["code"],
        "name": stock_meta["name"],
        "sector": stock_meta["sector"],
        "is_disposition": bool(stock_meta.get("is_disposition", 0)),
        "is_attention": bool(stock_meta.get("is_attention", 0)),
        "close": last["close"],
        "change_pct": pv["change_pct"],
        "volume_lots": last["volume_lots"],
        "turnover_ntd": last["turnover_ntd"],
        "atr14": ind["atr14"][i],
        "total_score": total_score,
        "stock_thermometer": stock_thermo,
        "analysts": {
            "chip": chip,
            "chart": chart,
            "price_volume": pv,
            "news": news,
        },
    }


def generate_stock_advice(
    ev: Dict[str, Any],
    dt_plan: Dict[str, Any],
    sw_plan: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate an actionable CIO-style investment verdict for any queried stock."""
    score = float(ev["total_score"])
    chip = ev["analysts"]["chip"]
    chart = ev["analysts"]["chart"]
    pv = ev["analysts"]["price_volume"]
    dt_ratio = float(chip.get("daytrade_ratio", 0.15))

    if score >= 78:
        rating = "強力偏多"
        badge = "up"
        headline = f"{ev['code']} {ev['name']} 多維共振強勢（{score} 分），具備隔日沖與波段雙重攻擊條件。"
    elif score >= 66:
        rating = "偏多操作"
        badge = "up"
        headline = f"{ev['code']} {ev['name']} 結構偏多（{score} 分），建議以拉回承接為主、不盲目追高。"
    elif score >= 52:
        rating = "中性觀望"
        badge = "neutral"
        headline = f"{ev['code']} {ev['name']} 目前震盪整理（{score} 分），建議等待帶量表態或法人轉買再切入。"
    else:
        rating = "偏空警戒"
        badge = "down"
        headline = f"{ev['code']} {ev['name']} 技術與籌碼偏弱（{score} 分），短線不建議接刀或追價，優先保守觀望。"

    bullets: List[str] = [
        f"⚡ 隔日沖策略：建議買進 {dt_plan['entry_low']}～{dt_plan['entry_high']}（超過 {dt_plan['chase_limit']} 放棄追價），目標 T1 {dt_plan['target_1']}／T2 {dt_plan['target_2']}，跌破 {dt_plan['stop_loss']} 停損（R:R {dt_plan['risk_reward']}）。",
        f"📈 短波段策略：分批承接 {sw_plan['entry_low']}～{sw_plan['entry_high']}，波段目標 {sw_plan['target_1']}～{sw_plan['target_2']}，防守停損 {sw_plan['stop_loss']}。",
        f"🏦 籌碼判讀：近 5 日三大法人 {chip['inst_5d_lots']:+,.0f} 張、融資 {chip['margin_5d_lots']:+,.0f} 張（{'、'.join(chip.get('chip_trend_tags', []))}）。",
        f"📐 技術與價量：收盤 {ev['close']}（{pv['change_pct']:+.2f}%），5日量比 {pv['vol_ratio_5']}x，RSI(14)={chart['rsi14']}，關鍵支撐 {chart['support']}／壓力 {chart['resistance']}。",
    ]
    if dt_ratio >= 0.45:
        bullets.append(f"⚠️ 風險提醒：當沖佔比高達 {dt_ratio*100:.1f}%，隔日早盤震盪與獲利了結賣壓較重，務必嚴守停損與追高上限。")

    return {
        "rating": rating,
        "badge": badge,
        "headline": headline,
        "bullets": bullets,
    }


def build_price_plan(
    ev: Dict[str, Any],
    list_type: str,
    thermometer: Dict[str, Any],
    params: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """6. 總策略師暨風控長: compute transparent buy/sell/stop prices with TW tick rounding."""
    p = params or DEFAULT_STRATEGY_PARAMS
    close = float(ev["close"])
    atr14 = max(float(ev["atr14"]), close * 0.015)
    chase_pct = max(0.01, float(p.get("chase_limit_pct", 0.025)) + float(thermometer.get("chase_limit_delta", 0.0)))
    stop_pct = float(p.get("stop_loss_pct", 0.02))

    if list_type == "day_trade":
        entry_low = round_tw_tick(close * 0.995)
        entry_high = round_tw_tick(close * (1.0 + chase_pct * 0.72))
        chase_limit = round_tw_tick(close * (1.0 + chase_pct))
        t1 = round_tw_tick(max(close * 1.028, close + atr14 * 0.85))
        t2 = round_tw_tick(max(close * 1.052, close + atr14 * 1.45))
        stop_loss = round_tw_tick(min(close * (1.0 - stop_pct), close - atr14 * 0.65, entry_low * 0.985))
        if stop_loss >= entry_low:
            stop_loss = round_tw_tick(entry_low * 0.98)
        horizon = "隔日早盤～盤中（1 交易日）"
        action_note = f"開盤落於 {entry_low}～{entry_high} 內承接；若跳空超過 {chase_limit} 放棄追價，觸及 {t1} 先減碼一半。"
    else:
        ma5 = float(ev["analysts"]["chart"]["ma5"])
        entry_low = round_tw_tick(min(close * 0.985, ma5))
        entry_high = round_tw_tick(close * 1.012)
        chase_limit = round_tw_tick(close * 1.025)
        t1 = round_tw_tick(max(close * 1.065, close + atr14 * 2.0))
        t2 = round_tw_tick(max(close * 1.115, close + atr14 * 3.2))
        stop_loss = round_tw_tick(min(close * 0.955, float(ev["analysts"]["chart"]["support"]), entry_low * 0.975))
        if stop_loss >= entry_low:
            stop_loss = round_tw_tick(entry_low * 0.97)
        horizon = "短波段（3～15 交易日）"
        action_note = f"拉回 {entry_low}～{entry_high} 分批布局，跌破 {stop_loss} 嚴守停損，目標上看 {t1}～{t2}。"

    mid_entry = (entry_low + entry_high) / 2.0
    risk = max(mid_entry - stop_loss, 0.01)
    reward = max(t1 - mid_entry, 0.01)
    rr = round(reward / risk, 2)

    return {
        "code": ev["code"],
        "name": ev["name"],
        "sector": ev["sector"],
        "list_type": list_type,
        "price_tier": "under_200" if close < 200.0 else "over_200",
        "close": close,
        "change_pct": ev["change_pct"],
        "volume_lots": ev["volume_lots"],
        "total_score": ev["total_score"],
        "is_attention": ev["is_attention"],
        "stock_thermometer": ev["stock_thermometer"],
        "entry_low": entry_low,
        "entry_high": entry_high,
        "chase_limit": chase_limit,
        "target_1": t1,
        "target_2": t2,
        "stop_loss": stop_loss,
        "risk_reward": rr,
        "horizon": horizon,
        "action_note": action_note,
        "morning_light": "green",
        "morning_note": "待 06:00 早報結合美股與夜盤進行盤前校準",
        "scores": {
            "chip": ev["analysts"]["chip"]["score"],
            "chart": ev["analysts"]["chart"]["score"],
            "price_volume": ev["analysts"]["price_volume"]["score"],
            "news": ev["analysts"]["news"]["score"],
        },
        "reasons": {
            "chip": ev["analysts"]["chip"]["summary"],
            "chart": ev["analysts"]["chart"]["summary"],
            "price_volume": ev["analysts"]["price_volume"]["summary"],
            "news": ev["analysts"]["news"]["summary"],
        },
        "top_broker": ev["analysts"]["chip"]["top_broker"],
        "daytrade_ratio": ev["analysts"]["chip"]["daytrade_ratio"],
        "inst_5d_lots": ev["analysts"]["chip"]["inst_5d_lots"],
        "margin_5d_lots": ev["analysts"]["chip"]["margin_5d_lots"],
        "chip_trend_tags": ev["analysts"]["chip"]["chip_trend_tags"],
    }


def calibrate_picks_for_morning(
    picks: List[Dict[str, Any]],
    global_analysis: Dict[str, Any],
    morning_thermo: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Apply 06:00 morning pre-market traffic lights & price adjustments."""
    tx_night = float(global_analysis.get("tx_night_pct", 0.0))
    sox = float(global_analysis.get("sox_pct", 0.0))
    tech_sectors = {"半導體", "AI伺服器", "IC設計", "散熱", "ASIC", "網通/CPO", "晶圓代工", "電源/AI"}

    calibrated: List[Dict[str, Any]] = []
    for item in picks:
        p = dict(item)
        is_tech = p["sector"] in tech_sectors
        effective_gap = tx_night + (sox * 0.25 if is_tech else 0.0)

        if effective_gap <= -0.8 or float(morning_thermo["score"]) <= 25:
            p["morning_light"] = "red"
            p["entry_low"] = round_tw_tick(p["entry_low"] * 0.988)
            p["entry_high"] = round_tw_tick(p["entry_high"] * 0.99)
            p["morning_note"] = f"🔴 夜盤/費半偏弱（夜盤 {tx_night:+.2f}%），建議觀望或等回測下緣 {p['entry_low']} 站穩再考慮。"
        elif effective_gap >= 1.3 or float(morning_thermo["score"]) >= 82:
            p["morning_light"] = "yellow"
            p["morning_note"] = f"🟡 盤前大幅偏多（夜盤 {tx_night:+.2f}%），嚴守追高上限 {p['chase_limit']}，開高過大勿盲追。"
        else:
            p["morning_light"] = "green"
            p["morning_note"] = f"🟢 盤前氣氛穩定（夜盤 {tx_night:+.2f}%），維持原訂 {p['entry_low']}～{p['entry_high']} 進場計畫。"
        calibrated.append(p)
    return calibrated
