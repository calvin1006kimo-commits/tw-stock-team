#!/bin/bash
set -euo pipefail

DEST="$HOME/Library/LaunchAgents"
mkdir -p "$DEST"

for name in com.twstockteam.close.plist com.twstockteam.chips.plist com.twstockteam.evening.plist com.twstockteam.midnight.plist com.twstockteam.morning.plist; do
  cp "$(dirname "$0")/$name" "$DEST/"
  launchctl unload "$DEST/$name" 2>/dev/null || true
  launchctl load "$DEST/$name"
done

echo "✅ 已啟用 macOS 五時段自動排程：14:30 收盤報、15:45 靜默籌碼更新、21:00 晚報、00:00 睡前報（週二～六）、06:00 早報！"
