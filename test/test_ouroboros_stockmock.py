"""Unit tests for upgraded StockMock/AlgoTest-grade 1m options backtester."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from services.ouroboros_stockmock import simulate_session

IST = timezone(timedelta(hours=5, minutes=30))


def _make_session(strike_paths: dict[tuple[float, str], list[float]]) -> pd.DataFrame:
    rows = []
    base = datetime(2026, 12, 1, 9, 20, tzinfo=IST)
    n = max(len(v) for v in strike_paths.values())
    for i in range(n):
        ts_ms = int((base + timedelta(minutes=i)).timestamp() * 1000)
        for (strike, opt_type), path in strike_paths.items():
            px = path[min(i, len(path) - 1)]
            rows.append(
                {
                    "trading_date": "2026-12-01",
                    "ts_epoch_ms": ts_ms,
                    "strike": float(strike),
                    "option_type": opt_type,
                    "open": px,
                    "high": px,
                    "low": px,
                    "close": px,
                }
            )
    return pd.DataFrame(rows)


def test_straddle_sl_and_move_to_cost():
    df = _make_session({(25000, "CE"): [100, 130, 140, 135], (25000, "PE"): [100, 80, 105, 90]})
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
    assert res["gross_pnl_rs"] == -1875.0
    assert res["net_pnl_rs"] == -1955.0


def test_combined_portfolio_sl_exits_all_legs():
    df = _make_session({(25000, "CE"): [100, 140, 150], (25000, "PE"): [100, 140, 150]})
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


def test_strike_rounding_and_closest_premium():
    # ATM is near 25050, but rounding to 500 snaps ATM to 25000!
    df = _make_session(
        {
            (25050, "CE"): [100, 95, 90],
            (25050, "PE"): [100, 95, 90],
            (25000, "CE"): [135, 130, 125],
            (25000, "PE"): [70, 65, 60],
            (25500, "CE"): [42, 38, 35],
            (24500, "PE"): [40, 36, 32],
        }
    )
    res = simulate_session(
        day_df=df,
        trading_date="2026-12-01",
        expiry_date="2026-12-01",
        legs_cfg=[
            {"action": "SELL", "option_type": "CE", "strike_mode": "closest_premium", "target_premium": 40, "lots": 1, "sl_pct": 50},
            {"action": "SELL", "option_type": "PE", "strike_mode": "closest_premium", "target_premium": 40, "lots": 1, "sl_pct": 50},
        ],
        entry_time="09:20",
        exit_time="15:15",
        step=50.0,
        strike_round_to=500.0,
        lot_size=75,
        slippage_pct=0.0,
        charges_per_leg_rs=0.0,
    )
    assert res is not None
    assert res["atm"] == 25000.0
    strikes = {l["option_type"]: l["strike"] for l in res["legs"]}
    assert strikes["CE"] == 25500.0
    assert strikes["PE"] == 24500.0


def test_reentry_asap_triggers_second_leg():
    df = _make_session({(25000, "CE"): [100, 130, 110, 90], (25000, "PE"): [100, 95, 90, 85]})
    res = simulate_session(
        day_df=df,
        trading_date="2026-12-01",
        expiry_date="2026-12-01",
        legs_cfg=[
            {"action": "SELL", "option_type": "CE", "strike_offset": 0, "lots": 1, "sl_pct": 25},
        ],
        entry_time="09:20",
        exit_time="15:15",
        step=50.0,
        lot_size=75,
        reentry_mode="RE_ASAP",
        max_reentries=1,
        slippage_pct=0.0,
        charges_per_leg_rs=0.0,
    )
    assert res is not None
    assert len(res["legs"]) == 2
    assert res["legs"][0]["reason"] == "SL"
    assert res["legs"][1]["reason"] == "RE_TIME"


def test_wait_and_trade_skips_when_not_triggered():
    # Option only falls; UP 15% trigger (115) never hits -> session skipped
    df = _make_session({(25000, "CE"): [100, 98, 95, 92], (25000, "PE"): [100, 98, 95, 92]})
    res = simulate_session(
        day_df=df,
        trading_date="2026-12-01",
        expiry_date="2026-12-01",
        legs_cfg=[{"action": "SELL", "option_type": "CE", "strike_offset": 0, "lots": 1, "sl_pct": 25}],
        entry_time="09:20",
        exit_time="15:15",
        step=50.0,
        lot_size=75,
        wt_pct=15.0,
        wt_dir="UP",
        slippage_pct=0.0,
        charges_per_leg_rs=0.0,
    )
    assert res is None
