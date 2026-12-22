"""Phase 3 safety layer for OpenAlgo/Ouroboros strategies (T3.1, T3.3, T3.4, T3.5).

Provides:
- T3.1 OrderIdempotencyStore: SQLite-backed atomic unique order-intent guard
- T3.3 AggregateRMS: multi-account daily loss + symbol/total position cap + kill switch
- T3.4 DualFeedGuard: primary -> secondary quote failover watchdog (fail-closed, never crashes)
- T3.5 reconcile_eod_orderbook: broker orderbook vs expected intents + optional Telegram alert
- load_portfolio_lab_data: real JSONL log loader for /ouroboros Portfolio & Quant Lab (no fake samples)
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from services.ouroboros_execution_guard import (
    SkipFilterTracker,
    reconcile_startup_positions,
)
from services.ouroboros_ops_digest import send_telegram_alert


def default_safety_db_path() -> Path:
    env_p = os.getenv("OUROBOROS_SAFETY_DB", "").strip()
    if env_p:
        return Path(env_p)
    return Path("db") / "ouroboros_safety.db"


def default_trade_log_dir() -> Path:
    env_p = os.getenv("OUROBOROS_TRADE_LOG_DIR", "").strip()
    if env_p:
        return Path(env_p)
    return Path("db") / "ouroboros_logs"


def make_intent_key(
    *,
    strategy: str,
    symbol: str,
    exchange: str,
    action: str,
    qty: int,
    trading_date: str,
    tag: str = "",
) -> str:
    """Create a deterministic SHA-256 idempotency key for a single order intent."""
    payload = "|".join(
        [
            str(trading_date).strip(),
            str(strategy).strip().lower(),
            str(exchange).strip().upper(),
            str(symbol).strip().upper(),
            str(action).strip().upper(),
            str(int(qty)),
            str(tag).strip(),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


class OrderIdempotencyStore:
    """T3.1: Atomic SQLite-backed order-intent deduplicator (survives restarts)."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_safety_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS order_intents (
                    intent_key TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    order_id TEXT,
                    detail TEXT,
                    metadata_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def claim_intent(
        self,
        intent_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically claim an intent key. Returns (True, row) once, (False, existing) on duplicate."""
        key = str(intent_key).strip()
        if not key:
            raise ValueError("intent_key must be non-empty")
        now = datetime.now(timezone.utc).isoformat()
        meta_json = json.dumps(metadata or {}, sort_keys=True)
        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO order_intents (intent_key, status, order_id, detail, metadata_json, created_at, updated_at)
                    VALUES (?, 'claimed', NULL, '', ?, ?, ?)
                    """,
                    (key, meta_json, now, now),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM order_intents WHERE intent_key = ?", (key,)
                ).fetchone()
                return True, dict(row)
            except sqlite3.IntegrityError:
                existing = conn.execute(
                    "SELECT * FROM order_intents WHERE intent_key = ?", (key,)
                ).fetchone()
                return False, dict(existing) if existing else {"intent_key": key, "status": "duplicate"}

    def record_result(
        self,
        intent_key: str,
        status: str,
        *,
        order_id: str | None = None,
        detail: str = "",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE order_intents
                SET status = ?, order_id = COALESCE(?, order_id), detail = ?, updated_at = ?
                WHERE intent_key = ?
                """,
                (str(status), order_id, str(detail), now, str(intent_key).strip()),
            )
            conn.commit()

    def get_intent(self, intent_key: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM order_intents WHERE intent_key = ?",
                (str(intent_key).strip(),),
            ).fetchone()
            return dict(row) if row else None

    def count_intents(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM order_intents").fetchone()
            return int(row["cnt"]) if row else 0


@dataclass
class AggregateRMS:
    """T3.3: Combined multi-account daily loss limit, position caps, and kill switch."""

    global_daily_loss_limit_rs: float
    per_account_daily_loss_limit_rs: float | None = None
    max_qty_by_symbol: dict[str, int] = field(default_factory=dict)
    max_total_qty: int | None = None
    daily_pnl_by_account: dict[str, float] = field(default_factory=dict)
    net_qty_by_symbol: dict[str, int] = field(default_factory=dict)
    kill_switch_active: bool = False
    kill_reason: str = ""
    blocked_accounts: set[str] = field(default_factory=set)

    def _global_pnl(self) -> float:
        return round(sum(self.daily_pnl_by_account.values()), 2)

    def update_pnl(self, account: str, daily_pnl_rs: float) -> dict[str, Any]:
        acct = str(account).strip()
        pnl = float(daily_pnl_rs)
        self.daily_pnl_by_account[acct] = pnl

        if (
            self.per_account_daily_loss_limit_rs is not None
            and pnl <= -abs(float(self.per_account_daily_loss_limit_rs))
        ):
            self.blocked_accounts.add(acct)

        global_pnl = self._global_pnl()
        if global_pnl <= -abs(float(self.global_daily_loss_limit_rs)):
            self.kill_switch_active = True
            self.kill_reason = (
                f"global_daily_loss_breached:{global_pnl:.2f}<={-abs(float(self.global_daily_loss_limit_rs)):.2f}"
            )
        return self.status()

    def record_fill(self, symbol: str, action: str, qty: int) -> None:
        sym = str(symbol).strip().upper()
        signed = int(qty) if str(action).strip().upper() == "BUY" else -int(qty)
        self.net_qty_by_symbol[sym] = self.net_qty_by_symbol.get(sym, 0) + signed

    def check_order(
        self,
        *,
        account: str,
        symbol: str,
        action: str,
        qty: int,
    ) -> tuple[bool, str]:
        """Pre-trade risk check. Returns (True, 'ok') or (False, reason)."""
        acct = str(account).strip()
        sym = str(symbol).strip().upper()
        side = str(action).strip().upper()
        q = int(qty)

        if q <= 0 or side not in ("BUY", "SELL"):
            return False, "invalid_order_params"
        if self.kill_switch_active:
            return False, f"kill_switch_active:{self.kill_reason}"
        if acct in self.blocked_accounts:
            return False, f"account_daily_loss_breached:{acct}"

        signed = q if side == "BUY" else -q
        cur_sym = int(self.net_qty_by_symbol.get(sym, 0))
        proj_sym = cur_sym + signed

        # Allow risk-reducing orders even near caps
        if abs(proj_sym) <= abs(cur_sym):
            return True, "ok_risk_reducing"

        sym_cap = self.max_qty_by_symbol.get(sym)
        if sym_cap is not None and abs(proj_sym) > int(sym_cap):
            return False, f"symbol_qty_cap_exceeded:{sym}:{abs(proj_sym)}>{int(sym_cap)}"

        if self.max_total_qty is not None:
            proj_total = sum(
                abs(proj_sym if s == sym else v)
                for s, v in {**self.net_qty_by_symbol, sym: proj_sym}.items()
            )
            if proj_total > int(self.max_total_qty):
                return False, f"max_total_qty_exceeded:{proj_total}>{int(self.max_total_qty)}"

        return True, "ok"

    def reset_kill_switch(self, reason: str = "manual_reset") -> dict[str, Any]:
        self.kill_switch_active = False
        self.kill_reason = f"reset:{reason}"
        self.blocked_accounts.clear()
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "kill_switch_active": self.kill_switch_active,
            "kill_reason": self.kill_reason,
            "blocked_accounts": sorted(self.blocked_accounts),
            "global_daily_pnl_rs": self._global_pnl(),
            "global_daily_loss_limit_rs": -abs(float(self.global_daily_loss_limit_rs)),
            "per_account_daily_pnl_rs": {k: round(v, 2) for k, v in sorted(self.daily_pnl_by_account.items())},
            "net_qty_by_symbol": dict(sorted(self.net_qty_by_symbol.items())),
        }


def _validate_feed_quote(quote: Any, *, max_staleness_sec: float, now_ts: float) -> tuple[bool, str]:
    if not isinstance(quote, dict):
        return False, "invalid_quote_type"
    ltp = float(quote.get("ltp") or 0.0)
    if ltp <= 0:
        return False, "non_positive_ltp"
    ts = quote.get("timestamp")
    if ts is not None:
        age = now_ts - float(ts)
        if age > float(max_staleness_sec):
            return False, f"stale_quote:{age:.1f}s>{max_staleness_sec:.1f}s"
    return True, "ok"


def check_dual_datafeed(
    primary_fn: Callable[[], dict[str, Any]],
    secondary_fn: Callable[[], dict[str, Any]] | None = None,
    *,
    max_staleness_sec: float = 15.0,
    now_fn: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """T3.4: Read primary feed, fail over cleanly to secondary, or halt without crashing."""
    now_ts = float(now_fn())
    primary_err = ""
    try:
        q1 = primary_fn()
        ok1, reason1 = _validate_feed_quote(q1, max_staleness_sec=max_staleness_sec, now_ts=now_ts)
        if ok1:
            return {"status": "OK_PRIMARY", "source": "primary", "halt": False, "quote": q1, "warnings": []}
        primary_err = f"primary:{reason1}"
    except Exception as exc:
        primary_err = f"primary_exception:{exc}"

    if secondary_fn is not None:
        try:
            q2 = secondary_fn()
            ok2, reason2 = _validate_feed_quote(q2, max_staleness_sec=max_staleness_sec, now_ts=now_ts)
            if ok2:
                return {
                    "status": "DEGRADED_SECONDARY",
                    "source": "secondary",
                    "halt": False,
                    "quote": q2,
                    "warnings": [primary_err],
                }
            sec_err = f"secondary:{reason2}"
        except Exception as exc:
            sec_err = f"secondary_exception:{exc}"
        return {
            "status": "HALT_NO_FEED",
            "source": None,
            "halt": True,
            "quote": None,
            "warnings": [primary_err, sec_err],
        }

    return {
        "status": "HALT_NO_FEED",
        "source": None,
        "halt": True,
        "quote": None,
        "warnings": [primary_err, "no_secondary_configured"],
    }


def reconcile_eod_orderbook(
    client: Any,
    expected_orders: list[dict[str, Any]],
    *,
    expected_net_qty: dict[str, int] | None = None,
    notify_telegram: bool = False,
) -> dict[str, Any]:
    """T3.5: Compare broker orderbook (and optional positionbook) against expected system state."""
    resp = client.orderbook()
    rows = (resp or {}).get("data") or [] if isinstance(resp, dict) else []

    broker_by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        oid = str(row.get("orderid") or row.get("order_id") or "").strip()
        if oid:
            broker_by_id[oid] = row

    expected_ids = set()
    missing_at_broker: list[dict[str, Any]] = []
    qty_mismatches: list[dict[str, Any]] = []

    for exp in expected_orders:
        oid = str(exp.get("orderid") or exp.get("order_id") or "").strip()
        exp_qty = int(float(exp.get("quantity") or exp.get("qty") or 0))
        if not oid:
            missing_at_broker.append({**exp, "reason": "missing_order_id"})
            continue
        expected_ids.add(oid)
        act = broker_by_id.get(oid)
        if act is None:
            missing_at_broker.append({"order_id": oid, "symbol": exp.get("symbol"), "expected_qty": exp_qty})
            continue
        act_qty = int(float(act.get("quantity") or act.get("qty") or 0))
        if act_qty != exp_qty:
            qty_mismatches.append({"order_id": oid, "symbol": exp.get("symbol"), "expected_qty": exp_qty, "actual_qty": act_qty})

    unexpected_at_broker = [
        {
            "order_id": oid,
            "symbol": row.get("symbol"),
            "action": row.get("action"),
            "quantity": int(float(row.get("quantity") or row.get("qty") or 0)),
        }
        for oid, row in sorted(broker_by_id.items())
        if oid not in expected_ids
    ]

    pos_check = None
    if expected_net_qty is not None:
        pos_check = reconcile_startup_positions(client, expected_net_qty)

    clean = (
        len(missing_at_broker) == 0
        and len(unexpected_at_broker) == 0
        and len(qty_mismatches) == 0
        and (pos_check is None or bool(pos_check.get("clean")))
    )
    status = "CLEAN" if clean else "MISMATCH"
    summary = (
        f"[EOD Reconcile {status}] expected={len(expected_orders)} broker={len(broker_by_id)} "
        f"missing={len(missing_at_broker)} unexpected={len(unexpected_at_broker)} qty_diff={len(qty_mismatches)}"
    )
    if pos_check is not None and not pos_check["clean"]:
        summary += f" pos_mismatches={len(pos_check['mismatches'])}"

    tg = send_telegram_alert(summary) if notify_telegram else {"sent": False, "reason": "skipped"}
    return {
        "status": status,
        "clean": clean,
        "missing_at_broker": missing_at_broker,
        "unexpected_at_broker": unexpected_at_broker,
        "qty_mismatches": qty_mismatches,
        "position_check": pos_check,
        "summary": summary,
        "telegram": tg,
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def load_portfolio_lab_data(
    log_dir: str | Path | None = None,
    *,
    trading_date: str | None = None,
) -> dict[str, Any]:
    """Load real strategy PnL & skip-filter JSONL logs for /ouroboros (zero fake data)."""
    base = Path(log_dir) if log_dir else default_trade_log_dir()
    skip_path = base / "skip_events.jsonl"
    pnl_path = base / "strategy_pnl.jsonl"

    tracker = SkipFilterTracker(skip_path)
    skip_report = tracker.daily_report(str(trading_date)) if trading_date else tracker.historical_stats()
    has_skip = (skip_report.get("taken_trades", 0) + skip_report.get("skipped_trades", 0)) > 0

    pnl_by_strategy: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    pnl_rows = _read_jsonl(pnl_path)
    source = "empty"

    if pnl_rows:
        source = "strategy_pnl_jsonl"
        for row in pnl_rows:
            strat = str(row.get("strategy") or "").strip()
            tdate = str(row.get("trading_date") or "").strip()
            if not strat or not tdate:
                continue
            pnl_by_strategy[strat][tdate] += float(row.get("net_pnl_rs") or 0.0)
    elif skip_path.exists():
        for row in _read_jsonl(skip_path):
            if row.get("kind") != "taken":
                continue
            strat = str(row.get("strategy") or "").strip()
            tdate = str(row.get("trading_date") or "").strip()
            if not strat or not tdate:
                continue
            pnl_by_strategy[strat][tdate] += float(row.get("net_pnl_rs") or 0.0)
        if pnl_by_strategy:
            source = "skip_events_taken"

    combined_by_date: dict[str, float] = defaultdict(float)
    clean_by_strategy: dict[str, dict[str, float]] = {}
    for strat, dates_map in sorted(pnl_by_strategy.items()):
        clean_dates = {d: round(v, 2) for d, v in sorted(dates_map.items())}
        clean_by_strategy[strat] = clean_dates
        for d, v in clean_dates.items():
            combined_by_date[d] += v

    combined_clean = {d: round(v, 2) for d, v in sorted(combined_by_date.items())}
    has_pnl = len(clean_by_strategy) > 0

    return {
        "has_data": has_pnl or has_skip,
        "has_pnl": has_pnl,
        "has_skip": has_skip,
        "source": source,
        "log_dir": str(base),
        "skip_log_path": str(skip_path),
        "pnl_log_path": str(pnl_path),
        "daily_pnl_by_strategy": clean_by_strategy,
        "combined_daily_pnls": combined_clean,
        "skip_report": skip_report if has_skip else None,
    }
