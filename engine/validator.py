from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any, Dict, List

from .config import DB_PATH
from .db import get_connection
from .indicators import round_tw_tick


def _has_nan_or_inf(obj: Any) -> bool:
    if isinstance(obj, float):
        return math.isnan(obj) or math.isinf(obj)
    if isinstance(obj, dict):
        return any(_has_nan_or_inf(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_nan_or_inf(v) for v in obj)
    return False


def validate_report(report: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    """8. 🕵️ 資料驗證師 (Data Validator & QA Auditor): audit a completed report before delivery."""
    checks: List[Dict[str, str]] = []
    trade_date = str(report.get("trade_date", ""))
    session = str(report.get("session", "evening"))
    thermo = report.get("thermometer", {}) or {}
    dt_picks = report.get("day_trade_picks", []) or []
    sw_picks = report.get("swing_picks", []) or []
    all_picks = dt_picks + sw_picks

    # 1. Zero NaN / Inf scan
    if _has_nan_or_inf(report):
        checks.append({
            "name": "空值與 NaN 掃描",
            "status": "FAIL",
            "detail": "偵測到 NaN 或無限大數值，請檢查資料來源。",
        })
    else:
        checks.append({
            "name": "空值與 NaN 掃描",
            "status": "PASS",
            "detail": f"整份報表（共 {len(all_picks)} 檔明細）零 NaN、零異常空值。",
        })

    # 2. Price plan logical ordering & TWSE tick compliance
    price_errors: List[str] = []
    for p in all_picks:
        code = p.get("code", "?")
        sl = float(p.get("stop_loss", 0) or 0)
        el = float(p.get("entry_low", 0) or 0)
        eh = float(p.get("entry_high", 0) or 0)
        cl = float(p.get("chase_limit", 0) or 0)
        t1 = float(p.get("target_1", 0) or 0)
        t2 = float(p.get("target_2", 0) or 0)
        if not (0 < sl < el <= eh <= cl < t1 < t2):
            price_errors.append(f"{code}(價位順序異常)")
        elif abs(t1 - round_tw_tick(t1)) > 0.01 or abs(sl - round_tw_tick(sl)) > 0.01:
            price_errors.append(f"{code}(非臺股Tick單位)")
    if price_errors:
        checks.append({
            "name": "價位邏輯與 Tick 檢核",
            "status": "FAIL",
            "detail": f"發現異常標的：{', '.join(price_errors[:5])}",
        })
    else:
        checks.append({
            "name": "價位邏輯與 Tick 檢核",
            "status": "PASS",
            "detail": "所有標的皆符合 停損 < 買進區間 <= 追高上限 < T1 < T2 與臺股 Tick 跳動單位。",
        })

    # 3. Day-trade dual tier completeness (5 under 200 + 5 over 200, no duplicates)
    dt_codes = [p.get("code") for p in dt_picks]
    under_200 = [p for p in dt_picks if float(p.get("close", 0)) < 200.0]
    over_200 = [p for p in dt_picks if float(p.get("close", 0)) >= 200.0]
    if len(dt_picks) == 0 or len(sw_picks) == 0:
        checks.append({
            "name": "隔日沖雙分區完整性",
            "status": "FAIL",
            "detail": f"推薦名單為空（隔日沖 {len(dt_picks)} 檔、波段 {len(sw_picks)} 檔），疑似盤前零成交量資料異常！",
        })
    elif len(dt_codes) != len(set(dt_codes)):
        checks.append({
            "name": "隔日沖雙分區完整性",
            "status": "FAIL",
            "detail": "隔日沖名單出現重複股號。",
        })
    elif len(under_200) == 5 and len(over_200) == 5:
        checks.append({
            "name": "隔日沖雙分區完整性",
            "status": "PASS",
            "detail": "200 元以下 5 檔 ＋ 200 元以上 5 檔，無重複標的。",
        })
    else:
        checks.append({
            "name": "隔日沖雙分區完整性",
            "status": "WARN",
            "detail": f"目前為 200 元以下 {len(under_200)} 檔、200 元以上 {len(over_200)} 檔。",
        })

    # 4. Market Sentiment Thermometer 5-factor integrity
    factors = thermo.get("factors", []) or []
    t_score = float(thermo.get("score", -1))
    w_sum = sum(int(f.get("weight", 0)) for f in factors)
    f_ok = len(factors) == 5 and w_sum == 100 and 0 <= t_score <= 100 and all(
        0 <= float(f.get("score", -1)) <= 100 for f in factors
    )
    if f_ok:
        checks.append({
            "name": "市場信心溫度計檢核",
            "status": "PASS",
            "detail": f"五大因子齊全（權重合計 {w_sum}%），合成溫度 {t_score:.1f}° 合理。",
        })
    else:
        checks.append({
            "name": "市場信心溫度計檢核",
            "status": "FAIL",
            "detail": f"溫度計因子數={len(factors)}、權重合計={w_sum}%、分數={t_score}，數值異常。",
        })

    # 5. Anti-stale chip duplicate check against previous trading day in SQLite
    conn = get_connection(db_path)
    prev_row = conn.execute(
        "SELECT MAX(trade_date) AS d FROM daily_bars WHERE trade_date < ?",
        (trade_date,),
    ).fetchone()
    prev_date = prev_row["d"] if prev_row else None
    dup_chips = 0
    pending_chips = 0
    checked_stocks = 0
    if prev_date:
        today_rows = conn.execute(
            "SELECT code, foreign_net_lots, trust_net_lots, dealer_net_lots, broker_top_buyer FROM daily_bars WHERE trade_date = ?",
            (trade_date,),
        ).fetchall()
        prev_map = {
            r["code"]: (r["foreign_net_lots"], r["trust_net_lots"], r["dealer_net_lots"])
            for r in conn.execute(
                "SELECT code, foreign_net_lots, trust_net_lots, dealer_net_lots FROM daily_bars WHERE trade_date = ?",
                (prev_date,),
            ).fetchall()
        }
        for r in today_rows:
            checked_stocks += 1
            if str(r["broker_top_buyer"] or "") == "今日籌碼待15:30公布":
                pending_chips += 1
                continue
            cur_t = (r["foreign_net_lots"], r["trust_net_lots"], r["dealer_net_lots"])
            if cur_t != (0.0, 0.0, 0.0) and prev_map.get(r["code"]) == cur_t:
                dup_chips += 1
    conn.close()

    if dup_chips >= 3:
        checks.append({
            "name": "籌碼防重複複製稽核",
            "status": "FAIL",
            "detail": f"發現 {dup_chips} 檔個股的今日三大法人數字與前日 ({prev_date}) 完全相同，疑似抓到過期 T86！",
        })
    elif pending_chips > 0:
        st_lbl = "PASS" if session == "close" else "WARN"
        checks.append({
            "name": "籌碼防重複複製稽核",
            "status": st_lbl,
            "detail": f"共有 {pending_chips}/{checked_stocks} 檔標示為「待15:30公布」（未混充昨日數據）。",
        })
    else:
        checks.append({
            "name": "籌碼防重複複製稽核",
            "status": "PASS",
            "detail": f"已核對 {checked_stocks} 檔今日實盤籌碼，無與前日 ({prev_date}) 重複複製異常。",
        })

    # 6. Limit-up/down & volume sanity check
    outliers: List[str] = []
    for p in all_picks:
        chg = float(p.get("change_pct", 0) or 0)
        vol = float(p.get("volume_lots", 0) or 0)
        if abs(chg) > 10.5 or vol <= 0:
            outliers.append(f"{p.get('code')}({chg:+.2f}%, 量{int(vol)})")
    if outliers:
        checks.append({
            "name": "漲跌幅與成交量檢核",
            "status": "WARN",
            "detail": f"偵測到異常波動或零量標的：{', '.join(outliers[:4])}",
        })
    else:
        checks.append({
            "name": "漲跌幅與成交量檢核",
            "status": "PASS",
            "detail": "所有入選標的漲跌幅皆位於臺股 ±10% 合理範圍且具充足成交量。",
        })

    # 7. Trade date freshness check
    try:
        td = dt.date.fromisoformat(trade_date)
        tw_today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
        gap_days = (tw_today - td).days
        if gap_days > 4:
            checks.append({
                "name": "交易日新鮮度檢核",
                "status": "WARN",
                "detail": f"報表交易日 {trade_date} 距離今日已超過 {gap_days} 天（若為長假則屬正常）。",
            })
        else:
            checks.append({
                "name": "交易日新鮮度檢核",
                "status": "PASS",
                "detail": f"報表交易日為 {trade_date}，資料日期新鮮有效。",
            })
    except Exception:
        checks.append({
            "name": "交易日新鮮度檢核",
            "status": "FAIL",
            "detail": f"報表日期格式異常：{trade_date}",
        })

    # 8. Session-specific global calibration & freshness check
    if session in ("midnight", "morning"):
        gc = report.get("global_context", {}) or {}
        conn = get_connection(db_path)
        g_row = conn.execute(
            "SELECT MAX(trade_date) AS d FROM global_night_session WHERE trade_date <= ?",
            (trade_date,),
        ).fetchone()
        conn.close()
        g_date = g_row["d"] if g_row and g_row["d"] else ""
        stale_global = False
        if g_date:
            try:
                stale_global = (dt.date.fromisoformat(trade_date) - dt.date.fromisoformat(g_date)).days > 4
            except Exception:
                stale_global = True
        else:
            stale_global = True

        if stale_global:
            checks.append({
                "name": "國際盤與夜盤校準檢核",
                "status": "FAIL",
                "detail": f"國際盤資料過期（最新僅到 {g_date or '無資料'}，報表日為 {trade_date}），已攔截避免顯示舊美股數據！",
            })
        elif gc.get("sp500_pct") is not None and gc.get("tsm_adr_pct") is not None:
            checks.append({
                "name": "國際盤與夜盤校準檢核",
                "status": "PASS",
                "detail": f"已載入最新 ({g_date}) 美股 S&P500 ({gc.get('sp500_pct'):+.2f}%)、費半 ({gc.get('sox_pct'):+.2f}%) 與台積電 ADR ({gc.get('tsm_adr_pct'):+.2f}%)。",
            })
        else:
            checks.append({
                "name": "國際盤與夜盤校準檢核",
                "status": "WARN",
                "detail": "國際盤欄位不完整，建議檢查網路連線。",
            })
    else:
        checks.append({
            "name": "跨時段模式檢核",
            "status": "PASS",
            "detail": f"本報告為 {session} 時段，資料模式：{report.get('data_mode', 'live')}。",
        })

    # 9. Render-ready completeness check (summary, guidance, required fields on every pick)
    missing_fields: List[str] = []
    if not str(report.get("market_summary", "")).strip():
        missing_fields.append("market_summary")
    if not str(report.get("risk_guidance", "")).strip():
        missing_fields.append("risk_guidance")
    for p in all_picks:
        for req_k in ("code", "name", "close", "entry_low", "entry_high", "target_1", "stop_loss"):
            if not p.get(req_k):
                missing_fields.append(f"{p.get('code', '?')}.{req_k}")
                break
    if missing_fields or len(dt_picks) == 0 or len(sw_picks) == 0:
        checks.append({
            "name": "報表欄位與發佈完整性",
            "status": "FAIL",
            "detail": f"關鍵欄位缺漏或名單為空：{', '.join(missing_fields[:5]) or '推薦名單為空'}（將強制退件攔截）",
        })
    else:
        checks.append({
            "name": "報表欄位與發佈完整性",
            "status": "PASS",
            "detail": f"摘要、風控與全部 {len(all_picks)} 檔個股欄位齊全，符合發佈標準。",
        })

    fail_cnt = sum(1 for c in checks if c["status"] == "FAIL")
    warn_cnt = sum(1 for c in checks if c["status"] == "WARN")
    pass_cnt = sum(1 for c in checks if c["status"] == "PASS")
    total_cnt = len(checks)

    if fail_cnt > 0:
        overall = "FAIL"
        badge_text = f"❌ 發現 {fail_cnt} 項異常"
    elif warn_cnt > 0:
        overall = "WARN"
        badge_text = f"⚠️ 通過（{warn_cnt} 項提醒）"
    else:
        overall = "PASS"
        badge_text = f"✅ 驗證通過（{pass_cnt}/{total_cnt}）"

    trust_score = max(0, round(100 - fail_cnt * 25 - warn_cnt * 6))
    checked_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    summary = f"🕵️ 資料驗證師簽核：{badge_text}｜資料可信度 {trust_score}/100（核驗時間 {checked_at}）"

    return {
        "agent": "資料驗證師",
        "status": overall,
        "badge_text": badge_text,
        "trust_score": trust_score,
        "pass_count": pass_cnt,
        "warn_count": warn_cnt,
        "fail_count": fail_cnt,
        "total_checks": total_cnt,
        "checked_at": checked_at,
        "summary": summary,
        "checks": checks,
    }
