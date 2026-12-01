#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -f "data/tw_stock_team.db" ]; then
  echo "📦 初始化資料庫、近 7 日晚報／早報與回歸測試..."
  python3 -m engine.cli init --mode demo
fi

echo "🚀 啟動臺股 AI 投資團隊網頁儀表板：http://127.0.0.1:8765"
python3 server.py --host 127.0.0.1 --port 8765
