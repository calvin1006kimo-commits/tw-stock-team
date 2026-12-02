from __future__ import annotations

import argparse
import json

from .backtester import run_historical_backtest
from .pipeline import bootstrap_system, run_close_report, run_evening_report, run_midnight_report, run_morning_report


def main() -> None:
    parser = argparse.ArgumentParser(description="臺股 AI 投資團隊 CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="初始化資料庫、產出近7日報告並執行回歸測試")
    p_init.add_argument("--mode", choices=["demo", "live"], default="demo")

    p_cl = sub.add_parser("run-close", help="執行 14:00 收盤報管線")
    p_cl.add_argument("--date", default=None)
    p_cl.add_argument("--mode", choices=["demo", "live"], default="demo")

    p_ev = sub.add_parser("run-evening", help="執行 21:00 晚報管線")
    p_ev.add_argument("--date", default=None)
    p_ev.add_argument("--mode", choices=["demo", "live"], default="demo")

    p_mid = sub.add_parser("run-midnight", help="執行 00:00 睡前報管線")
    p_mid.add_argument("--date", default=None)
    p_mid.add_argument("--mode", choices=["demo", "live"], default="demo")

    p_mo = sub.add_parser("run-morning", help="執行 06:00 早報校準管線")
    p_mo.add_argument("--date", default=None)
    p_mo.add_argument("--mode", choices=["demo", "live"], default="demo")

    p_bt = sub.add_parser("backtest", help="執行回歸測試員歷史回測")
    p_bt.add_argument("--days", type=int, default=70)

    args = parser.parse_args()
    if args.command == "init":
        res = bootstrap_system(mode=args.mode)
    elif args.command == "run-close":
        res = run_close_report(trade_date=args.date, mode=args.mode)
    elif args.command == "run-evening":
        res = run_evening_report(trade_date=args.date, mode=args.mode)
    elif args.command == "run-midnight":
        res = run_midnight_report(trade_date=args.date, mode=args.mode)
    elif args.command == "run-morning":
        res = run_morning_report(trade_date=args.date, mode=args.mode)
    elif args.command == "backtest":
        res = run_historical_backtest(lookback_days=args.days)
    else:
        raise SystemExit(1)

    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
