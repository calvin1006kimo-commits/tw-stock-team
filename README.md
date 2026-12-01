# 臺股 AI 投資團隊｜戰情儀表板

結合 **7 位專責分析師 Agent**、**0–100 市場信心溫度計**、**20:00 晚報 / 06:00 早報雙時段校準** 與 **回歸測試實驗室** 的本機臺股投研系統。

## 核心功能
- **🌡️ 市場信心溫度計（0–100）**：以 **成交量（20%）＋ 法人連買賣（25%）＋ 融資變化（15%）＋ 新聞風向（20%）＋ RSI（20%）** 合成人氣溫度，並於 06:00 早報結合美股／台指期夜盤進行隔夜修正，直接驅動風控檔數與追高上限。
- **⚡ 隔日沖名單 & 📈 推薦買進名單**：每檔標的皆提供符合臺股跳動單位（Tick）的 **建議買進區間、追高上限、賣出目標 T1/T2、停損價、風險報酬比** 與早報紅黃綠燈號。
- **📊 個股深度報告**：互動式臺股紅漲綠跌 K 線圖（含 5/10/20MA、T1 目標線、停損線）與籌碼／線圖／價量／消息四大分析師論點。
- **🧪 回歸測試員（Backtester）**：內建臺股真實交易成本（手續費 0.1425% × 6 折、當沖證交稅 0.15%、單邊滑價 0.2%），提供歷史權益曲線、各溫度區間勝率、每日實盤對帳表與 CIO 參數優化核准流程。

## 快速啟動
```bash
cd /Users/calvinsu/.gemini/antigravity/scratch/tw-stock-team
chmod +x start.sh schedules/install_schedule.sh
./start.sh
```
啟動後在瀏覽器開啟 `http://127.0.0.1:8765`。

## 常用 CLI 指令
```bash
# 初始化資料庫、近 7 日晚報／早報與回歸測試
python3 -m engine.cli init --mode demo

# 手動執行 20:00 晚報（live 模式會連線抓取 TWSE OpenAPI，無網路自動退回本機模式）
python3 -m engine.cli run-evening --mode live

# 手動執行 06:00 早報校準（live 模式會抓取美股／費半／TSM ADR 與財經 RSS）
python3 -m engine.cli run-morning --mode live

# 執行歷史回歸測試
python3 -m engine.cli backtest --days 70
```

## 啟用每日 20:00 / 00:00 / 06:00 自動排程（macOS 本機）
```bash
./schedules/install_schedule.sh
```

## 免費部署至 GitHub Pages ＋ GitHub Actions（\$0 永久免費、電腦關機照跑）
1. 在 GitHub 建立一個新 Repository（例如 `tw-stock-team`；若想保密可使用 Private Repo，免費帳號建議用 Public Repo 開啟免費 GitHub Pages）。
2. 將本專案推上 GitHub（`.env` 已在 `.gitignore` 中，**絕不會**被推上去）：
   ```bash
   cd /Users/calvinsu/.gemini/antigravity/scratch/tw-stock-team
   git init && git add . && git commit -m "init: Taiwan stock AI team"
   git branch -M main
   git remote add origin https://github.com/<你的帳號>/tw-stock-team.git
   git push -u origin main
   ```
3. 到 GitHub Repo 的 **Settings → Secrets and variables → Actions** 新增 3 個 Secrets（供雲端自動寄信）：
   - `GMAIL_SMTP_USER`：`your_email@gmail.com`
   - `GMAIL_SMTP_APP_PASSWORD`：你的 16 碼 Google 應用程式密碼
   - `REPORT_EMAIL_TO`：`your_email@gmail.com`
4. 到 **Settings → Pages**：
   - Source 選 **Deploy from a branch**
   - Branch 選 **`main`**、資料夾選 **`/docs`** → 按 **Save**。
5. 約 1 分鐘後即可用 `https://<你的帳號>.github.io/tw-stock-team/` 在手機與電腦隨時瀏覽！GitHub Actions 會自動在 **20:00（晚報）、00:00（睡前報）、06:00（早報）** 更新網站並寄信給你。

