#!/bin/bash
set -euo pipefail

SESSION="${1:-evening}"
PROJECT_DIR="/Users/calvinsu/.gemini/antigravity/scratch/tw-stock-team"
cd "$PROJECT_DIR"

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] === Start scheduled session: $SESSION ==="

/usr/bin/python3 -m engine.cli "run-$SESSION" --mode live

if [ "$SESSION" = "evening" ]; then
  /usr/bin/python3 -m engine.cli backtest --days 70
fi

/usr/bin/python3 export_static.py

git add data/tw_stock_team.db docs/
if ! git diff --cached --quiet; then
  git commit -m "chore: auto update $SESSION report ($(date '+%Y-%m-%d %H:%M'))"
  /usr/bin/python3 push_to_github.py
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] === Completed session: $SESSION ==="
