from __future__ import annotations

import argparse
import datetime as dt
import json
import mimetypes
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

from engine.agents import build_price_plan, evaluate_stock_full, generate_stock_advice
from engine.backtester import run_historical_backtest
from engine.data_sources import fetch_and_cache_single_stock, sync_live_market_data
from engine.config import (
    DB_PATH,
    DEFAULT_ANALYST_WEIGHTS,
    DEFAULT_STRATEGY_PARAMS,
    DEFAULT_THERMOMETER_WEIGHTS,
    PROJECT_ROOT,
)
from engine.db import (
    get_config_value,
    get_connection,
    get_report,
    init_db,
    list_report_dates,
    set_config_value,
)
from engine.indicators import compute_bar_indicators
from engine.pipeline import bootstrap_system, run_close_report, run_evening_report, run_midnight_report, run_morning_report

WEB_DIR = PROJECT_ROOT / "web"

_SYNC_LOCK = threading.Lock()
_SYNC_STATE: Dict[str, Any] = {
    "running": False,
    "last_sync_ts": 0.0,
    "last_sync_at": "",
    "last_message": "",
    "version": 0,
}


def _needs_auto_sync() -> bool:
    """Return True if >15 min since last sync OR past 15:35 TST while today's chips are still pending."""
    now = time.time()
    if now - float(_SYNC_STATE["last_sync_ts"]) > 900:
        return True
    tw_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    if tw_now.weekday() < 5 and (tw_now.hour > 15 or (tw_now.hour == 15 and tw_now.minute >= 35)):
        conn = get_connection(DB_PATH)
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM daily_bars WHERE trade_date = ? AND broker_top_buyer = '今日籌碼待15:30公布'",
            (tw_now.date().isoformat(),),
        ).fetchone()
        conn.close()
        if row and row["c"] > 0:
            return True
    return False


def _run_background_sync(force: bool = False) -> Dict[str, Any]:
    with _SYNC_LOCK:
        if _SYNC_STATE["running"]:
            return {"started": False, "running": True, "message": "背景正在同步最新行情中..."}
        if not force and not _needs_auto_sync():
            return {"started": False, "running": False, "message": "資料已是最新", "version": _SYNC_STATE["version"]}
        _SYNC_STATE["running"] = True

    def _worker() -> None:
        try:
            ok, msg, latest = sync_live_market_data(db_path=DB_PATH, clear_existing=False)
            if ok and latest:
                tw_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
                tw_mins = tw_now.hour * 60 + tw_now.minute
                if tw_mins >= 21 * 60:
                    run_evening_report(trade_date=latest, mode="demo", db_path=DB_PATH)
                    sess = "evening"
                elif tw_mins >= 13 * 60 + 30:
                    run_close_report(trade_date=latest, mode="demo", db_path=DB_PATH)
                    sess = "close"
                elif tw_mins < 6 * 60:
                    run_midnight_report(trade_date=latest, mode="demo", db_path=DB_PATH)
                    sess = "midnight"
                else:
                    # 06:00-13:29: keep morning calibration report, never overwrite with empty close
                    run_morning_report(trade_date=latest, mode="demo", db_path=DB_PATH)
                    sess = "morning"
                conn = get_connection(DB_PATH)
                conn.execute(
                    "UPDATE daily_reports SET data_mode = 'live' WHERE trade_date = ? AND session = ?",
                    (latest, sess),
                )
                conn.commit()
                conn.close()
                # Also silently refresh docs/ and push to GitHub Pages
                try:
                    import subprocess
                    subprocess.run(["/usr/bin/python3", str(PROJECT_ROOT / "export_static.py")], cwd=str(PROJECT_ROOT), check=False)
                    subprocess.run(["git", "add", "data/tw_stock_team.db", "docs/"], cwd=str(PROJECT_ROOT), check=False)
                    diff_rc = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(PROJECT_ROOT)).returncode
                    if diff_rc != 0:
                        subprocess.run(["git", "commit", "-m", f"chore: live web sync ({latest})"], cwd=str(PROJECT_ROOT), check=False)
                        subprocess.run(["/usr/bin/python3", str(PROJECT_ROOT / "push_to_github.py")], cwd=str(PROJECT_ROOT), check=False)
                except Exception:
                    pass
            with _SYNC_LOCK:
                _SYNC_STATE["last_sync_ts"] = time.time()
                _SYNC_STATE["last_sync_at"] = dt.datetime.now().strftime("%H:%M:%S")
                _SYNC_STATE["last_message"] = msg
                _SYNC_STATE["version"] += 1
        except Exception as exc:
            with _SYNC_LOCK:
                _SYNC_STATE["last_message"] = f"同步失敗：{exc}"
        finally:
            with _SYNC_LOCK:
                _SYNC_STATE["running"] = False

    threading.Thread(target=_worker, daemon=True).start()
    return {"started": True, "running": True, "message": "已開始在背景抓取最新臺股行情與籌碼..."}


