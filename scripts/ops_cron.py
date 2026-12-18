"""CLI runner for scheduled 08:55 IST morning readiness and 15:40 IST EOD PnL-leak digests."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from services.ouroboros_ops_digest import build_eod_leak_digest, check_morning_readiness

IST = timezone(timedelta(hours=5, minutes=30))


def _ops_dir() -> Path:
    return Path(os.getenv("OUROBOROS_OPS_DIR", str(Path(__file__).resolve().parent.parent / "ops")))


def load_daily_trades(ops_dir: Path, trading_date: str) -> list[dict]:
    p = ops_dir / "trades_log.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(rec.get("trading_date", "")) == trading_date:
            out.append(rec)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenAlgo Ouroboros scheduled ops digest")
    ap.add_argument("--mode", choices=["morning", "eod"], required=True)
    ap.add_argument("--no-telegram", action="store_true")
    args = ap.parse_args()

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    ops = _ops_dir()
    notify = not args.no_telegram

    if args.mode == "morning":
        res = check_morning_readiness(client=None, notify_telegram=notify)
        print(json.dumps(res, indent=2))
        return 0

    tdate = datetime.now(IST).strftime("%Y-%m-%d")
    trades = load_daily_trades(ops, tdate)
    skip_log = ops / "skip_shadow.jsonl"
    res = build_eod_leak_digest(
        trading_date=tdate,
        trades=trades,
        skip_log_path=str(skip_log) if skip_log.exists() else None,
        notify_telegram=notify,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
