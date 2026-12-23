"""Unit tests for StockMock-like 1m options backtest engine."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from services.ouroboros_stockmock import simulate_session

IST = timezone(timedelta(hours=5, minutes=30))


def _make_synthetic_session(ce_path: list[float], pe_path: list[float]) -> pd.DataFrame:
    rows = []
    base = datetime(2026, 12, 1, 9, 20, tzinfo=IST)
    for i, (ce_px, pe_px) in enumerate(zip(ce_path, pe_path)):
        ts_ms = int((base + timedelta(minutes=i)).timestamp() * 1000)
        for opt_type, px in (("CE", ce_px), ("PE", pe_px)):
            rows.append(
                {
                    "trading_date": "2026-12-01",
                    "ts_epoch_ms": ts_ms,
                    "strike": 25000.0,
                    "option_type": opt_type,
                    "open": px,
                    "high": px,
                    "low": px,
                    "close": px,
                }
            )
    return pd.DataFrame(rows)


def test_straddle_sl_and_move_to_cost():
    # Entry at 9:20: CE=100, PE=100.
    # Minute 1: CE spikes to 130 (hits 25% SL at 125!), PE drops to 80.
    # Minute 2: PE bounces back to 105 (hits moved-to-cost SL at 100!).
    df = _make_synthetic_session([100, 130, 140, 135], [100, 80, 105, 90])
    res = simulate_session(
        day_df=df,
        trading_date="2026-12-01",
        expiry_date="2026-12-01",
        legs_cfg=[
            {"action": "SELL", "option_type": "CE", "strike_offset": 0, "lots": 1, "sl_pct": 25},
            {"action": "SELL", "option_type": "PE", "strike_offset": 0, "lots": 1, "sl_pct": 25},
        ],
        entry_time="09:20",
        exit_time="15:15",
        step=50.0,
        lot_size=75,
        move_sl_to_cost=True,
        slippage_pct=0.0,
        charges_per_leg_rs=40.0,
    )
    assert res is not None
    assert res["atm"] == 25000.0
    reasons = {l["option_type"]: l["reason"] for l in res["legs"]}
    assert reasons["CE"] == "SL"
    assert reasons["PE"] == "SL"
    # CE lost 25*75 = -1875; PE exited at cost (0); charges = 80
    assert res["gross_pnl_rs"] == -1875.0
    assert res["net_pnl_rs"] == -1955.0


def test_combined_portfolio_sl_exits_all_legs():
    df = _make_synthetic_session([100, 140, 150], [100, 140, 150])
    res = simulate_session(
        day_df=df,
        trading_date="2026-12-01",
        expiry_date="2026-12-01",
        legs_cfg=[
            {"action": "SELL", "option_type": "CE", "strike_offset": 0, "lots": 1, "sl_pct": None},
            {"action": "SELL", "option_type": "PE", "strike_offset": 0, "lots": 1, "sl_pct": None},
        ],
        entry_time="09:20",
        exit_time="15:15",
        step=50.0,
        lot_size=75,
        combined_sl_rs=3000.0,
        slippage_pct=0.0,
        charges_per_leg_rs=0.0,
    )
    assert res is not None
    assert all(l["reason"] == "PORT_SL" for l in res["legs"])
