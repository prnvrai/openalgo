"""Unit tests for Ouroboros Options Analytics (BS/IV/GEX/POP/Templates)."""
from __future__ import annotations

from services.ouroboros_options_analytics import (
    analyze_multi_leg_payoff,
    bs_greeks,
    bs_price,
    build_hedge_first_plan,
    get_gex_snapshot,
    solve_iv,
)


def test_bs_price_and_iv_roundtrip():
    spot, strike, t, r, sigma = 25000.0, 25000.0, 10 / 365.0, 0.065, 0.14
    ce = bs_price(spot, strike, t, r, sigma, "CE")
    pe = bs_price(spot, strike, t, r, sigma, "PE")
    assert ce > 0 and pe > 0
    solved_ce = solve_iv(ce, spot, strike, t, r, "CE")
    solved_pe = solve_iv(pe, spot, strike, t, r, "PE")
    assert solved_ce is not None and abs(solved_ce - sigma) < 1e-3
    assert solved_pe is not None and abs(solved_pe - sigma) < 1e-3
    g = bs_greeks(spot, strike, t, r, sigma, "CE")
    assert 0.4 < g["delta"] < 0.6
    assert g["gamma"] > 0 and g["theta"] < 0 and g["vega"] > 0


def test_iron_fly_payoff_and_pop_bounded():
    res = analyze_multi_leg_payoff(
        spot=25000.0,
        expiry_days=5.0,
        lot_size=75,
        combined_sl_rs=5000.0,
        legs=[
            {"action": "BUY", "option_type": "CE", "strike": 25300, "lots": 1, "premium": 25, "iv": 13.5},
            {"action": "BUY", "option_type": "PE", "strike": 24700, "lots": 1, "premium": 25, "iv": 14.5},
            {"action": "SELL", "option_type": "CE", "strike": 25000, "lots": 1, "premium": 120, "iv": 13.0},
            {"action": "SELL", "option_type": "PE", "strike": 25000, "lots": 1, "premium": 120, "iv": 13.2},
        ],
    )
    assert res["unlimited_loss"] is False
    assert res["unlimited_profit"] is False
    assert res["net_credit_rs"] == (120 + 120 - 25 - 25) * 75
    assert 0.0 < res["pop_pct"] < 100.0
    assert len(res["breakevens"]) == 2
    assert res["combined_sl_monitor"]["status"] == "ARMED"


def test_hedge_first_template_orders_buys_before_sells():
    plan = build_hedge_first_plan("iron_condor", spot=25465.0, step=50.0, lots=2, lot_size=75)
    assert plan["dry_run"] is True
    assert plan["atm_strike"] == 25450.0
    actions = [l["action"] for l in plan["legs"]]
    assert actions == ["BUY", "BUY", "SELL", "SELL"]
    assert all(l["qty"] == 150 for l in plan["legs"])


def test_gex_empty_lake_graceful(tmp_path):
    res = get_gex_snapshot("NIFTY", lake_root=tmp_path)
    assert res["has_data"] is False
    assert res["strikes"] == []
