from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .agents import (
    analyze_global_night,
    build_price_plan,
    calibrate_picks_for_morning,
    evaluate_stock_full,
)
from .backtester import run_forward_audit_for_date, run_historical_backtest
from .config import (
    DB_PATH,
    DEFAULT_ANALYST_WEIGHTS,
    DEFAULT_STRATEGY_PARAMS,
    DEFAULT_THERMOMETER_WEIGHTS,
)
from .data_sources import (
    seed_demo_market_data,
    try_fetch_live_global_session,
    try_fetch_live_twse_latest,
)
from .db import get_config_value, get_connection, get_report, init_db
from .mailer import save_and_maybe_send_report_email, send_validator_alert_email
from .news_intel import build_news_intelligence
from .thermometer import calibrate_morning_thermometer, get_zone_info
from .validator import validate_report


def _attach_validation(
    trade_date: str,
    session: str,
    send_alert_on_fail: bool = False,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Run 8. 資料驗證師 as a HARD QA GATEKEEPER: rollback & block publishing if FAIL."""
    rep = get_report(trade_date, session=session, db_path=db_path)
    if not rep:
        return {"status": "FAIL", "blocked": True, "trust_score": 0, "summary": "找不到報表"}
    val = validate_report(rep, db_path=db_path)
    conn = get_connection(db_path)
    if val.get("status") == "FAIL":
        # HARD GATE: delete the broken report so the webpage NEVER publishes broken/empty data!
        conn.execute(
            "DELETE FROM daily_reports WHERE trade_date = ? AND session = ?",
            (trade_date, session),
        )
        conn.commit()
        conn.close()
        val["blocked"] = True
        if send_alert_on_fail:
            send_validator_alert_email(trade_date, session, val)
        return val

    conn.execute(
        "UPDATE daily_reports SET validation_json = ? WHERE trade_date = ? AND session = ?",
        (json.dumps(val, ensure_ascii=False), trade_date, session),
    )
    conn.commit()
    conn.close()
    val["blocked"] = False
    return val


def _load_market_thermo(trade_date: str, db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    conn = get_connection(db_path)
    row = conn.execute("SELECT * FROM market_daily WHERE trade_date = ?", (trade_date,)).fetchone()
    conn.close()
    if not row:
        return None
    score = float(row["thermometer_score"])
    z = get_zone_info(score)
    return {
        "score": score,
        "evening_score": score,
        "morning_delta": 0.0,
        "zone": z["zone"],
        "short_label": z["short_label"],
        "emoji": z["emoji"],
        "level": z["level"],
        "max_day_trade_picks": z["max_day_trade_picks"],
        "chase_limit_delta": z["chase_limit_delta"],
        "guidance": z["guidance"],
        "taiex_close": row["taiex_close"],
        "taiex_change_pct": row["taiex_change_pct"],
        "turnover_billion": row["turnover_billion"],
        "foreign_net_billion": row["foreign_net_billion"],
        "trust_net_billion": row["trust_net_billion"],
        "dealer_net_billion": row["dealer_net_billion"],
        "margin_change_billion": row["margin_change_billion"],
        "rsi14": row["rsi14"],
        "factors": json.loads(row["thermometer_factors_json"]),
    }


def run_close_report(
    trade_date: Optional[str] = None,
    mode: str = "demo",
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Run the 14:00 Market Close Report (first-look price/volume + forward audit right after 13:30 close)."""
    init_db(db_path)
    actual_mode = mode
    live_note = ""
    if mode == "live":
        ok, live_note = try_fetch_live_twse_latest(db_path)
        if not ok:
            actual_mode = "demo_fallback"

    conn = get_connection(db_path)
    if not trade_date:
        row = conn.execute("SELECT MAX(trade_date) AS d FROM market_daily").fetchone()
        trade_date = row["d"] if row and row["d"] else None
    prev_row = conn.execute(
        "SELECT MAX(trade_date) AS d FROM market_daily WHERE trade_date < ?",
        (trade_date,),
    ).fetchone()
    prev_date = prev_row["d"] if prev_row else None

    stocks = [dict(r) for r in conn.execute("SELECT * FROM stocks").fetchall()]
    all_bars_by_code: Dict[str, List[Dict[str, Any]]] = {}
    for s in stocks:
        rows = conn.execute(
            "SELECT * FROM daily_bars WHERE code = ? AND trade_date <= ? ORDER BY trade_date ASC",
            (s["code"], trade_date),
        ).fetchall()
        all_bars_by_code[s["code"]] = [dict(r) for r in rows[-70:]]
    conn.close()

    if prev_date:
        run_forward_audit_for_date(prev_date, trade_date, db_path=db_path)

    thermo = _load_market_thermo(trade_date, db_path=db_path)
    if not thermo:
        raise RuntimeError(f"找不到 {trade_date} 的大盤資料")

    analyst_weights = get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS, db_path=db_path)
    thermo_weights = get_config_value("thermometer_weights", DEFAULT_THERMOMETER_WEIGHTS, db_path=db_path)
    params = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS, db_path=db_path)

    evaluations: List[Dict[str, Any]] = []
    for s in stocks:
        if s.get("is_disposition"):
            continue
        bars = all_bars_by_code.get(s["code"], [])
        if len(bars) < 20:
            continue
        last = bars[-1]
        if last["volume_lots"] < params["min_volume_lots"] or last["turnover_ntd"] < params["min_turnover_ntd"]:
            continue
        ev = evaluate_stock_full(s, bars, analyst_weights=analyst_weights, thermo_weights=thermo_weights)
        evaluations.append(ev)

    # Close report highlights intraday price-volume & chart momentum immediately after 13:30 close
    dt_sorted = sorted(
        evaluations,
        key=lambda e: (
            e["analysts"]["price_volume"]["score"] * 0.40
            + e["analysts"]["chart"]["score"] * 0.30
            + e["total_score"] * 0.30
        ),
        reverse=True,
    )
    per_tier = int(params.get("max_day_trade_picks", 5))
    dt_under_200 = [e for e in dt_sorted if float(e["close"]) < 200.0][:per_tier]
    dt_over_200 = [e for e in dt_sorted if float(e["close"]) >= 200.0][:per_tier]
    day_trade_picks = [
        build_price_plan(e, "day_trade", thermo, params=params)
        for e in (dt_under_200 + dt_over_200)
    ]
    for item in day_trade_picks:
        item["morning_note"] = "🔔 收盤初版快訊（三大法人將於 15:30 公布、融資 20:30 公布，21:00 晚報將完成最終籌碼定案）"

    swing_sorted = sorted(
        evaluations,
        key=lambda e: (
            e["total_score"] * 0.60
            + e["analysts"]["chart"]["score"] * 0.25
            + e["analysts"]["news"]["score"] * 0.15
        ),
        reverse=True,
    )
    max_sw = int(params.get("max_swing_picks", 5))
    swing_picks = [
        build_price_plan(e, "swing", thermo, params=params)
        for e in swing_sorted[:max_sw]
    ]
    for item in swing_picks:
        item["morning_note"] = "🔔 收盤初版快訊（21:00 晚報將補齊最新三大法人與融資籌碼）"

    market_summary = (
        f"【14:30 收盤報】加權指數收 {thermo['taiex_close']:,.2f}（{thermo['taiex_change_pct']:+.2f}%），"
        f"成交值 {thermo['turnover_billion']:.0f} 億元。初版市場溫度計 {thermo['score']:.1f}°（{thermo['zone']}），"
        f"三大法人與最新融資將於 21:00 晚報完成最終定案。"
    )
    if live_note:
        market_summary += f" [{live_note}]"

    all_plans_map = {
        e["code"]: build_price_plan(e, "day_trade", thermo, params=params)
        for e in evaluations
    }
    news_intel = build_news_intelligence(evaluations, all_plans_map, live_fetch=(mode == "live"))

    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_reports (
            trade_date, session, generated_at, data_mode, thermometer_json,
            market_summary, global_context_json, day_trade_picks_json,
            swing_picks_json, risk_guidance, news_intel_json
        ) VALUES (?, 'close', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade_date, now_str, actual_mode,
            json.dumps(thermo, ensure_ascii=False),
            market_summary,
            json.dumps({}, ensure_ascii=False),
            json.dumps(day_trade_picks, ensure_ascii=False),
            json.dumps(swing_picks, ensure_ascii=False),
            thermo["guidance"],
            json.dumps(news_intel, ensure_ascii=False),
        ),
    )
    conn.commit()
    conn.close()

    val = _attach_validation(trade_date, "close", send_alert_on_fail=(mode == "live"), db_path=db_path)
    email_sent, email_msg = False, ""
    if val.get("blocked"):
        email_msg = "🚨 資料驗證師已攔截異常報表（已自動退件，不發佈、不寄送錯誤報告）"
    elif mode == "live":
        full_rep = get_report(trade_date, session="close", db_path=db_path)
        if full_rep:
            email_sent, email_msg, _ = save_and_maybe_send_report_email(full_rep)

    return {
        "trade_date": trade_date,
        "session": "close",
        "thermometer_score": thermo["score"],
        "day_trade_count": len(day_trade_picks),
        "swing_count": len(swing_picks),
        "mode": actual_mode,
        "validation_status": val.get("status", ""),
        "validation_score": val.get("trust_score", 0),
        "email_sent": email_sent,
        "email_status": email_msg,
    }


