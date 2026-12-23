"""Phase 4 Paper Trading Pipeline for OpenAlgo/Ouroboros (T4.1 - T4.4).

Provides:
- T4.1 LiveCandleAggregator: builds 1-minute OHLCV candles from live WebSocket ticks
- T4.2 dispatch_paper_signal: routes Ouroboros signals STRICTLY in Analyzer/Sandbox mode
       (hard fail-closed gate if analyzer mode is not confirmed ON) + T3.1 idempotency + T3.3 RMS
- T4.3 PaperRunLedger: persistent daily paper-run reconciliation ledger for the 5-day gate
- T4.4 check_session_expiry_ist: detects missing/revoked sessions or IST midnight rollover
       without ever exposing or logging secret tokens
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from services.ouroboros_ops_digest import send_telegram_alert
from services.ouroboros_safety import (
    AggregateRMS,
    OrderIdempotencyStore,
    make_intent_key,
)

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class _OpenBar:
    symbol: str
    bucket_epoch: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    ticks: int = 1
    oi: float | None = None

    def to_dict(self) -> dict[str, Any]:
        ts_ist = datetime.fromtimestamp(self.bucket_epoch, tz=IST).isoformat()
        return {
            "symbol": self.symbol,
            "bucket_epoch": self.bucket_epoch,
            "timestamp_ist": ts_ist,
            "open": round(self.open, 4),
            "high": round(self.high, 4),
            "low": round(self.low, 4),
            "close": round(self.close, 4),
            "volume": round(self.volume, 4),
            "oi": self.oi,
            "ticks": self.ticks,
        }


class LiveCandleAggregator:
    """T4.1: Thread-safe 1-minute (or N-second) OHLCV bar builder from streaming ticks."""

    def __init__(self, interval_sec: int = 60) -> None:
        if interval_sec <= 0:
            raise ValueError("interval_sec must be positive")
        self.interval_sec = int(interval_sec)
        self._lock = threading.Lock()
        self._open: dict[str, _OpenBar] = {}
        self.completed: list[dict[str, Any]] = []

    def ingest_tick(
        self,
        *,
        symbol: str,
        price: float,
        ts_epoch: float,
        volume: float = 0.0,
        oi: float | None = None,
    ) -> dict[str, Any] | None:
        """Ingest one tick. Returns a closed bar dict when the minute rolls over, else None."""
        p = float(price)
        if p <= 0:
            return None
        sym = str(symbol).strip().upper()
        bucket = (int(ts_epoch) // self.interval_sec) * self.interval_sec

        with self._lock:
            cur = self._open.get(sym)
            if cur is None:
                self._open[sym] = _OpenBar(
                    symbol=sym,
                    bucket_epoch=bucket,
                    open=p,
                    high=p,
                    low=p,
                    close=p,
                    volume=max(0.0, float(volume)),
                    ticks=1,
                    oi=oi,
                )
                return None

            if bucket < cur.bucket_epoch:
                # Drop late out-of-order tick from an already-closed bucket
                return None

            if bucket > cur.bucket_epoch:
                closed = cur.to_dict()
                self.completed.append(closed)
                self._open[sym] = _OpenBar(
                    symbol=sym,
                    bucket_epoch=bucket,
                    open=p,
                    high=p,
                    low=p,
                    close=p,
                    volume=max(0.0, float(volume)),
                    ticks=1,
                    oi=oi,
                )
                return closed

            cur.high = max(cur.high, p)
            cur.low = min(cur.low, p)
            cur.close = p
            cur.volume += max(0.0, float(volume))
            cur.ticks += 1
            if oi is not None:
                cur.oi = oi
            return None

    def flush(self) -> list[dict[str, Any]]:
        """Close and return all currently open bars (e.g. at market close)."""
        with self._lock:
            closed = [bar.to_dict() for _, bar in sorted(self._open.items())]
            self._open.clear()
            self.completed.extend(closed)
            return closed


def dispatch_paper_signal(
    *,
    strategy: str,
    symbol: str,
    exchange: str,
    action: str,
    qty: int,
    trading_date: str,
    account: str = "paper_sandbox",
    tag: str = "",
    analyzer_status_fn: Callable[[], bool],
    place_order_fn: Callable[[dict[str, Any]], dict[str, Any]],
    idempotency_store: OrderIdempotencyStore | None = None,
    rms: AggregateRMS | None = None,
) -> dict[str, Any]:
    """T4.2: Route one Ouroboros signal STRICTLY to Analyzer/Sandbox mode (fail-closed)."""
    side = str(action).strip().upper()
    if side not in ("BUY", "SELL") or int(qty) <= 0:
        return {"ok": False, "status": "invalid_params"}

    # Hard safety gate: NEVER send if analyzer/sandbox mode is not confirmed True
    try:
        is_analyzer = bool(analyzer_status_fn())
    except Exception as exc:
        return {"ok": False, "status": "blocked_analyzer_check_error", "reason": str(exc)}
    if not is_analyzer:
        return {"ok": False, "status": "blocked_not_analyzer", "reason": "analyzer_mode_must_be_on"}

    if rms is not None:
        allowed, rms_reason = rms.check_order(account=account, symbol=symbol, action=side, qty=int(qty))
        if not allowed:
            return {"ok": False, "status": "blocked_rms", "reason": rms_reason}

    key = make_intent_key(
        strategy=strategy,
        symbol=symbol,
        exchange=exchange,
        action=side,
        qty=int(qty),
        trading_date=trading_date,
        tag=tag,
    )
    if idempotency_store is not None:
        claimed, existing = idempotency_store.claim_intent(
            key,
            {"mode": "analyzer", "account": account, "strategy": strategy, "symbol": symbol, "action": side, "qty": int(qty)},
        )
        if not claimed:
            return {"ok": False, "status": "blocked_duplicate", "reason": f"duplicate:{existing.get('status')}", "intent_key": key}

    order_payload = {
        "strategy": strategy,
        "symbol": symbol,
        "exchange": exchange,
        "action": side,
        "quantity": int(qty),
        "mode": "analyzer",
    }
    try:
        resp = place_order_fn(order_payload)
        ok = isinstance(resp, dict) and resp.get("status") == "success"
        order_id = str(resp.get("orderid") or (resp.get("data") or {}).get("orderid") or "") or None
        if idempotency_store is not None:
            idempotency_store.record_result(key, "paper_sent" if ok else "paper_failed", order_id=order_id)
        if ok and rms is not None:
            rms.record_fill(symbol, side, int(qty))
        return {
            "ok": ok,
            "status": "paper_sent" if ok else "paper_failed",
            "order_id": order_id,
            "intent_key": key,
        }
    except Exception as exc:
        if idempotency_store is not None:
            idempotency_store.record_result(key, "paper_error", detail=f"{type(exc).__name__}:{exc}"[:160])
        return {"ok": False, "status": "paper_error", "reason": str(exc), "intent_key": key}


class PaperRunLedger:
    """T4.3: Persistent JSONL tracker for the 5-day paper-trading gate (G4)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def record_day(
        self,
        *,
        trading_date: str,
        orders_sent: int,
        mismatches: int,
        manual_fixes: int,
        net_pnl_rs: float = 0.0,
        notes: str = "",
    ) -> dict[str, Any]:
        entry = {
            "trading_date": str(trading_date),
            "orders_sent": int(orders_sent),
            "mismatches": int(mismatches),
            "manual_fixes": int(manual_fixes),
            "net_pnl_rs": round(float(net_pnl_rs), 2),
            "notes": str(notes),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return entry

    def load_days(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        by_date: dict[str, dict[str, Any]] = {}
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                if isinstance(row, dict) and row.get("trading_date"):
                    by_date[str(row["trading_date"])] = row
            except json.JSONDecodeError:
                continue
        return [by_date[d] for d in sorted(by_date)]

    def evaluate_gate(self, *, min_days: int = 5) -> dict[str, Any]:
        days = self.load_days()
        total_mismatches = sum(int(d.get("mismatches", 0)) for d in days)
        total_fixes = sum(int(d.get("manual_fixes", 0)) for d in days)
        passed = len(days) >= int(min_days) and total_mismatches == 0 and total_fixes == 0
        return {
            "status": "PASS_G4" if passed else "IN_PROGRESS",
            "passed": passed,
            "days_logged": len(days),
            "min_days_required": int(min_days),
            "total_mismatches": total_mismatches,
            "total_manual_fixes": total_fixes,
            "net_pnl_rs": round(sum(float(d.get("net_pnl_rs", 0.0)) for d in days), 2),
        }


def check_session_expiry_ist(
    *,
    broker: str,
    has_token: bool,
    is_revoked: bool = False,
    last_login_ist_date: str | None = None,
    today_ist_date: date | None = None,
    notify_telegram: bool = False,
) -> dict[str, Any]:
    """T4.4: Detect SEBI daily broker logout / IST midnight token expiry (never handles raw tokens)."""
    today = today_ist_date or datetime.now(IST).date()
    today_str = today.isoformat()

    reasons: list[str] = []
    if not has_token:
        reasons.append("token_missing")
    if is_revoked:
        reasons.append("token_revoked")
    if last_login_ist_date and str(last_login_ist_date).strip() < today_str:
        reasons.append(f"expired_midnight_rollover:{last_login_ist_date}<{today_str}")

    ok = len(reasons) == 0
    status = "OK" if ok else "ACTION_REQUIRED"
    msg = (
        f"🔐 Broker session OK ({broker}, {today_str})"
        if ok
        else f"⚠️ Broker re-login needed ({broker}, {today_str}): {', '.join(reasons)}"
    )
    tg = send_telegram_alert(msg) if (notify_telegram and not ok) else {"sent": False, "reason": "skipped"}
    return {
        "status": status,
        "valid": ok,
        "broker": broker,
        "today_ist": today_str,
        "reasons": reasons,
        "message": msg,
        "telegram": tg,
    }
