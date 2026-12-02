#!/usr/bin/env python3
"""Export the SQLite dashboard & API snapshots into docs/ for GitHub Pages hosting."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
from engine.db import list_report_dates

DOCS_DIR = ROOT / "docs"
API_DIR = DOCS_DIR / "api"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def export_static_site() -> dict[str, Any]:
    if DOCS_DIR.exists():
        shutil.rmtree(DOCS_DIR)
    API_DIR.mkdir(parents=True, exist_ok=True)

    # Copy web assets into docs/
    for fname in ("index.html", "styles.css", "app.js"):
        shutil.copy2(ROOT / "web" / fname, DOCS_DIR / fname)
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # 1. Dates, stocks list, and backtest payload
    dates = list_report_dates()
    _write_json(API_DIR / "dates.json", {"dates": dates})
    stocks_payload = server._list_stocks_payload()
    _write_json(API_DIR / "stocks.json", stocks_payload)
    _write_json(API_DIR / "rankings.json", server._get_rankings_payload())
    _write_json(API_DIR / "backtest.json", server._get_backtest_payload())

    # 2. Overview snapshots for every date & session + latest shortcuts
    overview_count = 0
    for s in ("close", "evening", "midnight", "morning"):
        latest = server._get_overview_payload(None, s)
        if "error" not in latest:
            _write_json(API_DIR / f"overview_latest_{s}.json", latest)
            overview_count += 1
        for d_row in dates:
            d = d_row["trade_date"]
            ov = server._get_overview_payload(d, s)
            if "error" not in ov:
                _write_json(API_DIR / f"overview_{d}_{s}.json", ov)
                overview_count += 1

    # 3. Full stock diagnosis snapshots for all tracked stocks
    stock_count = 0
    latest_date = dates[0]["trade_date"] if dates else None
    for st in stocks_payload.get("stocks", []):
        code = st["code"]
        payload = server._get_stock_payload(code, latest_date)
        if "error" not in payload:
            _write_json(API_DIR / f"stock_{code}.json", payload)
            stock_count += 1

    return {
        "docs_dir": str(DOCS_DIR),
        "dates": len(dates),
        "overviews_exported": overview_count,
        "stocks_exported": stock_count,
    }


if __name__ == "__main__":
    res = export_static_site()
    print(json.dumps(res, ensure_ascii=False, indent=2))
