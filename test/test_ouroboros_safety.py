"""Tests for Phase 3 safety layer (T3.1, T3.3, T3.4, T3.5) and real Portfolio Lab loader."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ouroboros_safety import (
    AggregateRMS,
    OrderIdempotencyStore,
    check_dual_datafeed,
    load_portfolio_lab_data,
    make_intent_key,
    reconcile_eod_orderbook,
)


def test_idempotency_store_blocks_duplicate_intent(tmp_path):
    store = OrderIdempotencyStore(tmp_path / "safety.db")
    key = make_intent_key(
        strategy="r1_skip",
        symbol="NIFTY29DEC2624000CE",
        exchange="NFO",
        action="SELL",
        qty=75,
        trading_date="2026-12-22",
        tag="entry_leg1",
    )
    ok1, row1 = store.claim_intent(key, {"leg": 1})
    ok2, row2 = store.claim_intent(key, {"leg": 1})
    assert ok1 is True
    assert row1["status"] == "claimed"
    assert ok2 is False
    assert row2["intent_key"] == key

    store.record_result(key, "filled", order_id="ORD123", detail="ok")
    saved = store.get_intent(key)
    assert saved is not None
    assert saved["status"] == "filled"
    assert saved["order_id"] == "ORD123"
    assert store.count_intents() == 1


def test_aggregate_rms_kill_switch_and_caps():
    rms = AggregateRMS(
        global_daily_loss_limit_rs=50000,
        per_account_daily_loss_limit_rs=30000,
        max_qty_by_symbol={"NIFTY": 150},
        max_total_qty=200,
    )
    ok, reason = rms.check_order(account="acc1", symbol="NIFTY", action="SELL", qty=75)
    assert ok is True and reason == "ok"
    rms.record_fill("NIFTY", "SELL", 75)

    ok_cap, reason_cap = rms.check_order(account="acc1", symbol="NIFTY", action="SELL", qty=100)
    assert ok_cap is False and "symbol_qty_cap_exceeded" in reason_cap

    # Risk-reducing BUY back should still be allowed
    ok_red, reason_red = rms.check_order(account="acc1", symbol="NIFTY", action="BUY", qty=75)
    assert ok_red is True and reason_red == "ok_risk_reducing"

    # Single-account breach blocks acc1 but not acc2
    rms.update_pnl("acc1", -31000)
    ok_a1, r_a1 = rms.check_order(account="acc1", symbol="BANKNIFTY", action="BUY", qty=30)
    ok_a2, _ = rms.check_order(account="acc2", symbol="BANKNIFTY", action="BUY", qty=30)
    assert ok_a1 is False and "account_daily_loss_breached" in r_a1
    assert ok_a2 is True

    # Global breach trips kill switch for all accounts
    rms.update_pnl("acc2", -20000)
    ok_g, r_g = rms.check_order(account="acc2", symbol="BANKNIFTY", action="BUY", qty=30)
    assert ok_g is False and "kill_switch_active" in r_g

    rms.reset_kill_switch("verified")
    ok_after, _ = rms.check_order(account="acc2", symbol="BANKNIFTY", action="BUY", qty=30)
    assert ok_after is True


def test_dual_datafeed_failover_and_halt():
    def bad_primary():
        raise RuntimeError("ws disconnect")

    def good_secondary():
        return {"ltp": 24500.5, "timestamp": 1000.0}

    def stale_secondary():
        return {"ltp": 24500.5, "timestamp": 900.0}

    r_ok = check_dual_datafeed(bad_primary, good_secondary, max_staleness_sec=15.0, now_fn=lambda: 1005.0)
    assert r_ok["status"] == "DEGRADED_SECONDARY"
    assert r_ok["halt"] is False
    assert r_ok["source"] == "secondary"

    r_halt = check_dual_datafeed(bad_primary, stale_secondary, max_staleness_sec=15.0, now_fn=lambda: 1005.0)
    assert r_halt["status"] == "HALT_NO_FEED"
    assert r_halt["halt"] is True


def test_reconcile_eod_orderbook_detects_mismatches():
    class FakeClient:
        def orderbook(self):
            return {
                "status": "success",
                "data": [
                    {"orderid": "O1", "symbol": "NIFTY", "action": "SELL", "quantity": 75},
                    {"orderid": "O_EXTRA", "symbol": "BANKNIFTY", "action": "BUY", "quantity": 30},
                ],
            }

        def positionbook(self):
            return {"status": "success", "data": [{"symbol": "NIFTY", "quantity": -75}]}

    res = reconcile_eod_orderbook(
        FakeClient(),
        expected_orders=[
            {"order_id": "O1", "symbol": "NIFTY", "quantity": 50},
            {"order_id": "O2", "symbol": "NIFTY", "quantity": 75},
        ],
        expected_net_qty={"NIFTY": -75},
        notify_telegram=False,
    )
    assert res["clean"] is False
    assert res["status"] == "MISMATCH"
    assert len(res["missing_at_broker"]) == 1
    assert len(res["unexpected_at_broker"]) == 1
    assert len(res["qty_mismatches"]) == 1
    assert res["position_check"]["clean"] is True


def test_load_portfolio_lab_data_empty_and_real(tmp_path):
    empty = load_portfolio_lab_data(tmp_path)
    assert empty["has_data"] is False
    assert empty["source"] == "empty"
    assert empty["daily_pnl_by_strategy"] == {}

    skip_log = tmp_path / "skip_events.jsonl"
    skip_log.write_text(
        "\n".join(
            [
                json.dumps({"kind": "taken", "trading_date": "2026-12-21", "strategy": "r1_skip", "symbol": "NIFTY", "net_pnl_rs": 1200, "charges_rs": 80, "orders_count": 2}),
                json.dumps({"kind": "skipped", "trading_date": "2026-12-21", "strategy": "r1_skip", "symbol": "NIFTY", "skip_reason": "wide_spread", "net_pnl_rs": -900, "charges_rs": 80, "orders_saved": 2}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    loaded = load_portfolio_lab_data(tmp_path)
    assert loaded["has_data"] is True
    assert loaded["source"] == "skip_events_taken"
    assert loaded["daily_pnl_by_strategy"] == {"r1_skip": {"2026-12-21": 1200.0}}
    assert loaded["skip_report"]["skip_pnl_saved_rs"] == 900.0