def _ensure_bootstrapped() -> None:
    init_db(DB_PATH)
    dates = list_report_dates(DB_PATH)
    if not dates:
        bootstrap_system(mode="demo", db_path=DB_PATH)


def _get_overview_payload(trade_date: str | None, session: str) -> Dict[str, Any]:
    report = get_report(trade_date, session=session, db_path=DB_PATH)
    if not report and session in ("close", "morning", "midnight"):
        report = get_report(trade_date, session="evening", db_path=DB_PATH)
    if not report:
        return {"error": "尚無報告資料"}

    conn = get_connection(DB_PATH)
    trend_rows = conn.execute(
        """
        SELECT trade_date, taiex_close, taiex_change_pct, turnover_billion,
               thermometer_score, thermometer_zone
        FROM market_daily
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 30
        """,
        (report["trade_date"],),
    ).fetchall()
    glob_row = conn.execute(
        "SELECT * FROM global_night_session WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
        (report["trade_date"],),
    ).fetchone()
    conn.close()

    trend = [dict(r) for r in reversed(trend_rows)]
    global_latest = dict(glob_row) if glob_row else {}
    if "headlines_json" in global_latest:
        global_latest["headlines"] = json.loads(global_latest["headlines_json"])

    return {
        "report": report,
        "thermometer_trend": trend,
        "global_latest": global_latest,
        "config": {
            "thermometer_weights": get_config_value("thermometer_weights", DEFAULT_THERMOMETER_WEIGHTS),
            "analyst_weights": get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS),
            "strategy_params": get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS),
        },
    }


def _list_stocks_payload() -> Dict[str, Any]:
    conn = get_connection(DB_PATH)
    rows = conn.execute("SELECT code, name, sector FROM stocks ORDER BY code ASC").fetchall()
    conn.close()
    return {"stocks": [dict(r) for r in rows]}


def _get_rankings_payload(trade_date: str | None = None) -> Dict[str, Any]:
    """Return full evaluated rankings across all tracked stocks for dimension switching."""
    conn = get_connection(DB_PATH)
    if not trade_date:
        r = conn.execute("SELECT MAX(trade_date) AS d FROM daily_bars").fetchone()
        trade_date = r["d"] if r and r["d"] else None
    stocks = [dict(r) for r in conn.execute("SELECT * FROM stocks ORDER BY code ASC").fetchall()]
    bars_map: Dict[str, list] = {}
    for s in stocks:
        rows = conn.execute(
            "SELECT * FROM daily_bars WHERE code = ? AND trade_date <= ? ORDER BY trade_date ASC",
            (s["code"], trade_date),
        ).fetchall()
        bars_map[s["code"]] = [dict(r) for r in rows[-60:]]
    conn.close()

    analyst_w = get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS)
    thermo_w = get_config_value("thermometer_weights", DEFAULT_THERMOMETER_WEIGHTS)
    params = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS)

    items = []
    for s in stocks:
        bars = bars_map.get(s["code"], [])
        if len(bars) < 10:
            continue
        ev = evaluate_stock_full(s, bars, analyst_weights=analyst_w, thermo_weights=thermo_w)
        plan = build_price_plan(ev, "day_trade", {"score": 60, "chase_limit_delta": 0.0}, params=params)
        items.append(plan)

    items.sort(key=lambda x: x["total_score"], reverse=True)
    return {"trade_date": trade_date, "items": items}