def run_evening_report(
    trade_date: Optional[str] = None,
    mode: str = "demo",
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Run the 20:00 Evening Report pipeline."""
    init_db(db_path)
    actual_mode = mode
    live_note = ""
    if mode == "live":
        ok, live_note = try_fetch_live_twse_latest(db_path)
        if not ok:
            actual_mode = "demo_fallback"

    conn = get_connection(db_path)
    if not trade_date:
        row = conn.execute("SELECT MAX(trade_date) AS d FROM market_daily").fetchone()
        trade_date = row["d"] if row and row["d"] else None
    if not trade_date:
        conn.close()
        seed_demo_market_data(db_path=db_path)
        conn = get_connection(db_path)
        trade_date = conn.execute("SELECT MAX(trade_date) AS d FROM market_daily").fetchone()["d"]

    # Check if there is a previous trading date to audit
    prev_row = conn.execute(
        "SELECT MAX(trade_date) AS d FROM market_daily WHERE trade_date < ?",
        (trade_date,),
    ).fetchone()
    prev_date = prev_row["d"] if prev_row else None

    stocks = [dict(r) for r in conn.execute("SELECT * FROM stocks").fetchall()]
    all_bars_by_code: Dict[str, List[Dict[str, Any]]] = {}
    for s in stocks:
        rows = conn.execute(
            """
            SELECT * FROM daily_bars
            WHERE code = ? AND trade_date <= ?
            ORDER BY trade_date ASC
            """,
            (s["code"], trade_date),
        ).fetchall()
        all_bars_by_code[s["code"]] = [dict(r) for r in rows[-70:]]
    conn.close()

    if prev_date:
        run_forward_audit_for_date(prev_date, trade_date, db_path=db_path)

    thermo = _load_market_thermo(trade_date, db_path=db_path)
    if not thermo:
        raise RuntimeError(f"找不到 {trade_date} 的大盤資料")

    analyst_weights = get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS, db_path=db_path)
    thermo_weights = get_config_value("thermometer_weights", DEFAULT_THERMOMETER_WEIGHTS, db_path=db_path)
    params = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS, db_path=db_path)

    evaluations: List[Dict[str, Any]] = []
    for s in stocks:
        if s.get("is_disposition"):
            continue
        bars = all_bars_by_code.get(s["code"], [])
        if len(bars) < 20:
            continue
        last = bars[-1]
        if last["volume_lots"] < params["min_volume_lots"] or last["turnover_ntd"] < params["min_turnover_ntd"]:
            continue
        ev = evaluate_stock_full(s, bars, analyst_weights=analyst_weights, thermo_weights=thermo_weights)
        evaluations.append(ev)

    # Day-trade ranking: select top 5 under NT$200 and top 5 >= NT$200
    dt_sorted = sorted(
        evaluations,
        key=lambda e: (
            e["total_score"] * 0.65
            + e["analysts"]["price_volume"]["score"] * 0.20
            + e["analysts"]["chip"]["score"] * 0.15
        ),
        reverse=True,
    )
    per_tier = int(params.get("max_day_trade_picks", 5))
    dt_under_200 = [e for e in dt_sorted if float(e["close"]) < 200.0][:per_tier]
    dt_over_200 = [e for e in dt_sorted if float(e["close"]) >= 200.0][:per_tier]
    day_trade_picks = [
        build_price_plan(e, "day_trade", thermo, params=params)
        for e in (dt_under_200 + dt_over_200)
    ]

    # Swing ranking emphasizes chart trend + chips + news catalyst
    swing_sorted = sorted(
        evaluations,
        key=lambda e: (
            e["total_score"] * 0.60
            + e["analysts"]["chart"]["score"] * 0.25
            + e["analysts"]["news"]["score"] * 0.15
        ),
        reverse=True,
    )
    max_sw = int(params.get("max_swing_picks", 5))
    sw_candidates = [e for e in swing_sorted if e["total_score"] >= params.get("swing_min_score", 66.0)]
    if len(sw_candidates) < 3:
        sw_candidates = swing_sorted[:max_sw]
    swing_picks = [
        build_price_plan(e, "swing", thermo, params=params)
        for e in sw_candidates[:max_sw]
    ]

    market_summary = (
        f"【21:00 晚報】加權指數收 {thermo['taiex_close']:,.2f}（{thermo['taiex_change_pct']:+.2f}%），"
        f"成交值 {thermo['turnover_billion']:.0f} 億元；外資 {thermo['foreign_net_billion']:+.1f} 億、"
        f"投信 {thermo['trust_net_billion']:+.1f} 億。市場信心溫度計為 {thermo['score']:.1f}°（{thermo['zone']}）。"
    )
    if live_note:
        market_summary += f" [{live_note}]"

    all_plans_map = {
        e["code"]: build_price_plan(e, "day_trade", thermo, params=params)
        for e in evaluations
    }
    news_intel = build_news_intelligence(evaluations, all_plans_map, live_fetch=(mode == "live"))

    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_reports (
            trade_date, session, generated_at, data_mode, thermometer_json,
            market_summary, global_context_json, day_trade_picks_json,
            swing_picks_json, risk_guidance, news_intel_json
        ) VALUES (?, 'evening', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade_date,
            now_str,
            actual_mode,
            json.dumps(thermo, ensure_ascii=False),
            market_summary,
            json.dumps({}, ensure_ascii=False),
            json.dumps(day_trade_picks, ensure_ascii=False),
            json.dumps(swing_picks, ensure_ascii=False),
            thermo["guidance"],
            json.dumps(news_intel, ensure_ascii=False),
        ),
    )
    conn.commit()
    conn.close()
    val = _attach_validation(trade_date, "evening", send_alert_on_fail=(mode == "live"), db_path=db_path)
    email_sent, email_msg = False, ""
    if val.get("blocked"):
        email_msg = "🚨 資料驗證師已攔截異常報表（已自動退件，不發佈、不寄送錯誤報告）"
    elif mode == "live":
        full_rep = get_report(trade_date, session="evening", db_path=db_path)
        if full_rep:
            email_sent, email_msg, _ = save_and_maybe_send_report_email(full_rep)
    return {
        "trade_date": trade_date,
        "session": "evening",
        "thermometer_score": thermo["score"],
        "day_trade_count": len(day_trade_picks),
        "swing_count": len(swing_picks),
        "mode": actual_mode,
        "validation_status": val.get("status", ""),
        "validation_score": val.get("trust_score", 0),
        "email_sent": email_sent,
        "email_status": email_msg,
    }


def run_midnight_report(
    trade_date: Optional[str] = None,
    mode: str = "demo",
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Run the 00:00 Midnight Bedtime Report (US mid-session + night futures check)."""
    init_db(db_path)
    conn = get_connection(db_path)
    if not trade_date:
        row = conn.execute(
            "SELECT MAX(trade_date) AS d FROM daily_reports WHERE session = 'evening'"
        ).fetchone()
        trade_date = row["d"] if row and row["d"] else None
    conn.close()

    if not trade_date:
        ev_res = run_evening_report(mode=mode, db_path=db_path)
        trade_date = ev_res["trade_date"]

    actual_mode = mode
    live_note = ""
    if mode == "live":
        ok, live_note = try_fetch_live_global_session(trade_date, db_path=db_path)
        if not ok:
            actual_mode = "demo_fallback"

    conn = get_connection(db_path)
    ev_row = conn.execute(
        "SELECT * FROM daily_reports WHERE trade_date = ? AND session = 'evening'",
        (trade_date,),
    ).fetchone()
    glob_row = conn.execute(
        "SELECT * FROM global_night_session WHERE trade_date = ?",
        (trade_date,),
    ).fetchone()
    if not glob_row:
        glob_row = conn.execute(
            "SELECT * FROM global_night_session ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
    conn.close()

    if not ev_row:
        raise RuntimeError(f"找不到 {trade_date} 的 20:00 晚報，請先產出晚報")

    evening_thermo = json.loads(ev_row["thermometer_json"])
    dt_picks = json.loads(ev_row["day_trade_picks_json"])
    sw_picks = json.loads(ev_row["swing_picks_json"])

    global_raw = dict(glob_row) if glob_row else {
        "sp500_pct": 0.14, "nasdaq_pct": 0.14, "sox_pct": 0.67,
        "tsm_adr_pct": 0.59, "tx_night_pct": 0.23, "usdtwd": 32.11,
        "overnight_news_sentiment": 55.0,
        "summary": "美股開盤中段走勢平穩，台指期夜盤小幅整理，睡前暫維持原計畫。",
        "headlines_json": "[]",
    }
    global_raw["headlines"] = json.loads(global_raw.get("headlines_json", "[]"))
    global_analysis = analyze_global_night(global_raw)
    midnight_thermo = calibrate_morning_thermometer(evening_thermo, global_raw)

    cal_dt = calibrate_picks_for_morning(dt_picks, global_analysis, midnight_thermo)
    cal_sw = calibrate_picks_for_morning(sw_picks, global_analysis, midnight_thermo)
    for item in cal_dt + cal_sw:
        item["morning_note"] = item["morning_note"].replace("盤前", "睡前快訊")

    delta_str = f"{midnight_thermo['morning_delta']:+.1f}°"
    summary = (
        f"【00:00 睡前報】美股中段快訊｜"
        f"S&P500 {global_analysis['sp500_pct']:+.2f}%、費半 {global_analysis['sox_pct']:+.2f}%、"
        f"台積電 ADR {global_analysis['tsm_adr_pct']:+.2f}%、台指期夜盤 {global_analysis['tx_night_pct']:+.2f}%。"
        f"睡前修正溫度計：{evening_thermo['score']:.1f}° → {midnight_thermo['score']:.1f}°（{delta_str}），06:00 早報將做最終定案。"
    )
    if live_note:
        summary += f" [{live_note}]"

    ev_news_intel_json = ev_row["news_intel_json"] if "news_intel_json" in ev_row.keys() and ev_row["news_intel_json"] else "{}"
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_reports (
            trade_date, session, generated_at, data_mode, thermometer_json,
            market_summary, global_context_json, day_trade_picks_json,
            swing_picks_json, risk_guidance, news_intel_json
        ) VALUES (?, 'midnight', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade_date, now_str, actual_mode,
            json.dumps(midnight_thermo, ensure_ascii=False),
            summary,
            json.dumps(global_analysis, ensure_ascii=False),
            json.dumps(cal_dt, ensure_ascii=False),
            json.dumps(cal_sw, ensure_ascii=False),
            midnight_thermo["guidance"],
            ev_news_intel_json,
        ),
    )
    conn.commit()
    conn.close()
    val = _attach_validation(trade_date, "midnight", send_alert_on_fail=(mode == "live"), db_path=db_path)
    email_sent, email_msg = False, ""
    if val.get("blocked"):
        email_msg = "🚨 資料驗證師已攔截異常報表（已自動退件，不發佈、不寄送錯誤報告）"
    elif mode == "live":
        full_rep = get_report(trade_date, session="midnight", db_path=db_path)
        if full_rep:
            email_sent, email_msg, _ = save_and_maybe_send_report_email(full_rep)
    return {
        "trade_date": trade_date,
        "session": "midnight",
        "evening_score": evening_thermo["score"],
        "midnight_score": midnight_thermo["score"],
        "delta": morning_delta if False else midnight_thermo["morning_delta"],
        "mode": actual_mode,
        "validation_status": val.get("status", ""),
        "validation_score": val.get("trust_score", 0),
        "email_sent": email_sent,
        "email_status": email_msg,
    }


def run_morning_report(
    trade_date: Optional[str] = None,
    mode: str = "demo",
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    """Run the 06:00 Morning Pre-Market Calibration Report pipeline."""
    init_db(db_path)
    conn = get_connection(db_path)
    if not trade_date:
        row = conn.execute(
            "SELECT MAX(trade_date) AS d FROM daily_reports WHERE session = 'evening'"
        ).fetchone()
        trade_date = row["d"] if row and row["d"] else None
    conn.close()

    if not trade_date:
        ev_res = run_evening_report(mode=mode, db_path=db_path)
        trade_date = ev_res["trade_date"]

    actual_mode = mode
    live_note = ""
    if mode == "live":
        ok, live_note = try_fetch_live_global_session(trade_date, db_path=db_path)
        if not ok:
            actual_mode = "demo_fallback"

    conn = get_connection(db_path)
    ev_row = conn.execute(
        "SELECT * FROM daily_reports WHERE trade_date = ? AND session = 'evening'",
        (trade_date,),
    ).fetchone()
    glob_row = conn.execute(
        "SELECT * FROM global_night_session WHERE trade_date = ?",
        (trade_date,),
    ).fetchone()
    if not glob_row:
        glob_row = conn.execute(
            "SELECT * FROM global_night_session ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
    conn.close()

    if not ev_row:
        raise RuntimeError(f"找不到 {trade_date} 的 20:00 晚報，請先產出晚報")

    evening_thermo = json.loads(ev_row["thermometer_json"])
    dt_picks = json.loads(ev_row["day_trade_picks_json"])
    sw_picks = json.loads(ev_row["swing_picks_json"])

    global_raw = dict(glob_row) if glob_row else {
        "sp500_pct": 0.45,
        "nasdaq_pct": 0.72,
        "sox_pct": 1.15,
        "tsm_adr_pct": 1.32,
        "tx_night_pct": 0.64,
        "usdtwd": 32.08,
        "overnight_news_sentiment": 62.0,
        "summary": "美股科技與費半收紅，台指期夜盤溫和上揚，早盤偏多看待但留意開高不盲追。",
        "headlines_json": "[]",
    }
    global_raw["headlines"] = json.loads(global_raw.get("headlines_json", "[]"))
    global_analysis = analyze_global_night(global_raw)
    morning_thermo = calibrate_morning_thermometer(evening_thermo, global_raw)

    cal_dt = calibrate_picks_for_morning(dt_picks, global_analysis, morning_thermo)
    cal_sw = calibrate_picks_for_morning(sw_picks, global_analysis, morning_thermo)

    delta_str = f"{morning_thermo['morning_delta']:+.1f}°"
    summary = (
        f"【06:00 早報校準】{global_analysis['label']}｜"
        f"S&P500 {global_analysis['sp500_pct']:+.2f}%、費半 {global_analysis['sox_pct']:+.2f}%、"
        f"台積電 ADR {global_analysis['tsm_adr_pct']:+.2f}%、台指期夜盤 {global_analysis['tx_night_pct']:+.2f}%。"
        f"盤前修正溫度計：{evening_thermo['score']:.1f}° → {morning_thermo['score']:.1f}°（{delta_str}）。"
    )
    if live_note:
        summary += f" [{live_note}]"

    ev_news_intel_json = ev_row["news_intel_json"] if "news_intel_json" in ev_row.keys() and ev_row["news_intel_json"] else "{}"
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO daily_reports (
            trade_date, session, generated_at, data_mode, thermometer_json,
            market_summary, global_context_json, day_trade_picks_json,
            swing_picks_json, risk_guidance, news_intel_json
        ) VALUES (?, 'morning', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade_date,
            now_str,
            actual_mode,
            json.dumps(morning_thermo, ensure_ascii=False),
            summary,
            json.dumps(global_analysis, ensure_ascii=False),
            json.dumps(cal_dt, ensure_ascii=False),
            json.dumps(cal_sw, ensure_ascii=False),
            morning_thermo["guidance"],
            ev_news_intel_json,
        ),
    )
    conn.commit()
    conn.close()
    val = _attach_validation(trade_date, "morning", send_alert_on_fail=(mode == "live"), db_path=db_path)
    email_sent, email_msg = False, ""
    if val.get("blocked"):
        email_msg = "🚨 資料驗證師已攔截異常報表（已自動退件，不發佈、不寄送錯誤報告）"
    elif mode == "live":
        full_rep = get_report(trade_date, session="morning", db_path=db_path)
        if full_rep:
            email_sent, email_msg, _ = save_and_maybe_send_report_email(full_rep)
    return {
        "trade_date": trade_date,
        "session": "morning",
        "evening_score": evening_thermo["score"],
        "morning_score": morning_thermo["score"],
        "delta": morning_thermo["morning_delta"],
        "mode": actual_mode,
        "validation_status": val.get("status", ""),
        "validation_score": val.get("trust_score", 0),
        "email_sent": email_sent,
        "email_status": email_msg,
    }


def bootstrap_system(mode: str = "live", db_path: Path = DB_PATH) -> Dict[str, Any]:
    """Initialize DB, sync live (or fallback demo) market history, build recent 7 days of reports, forward audit & backtest."""
    init_db(db_path)
    actual_mode = mode
    sync_msg = ""

    if mode == "live":
        from .data_sources import sync_live_market_data
        ok, sync_msg, _ = sync_live_market_data(db_path=db_path, clear_existing=True)
        if not ok:
            actual_mode = "demo_fallback"
            seed_demo_market_data(days=120, db_path=db_path)
    else:
        seed_demo_market_data(days=120, db_path=db_path)

    conn = get_connection(db_path)
    all_dates = [
        r["trade_date"]
        for r in conn.execute("SELECT trade_date FROM market_daily ORDER BY trade_date ASC").fetchall()
    ]
    conn.close()

    start_d = all_dates[0]
    end_d = all_dates[-1]
    recent_dates = all_dates[-7:]

    for d in recent_dates:
        # Use already-synced DB rows without re-fetching every historical day
        run_evening_report(trade_date=d, mode="demo", db_path=db_path)
        run_midnight_report(trade_date=d, mode="demo", db_path=db_path)
        run_morning_report(trade_date=d, mode="demo", db_path=db_path)

    # Mark data_mode accurately in daily_reports
    conn = get_connection(db_path)
    conn.execute("UPDATE daily_reports SET data_mode = ?", (actual_mode,))
    conn.commit()
    conn.close()

    bt = run_historical_backtest(lookback_days=70, db_path=db_path)
    return {
        "mode": actual_mode,
        "message": sync_msg or "已使用離線模擬資料初始化",
        "date_range": f"{start_d} ~ {end_d}",
        "reports_generated": len(recent_dates) * 2,
        "latest_date": end_d,
        "backtest_win_rate": bt.get("metrics", {}).get("win_rate_pct", 0.0),
    }
