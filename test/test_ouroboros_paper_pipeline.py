"""Tests for Phase 4 paper trading pipeline (T4.1 - T4.4)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ouroboros_paper_pipeline import (
    LiveCandleAggregator,
    PaperRunLedger,
    check_session_expiry_ist,
    dispatch_paper_signal,
)
from services.ouroboros_safety import AggregateRMS, OrderIdempotencyStore


def test_live_candle_aggregator_emits_closed_bars_and_flushes():
    agg = LiveCandleAggregator(interval_sec=60)
    assert agg.ingest_tick(symbol="NIFTY", price=24000, ts_epoch=60, volume=10) is None
    assert agg.ingest_tick(symbol="NIFTY", price=24020, ts_epoch=75, volume=5) is None
    assert agg.ingest_tick(symbol="NIFTY", price=23990, ts_epoch=90, volume=8) is None
    assert agg.ingest_tick(symbol="NIFTY", price=24010, ts_epoch=119, volume=2) is None
    # Late out-of-order tick ignored
    assert agg.ingest_tick(symbol="NIFTY", price=20000, ts_epoch=30, volume=1) is None

    closed = agg.ingest_tick(symbol="NIFTY", price=24015, ts_epoch=120, volume=3)
    assert closed is not None
    assert closed["open"] == 24000
    assert closed["high"] == 24020
    assert closed["low"] == 23990
    assert closed["close"] == 24010
    assert closed["volume"] == 25
    assert closed["ticks"] == 4

    flushed = agg.flush()
    assert len(flushed) == 1
    assert flushed[0]["close"] == 24015


def test_dispatch_paper_signal_blocks_when_not_analyzer_and_deduplicates(tmp_path):
    called = []

    def fake_order(payload):
        called.append(payload)
        return {"status": "success", "orderid": "PAPER1"}

    # Hard block when analyzer mode is OFF
    blocked = dispatch_paper_signal(
        strategy="r1_skip",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        qty=75,
        trading_date="2026-12-23",
        analyzer_status_fn=lambda: False,
        place_order_fn=fake_order,
    )
    assert blocked["ok"] is False
    assert blocked["status"] == "blocked_not_analyzer"
    assert called == []

    # Allowed when analyzer mode is ON, duplicate blocked by T3.1
    store = OrderIdempotencyStore(tmp_path / "safety.db")
    rms = AggregateRMS(global_daily_loss_limit_rs=50000)
    ok1 = dispatch_paper_signal(
        strategy="r1_skip",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        qty=75,
        trading_date="2026-12-23",
        analyzer_status_fn=lambda: True,
        place_order_fn=fake_order,
        idempotency_store=store,
        rms=rms,
    )
    ok2 = dispatch_paper_signal(
        strategy="r1_skip",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        qty=75,
        trading_date="2026-12-23",
        analyzer_status_fn=lambda: True,
        place_order_fn=fake_order,
        idempotency_store=store,
        rms=rms,
    )
    assert ok1["ok"] is True and ok1["status"] == "paper_sent"
    assert ok2["ok"] is False and ok2["status"] == "blocked_duplicate"
    assert len(called) == 1


def test_paper_run_ledger_gate_requires_5_clean_days(tmp_path):
    ledger = PaperRunLedger(tmp_path / "paper_run.jsonl")
    for d in range(1, 5):
        ledger.record_day(trading_date=f"2026-12-2{d}", orders_sent=4, mismatches=0, manual_fixes=0, net_pnl_rs=500)
    assert ledger.evaluate_gate(min_days=5)["passed"] is False

    ledger.record_day(trading_date="2026-12-25", orders_sent=4, mismatches=0, manual_fixes=0, net_pnl_rs=250)
    res = ledger.evaluate_gate(min_days=5)
    assert res["passed"] is True
    assert res["status"] == "PASS_G4"
    assert res["net_pnl_rs"] == 2250.0


def test_check_session_expiry_ist():
    ok = check_session_expiry_ist(
        broker="shoonya",
        has_token=True,
        is_revoked=False,
        last_login_ist_date="2026-12-23",
        today_ist_date=date(2026, 12, 23),
    )
    assert ok["valid"] is True and ok["status"] == "OK"

    exp = check_session_expiry_ist(
        broker="fyers",
        has_token=True,
        is_revoked=False,
        last_login_ist_date="2026-12-22",
        today_ist_date=date(2026, 12, 23),
    )
    assert exp["valid"] is False
    assert exp["status"] == "ACTION_REQUIRED"
    assert any("expired_midnight_rollover" in r for r in exp["reasons"])