def _get_stock_payload(query: str, trade_date: str | None) -> Dict[str, Any]:
    q_clean = query.strip()
    conn = get_connection(DB_PATH)
    stock = conn.execute(
        "SELECT * FROM stocks WHERE code = ? OR name = ? OR name LIKE ? LIMIT 1",
        (q_clean, q_clean, f"%{q_clean}%"),
    ).fetchone()
    conn.close()

    if not stock:
        # If numeric stock code (e.g. 2357, 0050, 3037), attempt live on-demand fetch
        if re.match(r"^[0-9A-Za-z]{4,6}$", q_clean):
            ok, msg = fetch_and_cache_single_stock(q_clean, db_path=DB_PATH)
            if ok:
                conn = get_connection(DB_PATH)
                stock = conn.execute("SELECT * FROM stocks WHERE code = ?", (q_clean,)).fetchone()
                conn.close()
            else:
                return {"error": f"資料庫尚無「{q_clean}」，且即時抓取失敗（{msg}）。目前支援直接查詢 32 檔熱門股，或在連網本機環境查詢任意臺股代號。"}
        else:
            return {"error": f"找不到標的「{q_clean}」，請輸入正確的臺股代號（如 2317、2330）或中文股名（如 鴻海、長榮）。"}

    code = stock["code"]
    conn = get_connection(DB_PATH)
    if trade_date:
        rows = conn.execute(
            "SELECT * FROM daily_bars WHERE code = ? AND trade_date <= ? ORDER BY trade_date ASC",
            (code, trade_date),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM daily_bars WHERE code = ? ORDER BY trade_date ASC",
            (code,),
        ).fetchall()
    conn.close()

    bars = [dict(r) for r in rows[-60:]]
    if not bars:
        return {"error": f"標的 {code} 尚無 K 線資料"}

    ind = compute_bar_indicators(bars)
    analyst_w = get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS)
    thermo_w = get_config_value("thermometer_weights", DEFAULT_THERMOMETER_WEIGHTS)
    params = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS)
    ev = evaluate_stock_full(dict(stock), bars, analyst_weights=analyst_w, thermo_weights=thermo_w)
    plan_dt = build_price_plan(ev, "day_trade", {"score": 60, "chase_limit_delta": 0.0}, params=params)
    plan_sw = build_price_plan(ev, "swing", {"score": 60, "chase_limit_delta": 0.0}, params=params)
    advice = generate_stock_advice(ev, plan_dt, plan_sw)

    enriched_bars = []
    for idx, b in enumerate(bars):
        enriched_bars.append(
            {
                "date": b["trade_date"],
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume_lots": b["volume_lots"],
                "foreign_net_lots": b["foreign_net_lots"],
                "trust_net_lots": b["trust_net_lots"],
                "dealer_net_lots": b["dealer_net_lots"],
                "margin_change_lots": b["margin_change_lots"],
                "chip_pending": str(b.get("broker_top_buyer", "")) == "今日籌碼待15:30公布",
                "ma5": ind["ma5"][idx],
                "ma10": ind["ma10"][idx],
                "ma20": ind["ma20"][idx],
                "rsi14": ind["rsi14"][idx],
            }
        )

    return {
        "stock": dict(stock),
        "evaluation": ev,
        "advice": advice,
        "day_trade_plan": plan_dt,
        "swing_plan": plan_sw,
        "bars": enriched_bars,
    }


def _get_backtest_payload() -> Dict[str, Any]:
    conn = get_connection(DB_PATH)
    run = conn.execute("SELECT * FROM backtest_runs ORDER BY id DESC LIMIT 1").fetchone()
    audits = conn.execute(
        "SELECT * FROM forward_audit ORDER BY eval_date DESC, code ASC LIMIT 40"
    ).fetchall()
    proposals = conn.execute(
        "SELECT * FROM optimization_proposals ORDER BY id DESC LIMIT 10"
    ).fetchall()
    conn.close()

    run_data = None
    if run:
        run_data = {
            "id": run["id"],
            "run_at": run["run_at"],
            "strategy_name": run["strategy_name"],
            "lookback_days": run["lookback_days"],
            "metrics": json.loads(run["metrics_json"]),
            "equity_curve": json.loads(run["equity_curve_json"]),
            "temp_band_stats": json.loads(run["temp_band_stats_json"]),
            "trades_sample": json.loads(run["trades_sample_json"]),
        }

    prop_list = []
    for p in proposals:
        prop_list.append(
            {
                "id": p["id"],
                "created_at": p["created_at"],
                "title": p["title"],
                "rationale": p["rationale"],
                "proposed_changes": json.loads(p["proposed_changes_json"]),
                "expected_impact": p["expected_impact"],
                "status": p["status"],
            }
        )

    return {
        "latest_run": run_data,
        "forward_audit": [dict(a) for a in audits],
        "proposals": prop_list,
        "active_config": {
            "analyst_weights": get_config_value("analyst_weights", DEFAULT_ANALYST_WEIGHTS),
            "strategy_params": get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS),
        },
    }


