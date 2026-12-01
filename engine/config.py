from __future__ import annotations

from pathlib import Path
from typing import Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "tw_stock_team.db"

# Default Taiwan stock fee & tax constants
BROKER_FEE_RATE = 0.001425  # 0.1425%
BROKER_DISCOUNT = 0.6       # 6折手續費
STOCK_TAX_RATE = 0.003      # 一般賣出證交稅 0.3%
DAY_TRADE_TAX_RATE = 0.0015 # 當沖減半證交稅 0.15%
DEFAULT_SLIPPAGE = 0.002    # 單邊滑價 0.2%

# Default 5-factor weights for Market Sentiment Thermometer (0-100)
DEFAULT_THERMOMETER_WEIGHTS: Dict[str, float] = {
    "volume": 0.20,
    "institutional": 0.25,
    "margin": 0.15,
    "news": 0.20,
    "rsi": 0.20,
}

# Default 4-analyst weights (sum = 100 points)
DEFAULT_ANALYST_WEIGHTS: Dict[str, float] = {
    "chip": 0.30,
    "chart": 0.25,
    "price_volume": 0.25,
    "news": 0.20,
}

# Default screening thresholds
DEFAULT_STRATEGY_PARAMS: Dict[str, float] = {
    "min_volume_lots": 1000,       # 最低日成交量（張）
    "min_turnover_ntd": 50_000_000, # 最低日成交值（5000萬）
    "max_day_trade_picks": 5,
    "max_swing_picks": 5,
    "day_trade_min_score": 68.0,
    "swing_min_score": 66.0,
    "chase_limit_pct": 0.025,      # 隔日沖追高上限 +2.5%
    "stop_loss_pct": 0.02,         # 預設隔日沖停損 -2.0%
}

# Representative liquid TWSE/TPEx stock universe for demo/watchlist & live scanning
STOCK_UNIVERSE: List[Dict[str, object]] = [
    {"code": "2330", "name": "台積電", "sector": "半導體", "base_price": 1050.0, "vol_lots": 32000, "beta": 1.15},
    {"code": "2317", "name": "鴻海", "sector": "AI伺服器", "base_price": 212.0, "vol_lots": 68000, "beta": 1.25},
    {"code": "2454", "name": "聯發科", "sector": "IC設計", "base_price": 1310.0, "vol_lots": 8500, "beta": 1.20},
    {"code": "2382", "name": "廣達", "sector": "AI伺服器", "base_price": 308.0, "vol_lots": 26000, "beta": 1.35},
    {"code": "3231", "name": "緯創", "sector": "AI伺服器", "base_price": 116.5, "vol_lots": 45000, "beta": 1.40},
    {"code": "3017", "name": "奇鋐", "sector": "散熱", "base_price": 685.0, "vol_lots": 9200, "beta": 1.55},
    {"code": "2308", "name": "台達電", "sector": "電源/AI", "base_price": 405.0, "vol_lots": 11500, "beta": 1.05},
    {"code": "1519", "name": "華城", "sector": "重電", "base_price": 640.0, "vol_lots": 6200, "beta": 1.65},
    {"code": "2603", "name": "長榮", "sector": "航運", "base_price": 224.0, "vol_lots": 38000, "beta": 1.30},
    {"code": "2376", "name": "技嘉", "sector": "AI伺服器", "base_price": 296.0, "vol_lots": 12800, "beta": 1.45},
    {"code": "3661", "name": "世芯-KY", "sector": "ASIC", "base_price": 2480.0, "vol_lots": 3100, "beta": 1.70},
    {"code": "3324", "name": "雙鴻", "sector": "散熱", "base_price": 725.0, "vol_lots": 5800, "beta": 1.60},
    {"code": "2303", "name": "聯電", "sector": "晶圓代工", "base_price": 46.8, "vol_lots": 54000, "beta": 0.90},
    {"code": "2881", "name": "富邦金", "sector": "金融", "base_price": 92.5, "vol_lots": 29000, "beta": 0.80},
    {"code": "3443", "name": "創意", "sector": "ASIC", "base_price": 1340.0, "vol_lots": 4200, "beta": 1.55},
    {"code": "2345", "name": "智邦", "sector": "網通/CPO", "base_price": 655.0, "vol_lots": 7400, "beta": 1.40},
    {"code": "6669", "name": "緯穎", "sector": "AI伺服器", "base_price": 2180.0, "vol_lots": 2400, "beta": 1.50},
    {"code": "2408", "name": "南亞科", "sector": "記憶體", "base_price": 41.2, "vol_lots": 36000, "beta": 1.25},
    {"code": "3034", "name": "聯詠", "sector": "IC設計", "base_price": 532.0, "vol_lots": 4900, "beta": 1.05},
    {"code": "1513", "name": "中興電", "sector": "重電", "base_price": 168.0, "vol_lots": 16500, "beta": 1.35},
    # Popular liquid stocks under NT$200 for day-trading coverage
    {"code": "2609", "name": "陽明", "sector": "航運", "base_price": 75.0, "vol_lots": 48000, "beta": 1.35},
    {"code": "2615", "name": "萬海", "sector": "航運", "base_price": 92.0, "vol_lots": 26000, "beta": 1.40},
    {"code": "2618", "name": "長榮航", "sector": "航空", "base_price": 42.0, "vol_lots": 52000, "beta": 1.10},
    {"code": "2610", "name": "華航", "sector": "航空", "base_price": 25.0, "vol_lots": 45000, "beta": 1.05},
    {"code": "2356", "name": "英業達", "sector": "AI伺服器", "base_price": 52.0, "vol_lots": 38000, "beta": 1.30},
    {"code": "2324", "name": "仁寶", "sector": "AI PC", "base_price": 38.0, "vol_lots": 34000, "beta": 1.15},
    {"code": "2353", "name": "宏碁", "sector": "AI PC", "base_price": 42.0, "vol_lots": 29000, "beta": 1.15},
    {"code": "4938", "name": "和碩", "sector": "電子代工", "base_price": 98.0, "vol_lots": 16000, "beta": 1.10},
    {"code": "2344", "name": "華邦電", "sector": "記憶體", "base_price": 24.0, "vol_lots": 55000, "beta": 1.25},
    {"code": "2882", "name": "國泰金", "sector": "金融", "base_price": 70.0, "vol_lots": 32000, "beta": 0.85},
    {"code": "2891", "name": "中信金", "sector": "金融", "base_price": 38.0, "vol_lots": 58000, "beta": 0.85},
    {"code": "2301", "name": "光寶科", "sector": "電源/AI", "base_price": 110.0, "vol_lots": 18000, "beta": 1.20},
    {"code": "3708", "name": "上緯投控", "sector": "綠能/風電", "base_price": 115.0, "vol_lots": 6500, "beta": 1.35},
]

# Well-known Taiwan day-trading brokerage branches for chip analysis annotations
DAY_TRADE_BROKERS = [
    "凱基-台北",
    "富邦-建國",
    "元大-台北",
    "群益金鼎-大安",
    "美林",
    "摩根大通",
    "永豐金-敦南",
]
