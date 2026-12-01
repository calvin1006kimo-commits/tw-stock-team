#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.db import get_report
from engine.mailer import save_and_maybe_send_report_email


def main() -> None:
    session = sys.argv[1] if len(sys.argv) > 1 else "evening"
    rep = get_report(None, session=session)
    if not rep:
        print(f"找不到 {session} 報告")
        raise SystemExit(1)
    ok, msg, path = save_and_maybe_send_report_email(rep)
    print(f"OK={ok} | {msg} | {path}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