def _apply_proposal(proposal_id: int) -> Dict[str, Any]:
    conn = get_connection(DB_PATH)
    row = conn.execute(
        "SELECT * FROM optimization_proposals WHERE id = ?", (proposal_id,)
    ).fetchone()
    if not row:
        conn.close()
        return {"error": "找不到該優化提案"}

    changes = json.loads(row["proposed_changes_json"])
    if "analyst_weights" in changes:
        set_config_value("analyst_weights", changes["analyst_weights"])
    if "strategy_params_patch" in changes:
        cur_p = get_config_value("strategy_params", DEFAULT_STRATEGY_PARAMS)
        cur_p.update(changes["strategy_params_patch"])
        set_config_value("strategy_params", cur_p)

    conn.execute(
        "UPDATE optimization_proposals SET status = 'APPLIED' WHERE id = ?",
        (proposal_id,),
    )
    conn.commit()
    conn.close()

    bt = run_historical_backtest(lookback_days=70, db_path=DB_PATH)
    return {"ok": True, "proposal_id": proposal_id, "new_metrics": bt.get("metrics", {})}


class DashboardHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/sync-status":
            self._send_json(dict(_SYNC_STATE))
            return

        if path == "/api/dates":
            self._send_json({"dates": list_report_dates(DB_PATH)})
            return

        if path == "/api/overview":
            date_arg = qs.get("date", [None])[0]
            session = qs.get("session", ["evening"])[0]
            self._send_json(_get_overview_payload(date_arg, session))
            return

        if path == "/api/stocks":
            self._send_json(_list_stocks_payload())
            return

        if path == "/api/rankings":
            date_arg = qs.get("date", [None])[0]
            self._send_json(_get_rankings_payload(date_arg))
            return

        if path == "/api/diagnose":
            q_arg = qs.get("q", [""])[0]
            date_arg = qs.get("date", [None])[0]
            self._send_json(_get_stock_payload(q_arg, date_arg))
            return

        m_stock = re.match(r"^/api/stock/([^/]+)$", path)
        if m_stock:
            from urllib.parse import unquote
            code = unquote(m_stock.group(1))
            date_arg = qs.get("date", [None])[0]
            self._send_json(_get_stock_payload(code, date_arg))
            return

        if path == "/api/backtest":
            self._send_json(_get_backtest_payload())
            return

        # Static file serving from web/
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        file_path = (WEB_DIR / rel).resolve()
        if not str(file_path).startswith(str(WEB_DIR.resolve())) or not file_path.is_file():
            self.send_error(404, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(file_path))
        content = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()

        if path == "/api/sync-live":
            force = bool(body.get("force", False))
            self._send_json(_run_background_sync(force=force))
            return

        if path == "/api/run/close":
            mode = body.get("mode", "demo")
            date_arg = body.get("date")
            res = run_close_report(trade_date=date_arg, mode=mode, db_path=DB_PATH)
            self._send_json({"ok": True, "result": res})
            return

        if path == "/api/run/evening":
            mode = body.get("mode", "demo")
            date_arg = body.get("date")
            res = run_evening_report(trade_date=date_arg, mode=mode, db_path=DB_PATH)
            self._send_json({"ok": True, "result": res})
            return

        if path == "/api/run/midnight":
            mode = body.get("mode", "demo")
            date_arg = body.get("date")
            res = run_midnight_report(trade_date=date_arg, mode=mode, db_path=DB_PATH)
            self._send_json({"ok": True, "result": res})
            return

        if path == "/api/run/morning":
            mode = body.get("mode", "demo")
            date_arg = body.get("date")
            res = run_morning_report(trade_date=date_arg, mode=mode, db_path=DB_PATH)
            self._send_json({"ok": True, "result": res})
            return

        if path == "/api/run/backtest":
            days = int(body.get("days", 70))
            res = run_historical_backtest(lookback_days=days, db_path=DB_PATH)
            self._send_json({"ok": True, "result": res})
            return

        m_prop = re.match(r"^/api/proposals/(\d+)/apply$", path)
        if m_prop:
            res = _apply_proposal(int(m_prop.group(1)))
            self._send_json(res)
            return

        self.send_error(404, "API Not Found")

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser(description="臺股 AI 投資團隊網頁伺服器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    _ensure_bootstrapped()
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"🚀 臺股 AI 投資團隊儀表板已啟動：http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止伺服器。")


if __name__ == "__main__":
    main()
