#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.db import get_connection
from engine.pipeline import bootstrap_system


def main() -> None:
    res = bootstrap_system(mode="live")
    conn = get_connection()
    sample = conn.execute(
        """
        SELECT b.code, s.name, b.trade_date, b.close, b.volume_lots, b.foreign_net_lots, b.trust_net_lots
        FROM daily_bars b
        JOIN stocks s ON s.code = b.code
        WHERE b.trade_date = (SELECT MAX(trade_date) FROM daily_bars)
          AND b.code IN ('2330', '2317', '2454', '2382')
        ORDER BY b.code
        """
    ).fetchall()
    conn.close()
    res["sample_live_prices"] = [dict(r) for r in sample]
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
