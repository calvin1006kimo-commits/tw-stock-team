#!/usr/bin/env python3
"""Safely sync local commits with GitHub main using GITHUB_SYNC_TOKEN from .env."""
from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _load_token() -> str:
    env_file = ROOT / ".env"
    if not env_file.is_file():
        raise RuntimeError("找不到 .env 檔案")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("GITHUB_SYNC_TOKEN="):
            return s.split("=", 1)[1].strip()
    raise RuntimeError(".env 中尚未設定 GITHUB_SYNC_TOKEN")


def main() -> None:
    token = _load_token()
    basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("utf-8")
    auth_arg = f"http.extraHeader=AUTHORIZATION: basic {basic}"

    subprocess.run(["git", "-C", str(ROOT), "-c", auth_arg, "fetch", "origin", "main"], check=True)
    # Rebase cleanly on origin/main (prefer our local changes on conflict)
    res = subprocess.run(
        ["git", "-C", str(ROOT), "rebase", "-X", "theirs", "origin/main"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        subprocess.run(["git", "-C", str(ROOT), "rebase", "--abort"], stderr=subprocess.DEVNULL)
        subprocess.run(
            ["git", "-C", str(ROOT), "merge", "-X", "ours", "origin/main", "-m", "merge: sync with origin/main"],
            check=True,
        )
    subprocess.run(["git", "-C", str(ROOT), "-c", auth_arg, "push", "origin", "main"], check=True)
    print("SYNC_PUSH_OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"SYNC_ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
