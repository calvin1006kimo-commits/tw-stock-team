from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import (
    DATA_DIR,
    DB_PATH,
    DEFAULT_ANALYST_WEIGHTS,
    DEFAULT_STRATEGY_PARAMS,
    DEFAULT_THERMOMETER_WEIGHTS,
)


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    conn = get_connection(db_path)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS stocks (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            is_disposition INTEGER DEFAULT 0,
            is_attention INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS daily_bars (
            trade_date TEXT NOT NULL,
            code TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume_lots REAL NOT NULL,
            turnover_ntd REAL NOT NULL,
            foreign_net_lots REAL DEFAULT 0,
            trust_net_lots REAL DEFAULT 0,
            dealer_net_lots REAL DEFAULT 0,
            margin_change_lots REAL DEFAULT 0,
            short_change_lots REAL DEFAULT 0,
            broker_top_buyer TEXT DEFAULT '',
            broker_daytrade_ratio REAL DEFAULT 0,
            news_sentiment REAL DEFAULT 50,
            news_headline TEXT DEFAULT '',
            PRIMARY KEY (trade_date, code)
        );

        CREATE TABLE IF NOT EXISTS market_daily (
            trade_date TEXT PRIMARY KEY,
            taiex_close REAL NOT NULL,
            taiex_change_pct REAL NOT NULL,
            turnover_billion REAL NOT NULL,
            foreign_net_billion REAL NOT NULL,
            trust_net_billion REAL NOT NULL,
            dealer_net_billion REAL NOT NULL,
            margin_change_billion REAL NOT NULL,
            news_sentiment REAL NOT NULL,
            rsi14 REAL NOT NULL,
            thermometer_score REAL NOT NULL,
            thermometer_zone TEXT NOT NULL,
            thermometer_factors_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS global_night_session (
            trade_date TEXT PRIMARY KEY,
            sp500_pct REAL NOT NULL,
            nasdaq_pct REAL NOT NULL,
            sox_pct REAL NOT NULL,
            tsm_adr_pct REAL NOT NULL,
            tx_night_pct REAL NOT NULL,
            usdtwd REAL NOT NULL,
            overnight_news_sentiment REAL NOT NULL,
            summary TEXT NOT NULL,
            headlines_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_reports (
            trade_date TEXT NOT NULL,
            session TEXT NOT NULL, -- 'evening' or 'morning'
            generated_at TEXT NOT NULL,
            data_mode TEXT NOT NULL,
            thermometer_json TEXT NOT NULL,
            market_summary TEXT NOT NULL,
            global_context_json TEXT NOT NULL,
            day_trade_picks_json TEXT NOT NULL,
            swing_picks_json TEXT NOT NULL,
            risk_guidance TEXT NOT NULL,
            validation_json TEXT DEFAULT '{}',
            news_intel_json TEXT DEFAULT '{}',
            PRIMARY KEY (trade_date, session)
        );

        CREATE TABLE IF NOT EXISTS forward_audit (
            signal_date TEXT NOT NULL,
            eval_date TEXT NOT NULL,
            list_type TEXT NOT NULL, -- 'day_trade' or 'swing'
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            entry_low REAL NOT NULL,
            entry_high REAL NOT NULL,
            target_1 REAL NOT NULL,
            stop_loss REAL NOT NULL,
            actual_open REAL NOT NULL,
            actual_high REAL NOT NULL,
            actual_low REAL NOT NULL,
            actual_close REAL NOT NULL,
            triggered INTEGER NOT NULL,
            outcome TEXT NOT NULL, -- 'HIT_T1', 'STOP_LOSS', 'CLOSE_PROFIT', 'CLOSE_LOSS', 'SKIPPED_GAP'
            net_return_pct REAL NOT NULL,
            PRIMARY KEY (signal_date, list_type, code)
        );

        CREATE TABLE IF NOT EXISTS backtest_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            strategy_name TEXT NOT NULL,
            lookback_days INTEGER NOT NULL,
            metrics_json TEXT NOT NULL,
            equity_curve_json TEXT NOT NULL,
            temp_band_stats_json TEXT NOT NULL,
            trades_sample_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS optimization_proposals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            title TEXT NOT NULL,
            rationale TEXT NOT NULL,
            proposed_changes_json TEXT NOT NULL,
            expected_impact TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING' -- 'PENDING' or 'APPLIED'
        );

        CREATE TABLE IF NOT EXISTS app_config (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );
        """
    )

    # Safe migration for existing databases missing validation_json / news_intel_json
    cols = {r["name"] for r in cur.execute("PRAGMA table_info(daily_reports)").fetchall()}
    if "validation_json" not in cols:
        cur.execute("ALTER TABLE daily_reports ADD COLUMN validation_json TEXT DEFAULT '{}'")
    if "news_intel_json" not in cols:
        cur.execute("ALTER TABLE daily_reports ADD COLUMN news_intel_json TEXT DEFAULT '{}'")

    defaults = {
        "thermometer_weights": DEFAULT_THERMOMETER_WEIGHTS,
        "analyst_weights": DEFAULT_ANALYST_WEIGHTS,
        "strategy_params": DEFAULT_STRATEGY_PARAMS,
    }
    for key, val in defaults.items():
        cur.execute(
            "INSERT OR IGNORE INTO app_config (key, value_json) VALUES (?, ?)",
            (key, json.dumps(val, ensure_ascii=False)),
        )

    conn.commit()
    conn.close()


def get_config_value(key: str, default: Any = None, db_path: Path = DB_PATH) -> Any:
    conn = get_connection(db_path)
    row = conn.execute("SELECT value_json FROM app_config WHERE key = ?", (key,)).fetchone()
    conn.close()
    if not row:
        return default
    return json.loads(row["value_json"])


def set_config_value(key: str, value: Any, db_path: Path = DB_PATH) -> None:
    conn = get_connection(db_path)
    conn.execute(
        "INSERT OR REPLACE INTO app_config (key, value_json) VALUES (?, ?)",
        (key, json.dumps(value, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def list_report_dates(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    rows = conn.execute(
        """
        SELECT trade_date,
               MAX(CASE WHEN session = 'close' THEN 1 ELSE 0 END) AS has_close,
               MAX(CASE WHEN session = 'evening' THEN 1 ELSE 0 END) AS has_evening,
               MAX(CASE WHEN session = 'midnight' THEN 1 ELSE 0 END) AS has_midnight,
               MAX(CASE WHEN session = 'morning' THEN 1 ELSE 0 END) AS has_morning
        FROM daily_reports
        GROUP BY trade_date
        ORDER BY trade_date DESC
        """
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_report(trade_date: Optional[str], session: str = "evening", db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    conn = get_connection(db_path)
    if trade_date:
        row = conn.execute(
            "SELECT * FROM daily_reports WHERE trade_date = ? AND session = ?",
            (trade_date, session),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM daily_reports WHERE session = ? ORDER BY trade_date DESC LIMIT 1",
            (session,),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT * FROM daily_reports ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
    conn.close()
    if not row:
        return None
    return {
        "trade_date": row["trade_date"],
        "session": row["session"],
        "generated_at": row["generated_at"],
        "data_mode": row["data_mode"],
        "thermometer": json.loads(row["thermometer_json"]),
        "market_summary": row["market_summary"],
        "global_context": json.loads(row["global_context_json"]),
        "day_trade_picks": json.loads(row["day_trade_picks_json"]),
        "swing_picks": json.loads(row["swing_picks_json"]),
        "risk_guidance": row["risk_guidance"],
        "validation": json.loads(row["validation_json"] or "{}") if "validation_json" in row.keys() else {},
        "news_intel": json.loads(row["news_intel_json"] or "{}") if "news_intel_json" in row.keys() else {},
    }
