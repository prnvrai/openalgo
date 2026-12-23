"""Tests for lightweight multi-account OpenAlgo broadcaster."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ouroboros_multiacct import AccountTarget, broadcast_order_intent
from services.ouroboros_safety import AggregateRMS, OrderIdempotencyStore


def test_broadcast_dry_run_scales_multipliers_and_blocks_duplicates(tmp_path):
    store = OrderIdempotencyStore(tmp_path / "safety.db")
    rms = AggregateRMS(global_daily_loss_limit_rs=50000, max_qty_by_symbol={"NIFTY": 300})
    targets = [
        AccountTarget(name="self", base_url="http://127.0.0.1:5000", api_key="k1", multiplier=2),
        AccountTarget(name="family", base_url="http://127.0.0.1:5001", api_key="k2", multiplier=1),
        AccountTarget(name="disabled", base_url="http://127.0.0.1:5002", api_key="k3", multiplier=1, enabled=False),
    ]

    r1 = broadcast_order_intent(
        targets,
        strategy="r1_skip",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        base_qty=75,
        trading_date="2026-12-23",
        dry_run=True,
        idempotency_store=store,
        rms=rms,
    )
    assert r1["ok"] is True
    assert r1["total_targets"] == 2
    assert r1["succeeded"] == 2
    qty_map = {x["account"]: x["qty"] for x in r1["results"]}
    assert qty_map == {"self": 150, "family": 75}
    # API keys must never appear in dry-run preview payloads
    for item in r1["results"]:
        assert "apikey" not in item["payload_preview"]

    # Repeating the exact same intent must be blocked by T3.1 idempotency
    r2 = broadcast_order_intent(
        targets,
        strategy="r1_skip",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        base_qty=75,
        trading_date="2026-12-23",
        dry_run=True,
        idempotency_store=store,
        rms=rms,
    )
    assert r2["ok"] is False
    assert r2["succeeded"] == 0
    assert all(x["status"] == "blocked_duplicate" for x in r2["results"])


def test_broadcast_respects_rms_kill_switch_and_isolates_failure():
    rms = AggregateRMS(global_daily_loss_limit_rs=10000)
    rms.update_pnl("self", -12000)
    targets = [
        AccountTarget(name="self", base_url="http://127.0.0.1:5000", api_key="k1", multiplier=1),
    ]
    blocked = broadcast_order_intent(
        targets,
        strategy="s1",
        symbol="NIFTY",
        exchange="NFO",
        action="SELL",
        base_qty=75,
        trading_date="2026-12-23",
        dry_run=True,
        rms=rms,
    )
    assert blocked["ok"] is False
    assert blocked["results"][0]["status"] == "blocked_rms"

    # Partial failure isolation across accounts
    def fake_send(target, payload):
        if target.name == "bad":
            raise RuntimeError("timeout")
        return {"http_status": 200, "body": {"status": "success", "orderid": "ORD1"}}

    r = broadcast_order_intent(
        [
            AccountTarget(name="good", base_url="http://127.0.0.1:5000", api_key="k1", multiplier=1),
            AccountTarget(name="bad", base_url="http://127.0.0.1:5001", api_key="k2", multiplier=1),
        ],
        strategy="s2",
        symbol="NIFTY",
        exchange="NFO",
        action="BUY",
        base_qty=75,
        trading_date="2026-12-23",
        dry_run=False,
        sender_fn=fake_send,
    )
    assert r["ok"] is False
    assert r["succeeded"] == 1
    assert r["failed"] == 1
    by_acc = {x["account"]: x["status"] for x in r["results"]}
    assert by_acc == {"good": "sent", "bad": "error"}
