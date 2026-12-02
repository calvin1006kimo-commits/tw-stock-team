#!/bin/bash
set -euo pipefail

SESSION="${1:-evening}"
PROJECT_DIR="/Users/calvinsu/.gemini/antigravity/scratch/tw-stock-team"
cd "$PROJECT_DIR"

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] === Start scheduled session: $SESSION ==="

if [ "$SESSION" = "chips" ]; then
  # 15:45 silent T86 institutional chips sync (no duplicate email, updates GitHub Pages)
  /usr/bin/python3 -c "
import sqlite3
from engine.data_sources import sync_live_market_data
from engine.pipeline import run_close_report
ok, msg, latest = sync_live_market_data(clear_existing=False)
print('CHIPS_SYNC:', ok, msg, latest)
if ok and latest:
    run_close_report(trade_date=latest, mode='demo')
    c = sqlite3.connect('data/tw_stock_team.db')
    c.execute(\"UPDATE daily_reports SET data_mode='live' WHERE trade_date=? AND session='close'\", (latest,))
    c.commit()
    c.close()
"
else
  /usr/bin/python3 -m engine.cli "run-$SESSION" --mode live
  if [ "$SESSION" = "evening" ]; then
    /usr/bin/python3 -m engine.cli backtest --days 70
  fi
fi

/usr/bin/python3 export_static.py

git add data/tw_stock_team.db docs/
if ! git diff --cached --quiet; then
  git commit -m "chore: auto update $SESSION report ($(date '+%Y-%m-%d %H:%M'))"
  /usr/bin/python3 push_to_github.py
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] === Completed session: $SESSION ==="
