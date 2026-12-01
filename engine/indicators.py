from __future__ import annotations

from typing import Dict, List, Optional, Tuple


def sma(values: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    running = 0.0
    for i, val in enumerate(values):
        running += val
        if i >= period:
            running -= values[i - period]
        if i + 1 >= period:
            out.append(round(running / period, 2))
        else:
            out.append(None)
    return out


def ema(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for val in values[1:]:
        out.append(val * k + out[-1] * (1.0 - k))
    return out


def rsi(closes: List[float], period: int = 14) -> List[float]:
    if not closes:
        return []
    if len(closes) == 1:
        return [50.0]

    gains: List[float] = [0.0]
    losses: List[float] = [0.0]
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    out: List[float] = [50.0]
    avg_gain = 0.0
    avg_loss = 0.0
    for i in range(1, len(closes)):
        if i < period:
            avg_gain = sum(gains[1 : i + 1]) / i
            avg_loss = sum(losses[1 : i + 1]) / i
        elif i == period:
            avg_gain = sum(gains[1 : period + 1]) / period
            avg_loss = sum(losses[1 : period + 1]) / period
        else:
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        if avg_loss == 0:
            val = 100.0 if avg_gain > 0 else 50.0
        else:
            rs = avg_gain / avg_loss
            val = 100.0 - (100.0 / (1.0 + rs))
        out.append(round(val, 2))
    return out


def atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> List[float]:
    if not closes:
        return []
    trs: List[float] = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)

    out: List[float] = []
    running = 0.0
    for i, tr in enumerate(trs):
        if i < period:
            running += tr
            out.append(round(running / (i + 1), 2))
        else:
            prev = out[-1]
            out.append(round((prev * (period - 1) + tr) / period, 2))
    return out


def macd(closes: List[float]) -> Tuple[List[float], List[float], List[float]]:
    if not closes:
        return [], [], []
    ema12 = ema(closes, 12)
    ema26 = ema(closes, 26)
    dif = [a - b for a, b in zip(ema12, ema26)]
    dea = ema(dif, 9)
    hist = [round(a - b, 3) for a, b in zip(dif, dea)]
    return [round(x, 3) for x in dif], [round(x, 3) for x in dea], hist


def kd(highs: List[float], lows: List[float], closes: List[float], period: int = 9) -> Tuple[List[float], List[float]]:
    if not closes:
        return [], []
    ks: List[float] = []
    ds: List[float] = []
    k_val = 50.0
    d_val = 50.0
    for i in range(len(closes)):
        start = max(0, i - period + 1)
        hh = max(highs[start : i + 1])
        ll = min(lows[start : i + 1])
        rsv = 50.0 if hh == ll else ((closes[i] - ll) / (hh - ll)) * 100.0
        k_val = (2.0 / 3.0) * k_val + (1.0 / 3.0) * rsv
        d_val = (2.0 / 3.0) * d_val + (1.0 / 3.0) * k_val
        ks.append(round(k_val, 2))
        ds.append(round(d_val, 2))
    return ks, ds


def round_tw_tick(price: float) -> float:
    """Round price to valid Taiwan Stock Exchange tick size."""
    if price < 10:
        tick = 0.01
    elif price < 50:
        tick = 0.05
    elif price < 100:
        tick = 0.1
    elif price < 500:
        tick = 0.5
    elif price < 1000:
        tick = 1.0
    else:
        tick = 5.0
    return round(round(price / tick) * tick, 2)


def compute_bar_indicators(bars: List[Dict[str, float]]) -> Dict[str, object]:
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    vols = [b["volume_lots"] for b in bars]

    ma5 = sma(closes, 5)
    ma10 = sma(closes, 10)
    ma20 = sma(closes, 20)
    ma60 = sma(closes, 60)
    vol_ma5 = sma(vols, 5)
    vol_ma20 = sma(vols, 20)
    rsi14 = rsi(closes, 14)
    atr14 = atr(highs, lows, closes, 14)
    dif, dea, hist = macd(closes)
    k_vals, d_vals = kd(highs, lows, closes, 9)

    return {
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "vol_ma5": vol_ma5,
        "vol_ma20": vol_ma20,
        "rsi14": rsi14,
        "atr14": atr14,
        "macd_dif": dif,
        "macd_dea": dea,
        "macd_hist": hist,
        "k9": k_vals,
        "d9": d_vals,
    }
