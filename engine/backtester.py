from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .agents import build_price_plan, evaluate_stock_full
from .config import (
    BROKER_DISCOUNT,
    BROKER_FEE_RATE,
    DAY_TRADE_TAX_RATE,
    DB_PATH,
    DEFAULT_ANALYST_WEIGHTS,
    DEFAULT_SLIPPAGE,
    DEFAULT_STRATEGY_PARAMS,
    STOCK_TAX_RATE,
)
from .db import get_config_value, get_connection


def _net_return_pct(entry_price: float, exit_price: float, is_day_trade: bool = True) -> float:
    gross = (exit_price - entry_price) / max(entry_price, 0.01)
    fee_roundtrip = 2.0 * BROKER_FEE_RATE * BROKER_DISCOUNT
    tax = DAY_TRADE_TAX_RATE if is_day_trade else STOCK_TAX_RATE
    cost = fee_roundtrip + tax + (2.0 * DEFAULT_SLIPPAGE)
    return round((gross - cost) * 100.0, 2)


def simulate_next_day_trade(pick: Dict[str, Any], next_bar: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a day-trade signal against the next trading day's actual OHLC."""
    open_p = float(next_bar["open"])
    high_p = float(next_bar["high"])
    low_p = float(next_bar["low"])
    close_p = float(next_bar["close"])

    chase_limit = float(pick["chase_limit"])
    entry_high = float(pick["entry_high"])
    target_1 = float(pick["target_1"])
    stop_loss = float(pick["stop_loss"])

    # If opens above chase limit -> disciplined skip
    if open_p > chase_limit:
        return {
            "triggered": 0,
            "outcome": "SKIPPED_GAP",
            "net_return_pct": 0.0,
        }

    entry_price = min(open_p, entry_high)
    # Conservative order: if low hits stop_loss before/on same bar as target_1 when open < close_prev, assume stop
    hit_stop = low_p <= stop_loss
    hit_t1 = high_p >= target_1

    if hit_t1 and not hit_stop:
        exit_p = target_1
        outcome = "HIT_T1"
    elif hit_stop and not hit_t1:
        exit_p = stop_loss
        outcome = "STOP_LOSS"
    elif hit_t1 and hit_stop:
        # Conservative tie-breaker: assume stop hit if close is lower than open
        if close_p >= open_p:
            exit_p = target_1
            outcome = "HIT_T1"
        else:
            exit_p = stop_loss
            outcome = "STOP_LOSS"
    else:
        exit_p = close_p
        outcome = "CLOSE_PROFIT" if close_p > entry_price else "CLOSE_LOSS"

    ret = _net_return_pct(entry_price, exit_p, is_day_trade=True)
    return {
        "triggered": 1,
        "outcome": outcome,
        "net_return_pct": ret,
    }


def run_forward_audit_for_date(signal_date: str, eval_date: str, db_path: Path = DB_PATH) -> int:
    """Compare signal_date's evening report picks against eval_date's actual bars."""
    conn = get_connection(db_path)
    rep = conn.execute(
        "SELECT day_trade_picks_json, swing_picks_json FROM daily_reports WHERE trade_date = ? AND session = 'evening'",
        (signal_date,),
    ).fetchone()
    if not rep:
        conn.close()
        return 0

    dt_picks = json.loads(rep["day_trade_picks_json"])
    count = 0
    for pick in dt_picks:
        bar = conn.execute(
            "SELECT * FROM daily_bars WHERE trade_date = ? AND code = ?",
            (eval_date, pick["code"]),
        ).fetchone()
        if not bar:
            continue
        res = simulate_next_day_trade(pick, dict(bar))
        conn.execute(
            """
            INSERT OR REPLACE INTO forward_audit (
                signal_date, eval_date, list_type, code, name,
                entry_low, entry_high, target_1, stop_loss,
                actual_open, actual_high, actual_low, actual_close,
                triggered, outcome, net_return_pct
            ) VALUES (?, ?, 'day_trade', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                signal_date, eval_date, pick["code"], pick["name"],
                pick["entry_low"], pick["entry_high"], pick["target_1"], pick["stop_loss"],
                bar["open"], bar["high"], bar["low"], bar["close"],
                res["triggered"], res["outcome"], res["net_return_pct"],
            ),
        )
        count += 1

    conn.commit()
    conn.close()
    return count


def run_historical_backtest(lookback_days: int = 70, db_path: Path = DB_PATH) -> Dict[str, Any]:
    """7. 回歸測試員 (Backtester): full historical simulation + temperature-band breakdown + optimization proposals."""
    conn = get_connection(db_path)
    market_rows = conn.execute(
        "SELECT * FROM market_daily ORDER BY trade_date ASC"
    ).fetchall()
    stocks = {
        r["code"]: dict(r)
        for r in conn.execute("SELECT * FROM stocks").fetchall()
    }
    all_bars_rows = conn.execute(
        "SELECT * FROM daily_bars ORDER BY code, trade_date ASC"
    ).fetchall()
    conn.close()

    if len(market_rows) < 35:
        return {"error": "歷史資料不足，至少需 35 個交易日"}

    bars_by_code: Dict[str, List[Dict[str, Any]]] = {}
    bar_lookup: Dict[tuple, Dict[str, Any]] = {}
    for r in all_bars_rows:
        d = dict(r)
        bars_by_code.setdefault(d["code"], []).append(d)
        bar_lookup[(d["trade_date"], d["code"])] = d

    analyst_weights = get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS, db_path=db_path)
    params = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS, db_path=db_path)
    thermo_weights = get_config_value("thermometer_weights", db_path=db_path)

    start_idx = max(25, len(market_rows) - lookback_days - 1)
    equity = 100.0
    peak_equity = 100.0
    max_dd = 0.0

    equity_curve: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []

    bands = [
        ("0-20 冰點", 0, 20),
        ("21-40 偏冷", 21, 40),
        ("41-60 中性", 41, 60),
        ("61-80 黃金多頭", 61, 80),
        ("81-100 過熱", 81, 100),
    ]
    band_buckets: Dict[str, List[float]] = {b[0]: [] for b in bands}

    for idx in range(start_idx, len(market_rows) - 1):
        sig_date = market_rows[idx]["trade_date"]
        next_date = market_rows[idx + 1]["trade_date"]
        thermo_score = float(market_rows[idx]["thermometer_score"])
        thermo_stub = {
            "score": thermo_score,
            "chase_limit_delta": -0.008 if thermo_score >= 81 else (0.005 if thermo_score >= 61 else 0.0),
        }

        # Screen candidates on sig_date
        candidates: List[Dict[str, Any]] = []
        for code, meta in stocks.items():
            if meta.get("is_disposition"):
                continue
            code_bars = bars_by_code.get(code, [])
            # Slice up to sig_date
            hist = [b for b in code_bars if b["trade_date"] <= sig_date]
            if len(hist) < 22:
                continue
            last_b = hist[-1]
            if last_b["volume_lots"] < params["min_volume_lots"] or last_b["turnover_ntd"] < params["min_turnover_ntd"]:
                continue
            ev = evaluate_stock_full(meta, hist[-60:], analyst_weights=analyst_weights, thermo_weights=thermo_weights)
            if ev["total_score"] >= params["day_trade_min_score"]:
                candidates.append(ev)

        candidates.sort(key=lambda x: x["total_score"], reverse=True)
        max_picks = 1 if thermo_score <= 20 else (2 if thermo_score <= 40 else (3 if thermo_score >= 81 else 4))
        chosen = candidates[:max_picks]

        day_returns: List[float] = []
        for ev in chosen:
            next_bar = bar_lookup.get((next_date, ev["code"]))
            if not next_bar:
                continue
            plan = build_price_plan(ev, "day_trade", thermo_stub, params=params)
            sim = simulate_next_day_trade(plan, next_bar)
            if sim["triggered"]:
                r_pct = sim["net_return_pct"]
                day_returns.append(r_pct)
                trades.append(
                    {
                        "signal_date": sig_date,
                        "eval_date": next_date,
                        "code": ev["code"],
                        "name": ev["name"],
                        "score": ev["total_score"],
                        "thermo_score": thermo_score,
                        "outcome": sim["outcome"],
                        "net_return_pct": r_pct,
                    }
                )
                for b_name, lo, hi in bands:
                    if lo <= thermo_score <= hi:
                        band_buckets[b_name].append(r_pct)
                        break

        if day_returns:
            avg_day_ret = sum(day_returns) / len(day_returns)
            equity = round(equity * (1.0 + avg_day_ret / 100.0), 2)
        peak_equity = max(peak_equity, equity)
        dd = ((equity - peak_equity) / peak_equity) * 100.0
        max_dd = min(max_dd, dd)

        equity_curve.append(
            {
                "date": next_date,
                "equity": equity,
                "thermo_score": thermo_score,
                "taiex_close": market_rows[idx + 1]["taiex_close"],
            }
        )

    wins = [t["net_return_pct"] for t in trades if t["net_return_pct"] > 0]
    losses = [t["net_return_pct"] for t in trades if t["net_return_pct"] <= 0]
    total_trades = len(trades)
    win_rate = round((len(wins) / total_trades) * 100.0, 1) if total_trades else 0.0
    avg_win = round(sum(wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(abs(sum(losses) / len(losses)), 2) if losses else 0.0
    profit_factor = round((sum(wins) / abs(sum(losses))), 2) if losses and sum(losses) != 0 else (2.0 if wins else 0.0)
    expectancy = round(sum(t["net_return_pct"] for t in trades) / total_trades, 2) if total_trades else 0.0

    metrics = {
        "total_trades": total_trades,
        "win_rate_pct": win_rate,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "profit_factor": profit_factor,
        "expectancy_pct": expectancy,
        "total_return_pct": round(equity - 100.0, 2),
        "max_drawdown_pct": round(abs(max_dd), 2),
        "cost_model": "手續費 0.1425%×6折 + 當沖稅 0.15% + 單邊滑價 0.2%",
    }

    temp_band_stats: List[Dict[str, Any]] = []
    for b_name, _, _ in bands:
        rets = band_buckets[b_name]
        cnt = len(rets)
        bw = round((len([x for x in rets if x > 0]) / cnt) * 100.0, 1) if cnt else 0.0
        bavg = round(sum(rets) / cnt, 2) if cnt else 0.0
        temp_band_stats.append(
            {
                "band": b_name,
                "trades": cnt,
                "win_rate_pct": bw,
                "avg_return_pct": bavg,
            }
        )

    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT INTO backtest_runs (
            run_at, strategy_name, lookback_days, metrics_json,
            equity_curve_json, temp_band_stats_json, trades_sample_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_str,
            "隔日沖四維共振策略 v1.0",
            lookback_days,
            json.dumps(metrics, ensure_ascii=False),
            json.dumps(equity_curve, ensure_ascii=False),
            json.dumps(temp_band_stats, ensure_ascii=False),
            json.dumps(trades[-30:], ensure_ascii=False),
        ),
    )

    # Dynamic, non-repeating optimization proposals based on CURRENT active config & backtest bottlenecks
    pending_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM optimization_proposals WHERE status = 'PENDING'"
    ).fetchone()["c"]
    applied_titles = {
        r["title"]
        for r in conn.execute("SELECT title FROM optimization_proposals WHERE status = 'APPLIED'").fetchall()
    }
    if pending_cnt == 0:
        best_band = max(temp_band_stats, key=lambda x: x["win_rate_pct"] if x["trades"] > 0 else -1)
        stop_cnt = sum(1 for t in trades if t.get("outcome") == "STOP_LOSS")
        stop_ratio = (stop_cnt / total_trades) if total_trades else 0.0

        cur_chip_w = float(analyst_weights.get("chip", 0.30))
        cur_min_score = float(params.get("day_trade_min_score", 68.0))
        cur_chase = float(params.get("chase_limit_pct", 0.025))
        cur_stop = float(params.get("stop_loss_pct", 0.02))

        candidate_props: List[Dict[str, Any]] = []
        if cur_chip_w < 0.34:
            candidate_props.append({
                "title": "提高籌碼權重至 35% 並收緊過熱區追價上限",
                "rationale": f"回測顯示「{best_band['band']}」區間勝率達 {best_band['win_rate_pct']}%，將籌碼權重由 {int(cur_chip_w*100)}% 調升至 35% 可過濾虛漲股。",
                "changes": {
                    "analyst_weights": {"chip": 0.35, "chart": 0.25, "price_volume": 0.22, "news": 0.18},
                    "strategy_params_patch": {"chase_limit_pct": 0.022},
                },
                "impact": "預估強化籌碼集中股占比，過濾隔日沖倒貨風險",
            })
        if cur_min_score < 70.0:
            candidate_props.append({
                "title": "提高隔日沖門檻至 70 分（精選高共識標的）",
                "rationale": f"目前門檻 {cur_min_score:.0f} 分共模擬 {total_trades} 筆（勝率 {win_rate}%），提高至 70 分可剔除邊緣雜訊標的。",
                "changes": {
                    "strategy_params_patch": {"day_trade_min_score": 70.0, "stop_loss_pct": 0.018},
                },
                "impact": "交易筆數減少約 15–20%，聚焦高共識強勢股",
            })
        if cur_stop < 0.025 and stop_ratio >= 0.30:
            candidate_props.append({
                "title": "放寬隔日沖停損至 -2.8%（避免早盤洗盤掃損）",
                "rationale": f"目前停損僅 -{cur_stop*100:.1f}%，回測中有 {stop_cnt}/{total_trades} 筆（{stop_ratio*100:.0f}%）觸及停損出場，顯示早盤震盪容易把強勢股洗掉。",
                "changes": {
                    "strategy_params_patch": {"stop_loss_pct": 0.028},
                },
                "impact": "降低早盤假跌破掃損機率，提升觸及 T1 機率",
            })
        if cur_chase > 0.016:
            candidate_props.append({
                "title": "嚴控追高上限至 +1.5%（只買低接、避開開高走低）",
                "rationale": f"目前追高上限為 +{cur_chase*100:.1f}%，在震盪盤容易買在早盤高點。下修至 +1.5% 可強制跳過開高過多的隔日沖陷阱。",
                "changes": {
                    "strategy_params_patch": {"chase_limit_pct": 0.015},
                },
                "impact": "減少開高走低虧損，改善單筆期望值",
            })
        if cur_min_score < 74.0 and win_rate < 42.0:
            candidate_props.append({
                "title": "拉高精選門檻至 74 分並拉高價量動能權重至 30%",
                "rationale": f"目前勝率 {win_rate}%（共 {total_trades} 筆），改為只操作四維高分（≥74 分）且價量表態明確的領漲股。",
                "changes": {
                    "analyst_weights": {"chip": 0.35, "chart": 0.20, "price_volume": 0.30, "news": 0.15},
                    "strategy_params_patch": {"day_trade_min_score": 74.0},
                },
                "impact": "大幅精簡出手次數，專攻最頂級動能標的",
            })

        fresh = [p for p in candidate_props if p["title"] not in applied_titles][:2]
        for prop in fresh:
            conn.execute(
                """
                INSERT INTO optimization_proposals (
                    created_at, title, rationale, proposed_changes_json, expected_impact, status
                ) VALUES (?, ?, ?, ?, ?, 'PENDING')
                """,
                (
                    now_str,
                    prop["title"],
                    prop["rationale"],
                    json.dumps(prop["changes"], ensure_ascii=False),
                    prop["impact"],
                ),
            )

    conn.commit()
    conn.close()
    return {
        "run_at": now_str,
        "metrics": metrics,
        "equity_curve": equity_curve,
        "temp_band_stats": temp_band_stats,
        "trades_sample": trades[-30:],
    }
