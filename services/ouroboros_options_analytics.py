"""Ouroboros Options Analytics Service.

Provides zero-external-dependency options analytics directly on top of the local
DuckDB/Parquet EOD NFO lake:
  1. Black-Scholes IV, Greeks, Net GEX by strike, Max Pain, Call/Put walls,
     ATM IV, 25-delta IV skew, and PCR.
  2. Multi-leg payoff analyzer with lognormal POP (Probability of Profit),
     breakevens, combined Greeks, and spread-level combined SL/Target monitor.
  3. Reusable multi-leg execution priority templates (always hedge-leg-first,
     dry-run planning only — never places live orders).
"""
from __future__ import annotations

import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np


def _default_lake_root() -> Path:
    return Path(os.getenv("OUROBOROS_LAKE_ROOT", r"F:\OuroborosData\lake"))


# ---------------------------------------------------------------------------
# Pure-math Black-Scholes (zero SciPy / py_vollib dependency)
# ---------------------------------------------------------------------------
SQRT_2 = math.sqrt(2.0)
SQRT_2PI = math.sqrt(2.0 * math.pi)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT_2))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / SQRT_2PI


def bs_price(spot: float, strike: float, t_years: float, r: float, sigma: float, opt_type: str) -> float:
    """European Black-Scholes theoretical option price."""
    if spot <= 0 or strike <= 0 or t_years <= 0 or sigma <= 0:
        intrinsic = max(0.0, spot - strike) if opt_type.upper() == "CE" else max(0.0, strike - spot)
        return intrinsic
    sq = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (r + 0.5 * sigma * sigma) * t_years) / (sigma * sq)
    d2 = d1 - sigma * sq
    disc = math.exp(-r * t_years)
    if opt_type.upper() == "CE":
        return spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2)
    return strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def bs_greeks(spot: float, strike: float, t_years: float, r: float, sigma: float, opt_type: str) -> dict[str, float]:
    """Return Black-Scholes Delta, Gamma, Theta (per calendar day), Vega (per 1% IV)."""
    t = max(t_years, 1.0 / (365.0 * 24.0))
    sig = max(sigma, 1e-4)
    sq = math.sqrt(t)
    d1 = (math.log(spot / strike) + (r + 0.5 * sig * sig) * t) / (sig * sq)
    d2 = d1 - sig * sq
    pdf = _norm_pdf(d1)
    disc = math.exp(-r * t)
    is_call = opt_type.upper() == "CE"

    delta = _norm_cdf(d1) if is_call else _norm_cdf(d1) - 1.0
    gamma = pdf / (spot * sig * sq)
    vega = (spot * pdf * sq) / 100.0
    if is_call:
        theta_annual = -(spot * pdf * sig) / (2.0 * sq) - r * strike * disc * _norm_cdf(d2)
    else:
        theta_annual = -(spot * pdf * sig) / (2.0 * sq) + r * strike * disc * _norm_cdf(-d2)
    return {
        "delta": delta,
        "gamma": gamma,
        "theta": theta_annual / 365.0,
        "vega": vega,
    }


def solve_iv(
    market_price: float,
    spot: float,
    strike: float,
    t_years: float,
    r: float,
    opt_type: str,
) -> float | None:
    """Solve implied volatility via bounded Newton-Raphson with bisection fallback."""
    if market_price <= 0.05 or spot <= 0 or strike <= 0 or t_years <= 0:
        return None
    is_call = opt_type.upper() == "CE"
    disc = math.exp(-r * t_years)
    intrinsic = max(0.0, spot - strike * disc) if is_call else max(0.0, strike * disc - spot)
    if market_price < intrinsic - 0.01:
        return None

    lo, hi = 0.01, 3.0
    sig = 0.20
    for _ in range(30):
        px = bs_price(spot, strike, t_years, r, sig, opt_type)
        diff = px - market_price
        if abs(diff) < 1e-4:
            return sig
        vega = bs_greeks(spot, strike, t_years, r, sig, opt_type)["vega"] * 100.0
        if vega > 1e-6:
            nxt = sig - diff / vega
            if lo < nxt < hi:
                sig = nxt
                continue
        break

    # Bisection fallback
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        px = bs_price(spot, strike, t_years, r, mid, opt_type)
        if abs(px - market_price) < 1e-4:
            return mid
        if px > market_price:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


# ---------------------------------------------------------------------------
# 1. GEX / IV Skew / Max Pain Dashboard (from local DuckDB EOD NFO lake)
# ---------------------------------------------------------------------------
def _find_latest_nfo_file(lake_root: Path) -> Path | None:
    eod_dir = lake_root / "eod" / "nfo"
    if eod_dir.exists():
        files = sorted(eod_dir.glob("*.parquet"))
        if files:
            return files[-1]
    return None


def get_gex_snapshot(
    underlying: str = "NIFTY",
    expiry_date: str | None = None,
    trading_date: str | None = None,
    risk_free_rate: float = 0.065,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Compute IV, Greeks, Net GEX by strike, Max Pain, and Walls from EOD NFO data."""
    root = lake_root or _default_lake_root()
    sym = underlying.upper().strip()
    nfo_file = _find_latest_nfo_file(root)
    if nfo_file is None:
        return {
            "has_data": False,
            "source": "DuckDB EOD NFO Lake",
            "message": f"No NFO EOD parquet files found under {root / 'eod' / 'nfo'}.",
            "strikes": [],
            "available_expiries": [],
        }

    con = duckdb.connect(database=":memory:")
    p_str = nfo_file.as_posix()

    if trading_date:
        t_date = trading_date
    else:
        row = con.execute(
            f"SELECT max(trading_date) FROM read_parquet('{p_str}') WHERE upper(symbol) = ? AND option_type IN ('CE', 'PE')",
            [sym],
        ).fetchone()
        t_date = str(row[0]) if row and row[0] else None

    if not t_date:
        return {
            "has_data": False,
            "source": "DuckDB EOD NFO Lake",
            "message": f"No option rows found for {sym} in {nfo_file.name}.",
            "strikes": [],
            "available_expiries": [],
        }

    exp_rows = con.execute(
        f"""
        SELECT DISTINCT expiry_date
        FROM read_parquet('{p_str}')
        WHERE upper(symbol) = ?
          AND trading_date = ?
          AND option_type IN ('CE', 'PE')
          AND expiry_date >= ?
        ORDER BY expiry_date ASC
        LIMIT 8
        """,
        [sym, t_date, t_date],
    ).fetchall()
    available_expiries = [str(r[0]) for r in exp_rows if r[0]]
    if not available_expiries:
        return {
            "has_data": False,
            "source": "DuckDB EOD NFO Lake",
            "message": f"No upcoming expiries for {sym} on {t_date}.",
            "strikes": [],
            "available_expiries": [],
        }

    chosen_exp = expiry_date if (expiry_date and expiry_date in available_expiries) else available_expiries[0]

    df = con.execute(
        f"""
        SELECT
            strike_price,
            option_type,
            close,
            open_interest,
            change_in_open_interest,
            underlying_price,
            lot_size,
            volume
        FROM read_parquet('{p_str}')
        WHERE upper(symbol) = ?
          AND trading_date = ?
          AND expiry_date = ?
          AND option_type IN ('CE', 'PE')
          AND strike_price > 0
        ORDER BY strike_price ASC
        """,
        [sym, t_date, chosen_exp],
    ).df()

    if df.empty:
        return {
            "has_data": False,
            "source": "DuckDB EOD NFO Lake",
            "message": f"Empty chain for {sym} {chosen_exp} on {t_date}.",
            "strikes": [],
            "available_expiries": available_expiries,
        }

    spot_vals = df["underlying_price"].dropna()
    spot_vals = spot_vals[spot_vals > 0]
    spot = float(spot_vals.iloc[0]) if not spot_vals.empty else float(df["strike_price"].median())
    lot_vals = df["lot_size"].dropna()
    lot_vals = lot_vals[lot_vals > 0]
    lot_size = int(lot_vals.iloc[0]) if not lot_vals.empty else 1

    dt_trade = datetime.strptime(t_date[:10], "%Y-%m-%d")
    dt_exp = datetime.strptime(chosen_exp[:10], "%Y-%m-%d")
    dte = max((dt_exp - dt_trade).days, 0)
    t_years = max(dte, 0.5) / 365.0

    by_strike: dict[float, dict[str, Any]] = {}
    for _, r in df.iterrows():
        k = float(r["strike_price"])
        ot = str(r["option_type"]).upper()
        close_px = float(r["close"]) if r["close"] is not None else 0.0
        oi = int(r["open_interest"]) if r["open_interest"] is not None else 0
        chg_oi = int(r["change_in_open_interest"]) if r["change_in_open_interest"] is not None else 0
        vol = int(r["volume"]) if r["volume"] is not None else 0

        entry = by_strike.setdefault(
            k,
            {
                "strike": k,
                "ce_close": 0.0,
                "pe_close": 0.0,
                "ce_oi": 0,
                "pe_oi": 0,
                "ce_chg_oi": 0,
                "pe_chg_oi": 0,
                "ce_vol": 0,
                "pe_vol": 0,
                "ce_iv": None,
                "pe_iv": None,
                "ce_delta": None,
                "pe_delta": None,
                "ce_gamma": None,
                "pe_gamma": None,
                "ce_gex_cr": 0.0,
                "pe_gex_cr": 0.0,
                "net_gex_cr": 0.0,
            },
        )
        iv = solve_iv(close_px, spot, k, t_years, risk_free_rate, ot)
        greeks = bs_greeks(spot, k, t_years, risk_free_rate, iv, ot) if iv is not None else None
        # Dealer GEX proxy (Rs Crore per 1% move): Gamma * OI * Spot^2 * 0.01 / 1e7
        # Convention: Call OI positive, Put OI negative
        gex_cr = 0.0
        if greeks is not None and oi > 0:
            raw_gex = greeks["gamma"] * oi * (spot * spot) * 0.01 / 1e7
            gex_cr = raw_gex if ot == "CE" else -raw_gex

        prefix = "ce" if ot == "CE" else "pe"
        entry[f"{prefix}_close"] = round(close_px, 2)
        entry[f"{prefix}_oi"] = oi
        entry[f"{prefix}_chg_oi"] = chg_oi
        entry[f"{prefix}_vol"] = vol
        entry[f"{prefix}_iv"] = round(iv * 100.0, 2) if iv is not None else None
        entry[f"{prefix}_delta"] = round(greeks["delta"], 3) if greeks is not None else None
        entry[f"{prefix}_gamma"] = round(greeks["gamma"], 6) if greeks is not None else None
        entry[f"{prefix}_gex_cr"] = round(gex_cr, 2)

    strikes_all = sorted(by_strike.values(), key=lambda x: x["strike"])
    for s in strikes_all:
        s["net_gex_cr"] = round(s["ce_gex_cr"] + s["pe_gex_cr"], 2)

    # Max Pain calculation across full strike list
    min_pain_val = None
    max_pain_strike = None
    for test_k in [s["strike"] for s in strikes_all]:
        pain = 0.0
        for s in strikes_all:
            k = s["strike"]
            if test_k > k:
                pain += (test_k - k) * s["ce_oi"]
            elif test_k < k:
                pain += (k - test_k) * s["pe_oi"]
        if min_pain_val is None or pain < min_pain_val:
            min_pain_val = pain
            max_pain_strike = test_k

    total_ce_oi = sum(s["ce_oi"] for s in strikes_all)
    total_pe_oi = sum(s["pe_oi"] for s in strikes_all)
    total_net_gex = round(sum(s["net_gex_cr"] for s in strikes_all), 2)
    pcr_oi = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi > 0 else None

    call_wall = max(strikes_all, key=lambda x: x["ce_oi"])["strike"] if total_ce_oi > 0 else None
    put_wall = max(strikes_all, key=lambda x: x["pe_oi"])["strike"] if total_pe_oi > 0 else None

    # ATM strike & ATM IV
    atm_row = min(strikes_all, key=lambda x: abs(x["strike"] - spot))
    atm_ivs = [v for v in (atm_row["ce_iv"], atm_row["pe_iv"]) if v is not None]
    atm_iv = round(sum(atm_ivs) / len(atm_ivs), 2) if atm_ivs else None

    # 25-delta IV skew (PE 25d IV - CE 25d IV)
    pe_25 = [s for s in strikes_all if s["pe_delta"] is not None and s["pe_iv"] is not None]
    ce_25 = [s for s in strikes_all if s["ce_delta"] is not None and s["ce_iv"] is not None]
    pe_25_iv = min(pe_25, key=lambda x: abs(x["pe_delta"] - (-0.25)))["pe_iv"] if pe_25 else None
    ce_25_iv = min(ce_25, key=lambda x: abs(x["ce_delta"] - 0.25))["ce_iv"] if ce_25 else None
    skew_25d = round(pe_25_iv - ce_25_iv, 2) if (pe_25_iv is not None and ce_25_iv is not None) else None

    # Slice to +-15 strikes around ATM for clean charting
    atm_idx = strikes_all.index(atm_row)
    lo_i = max(0, atm_idx - 15)
    hi_i = min(len(strikes_all), atm_idx + 16)
    window_strikes = strikes_all[lo_i:hi_i]

    # Gamma flip strike (sign change in cumulative net GEX near spot)
    gamma_flip = None
    for i in range(1, len(window_strikes)):
        prev_g = window_strikes[i - 1]["net_gex_cr"]
        curr_g = window_strikes[i]["net_gex_cr"]
        if (prev_g < 0 <= curr_g) or (prev_g > 0 >= curr_g):
            gamma_flip = window_strikes[i]["strike"]
            break

    return {
        "has_data": True,
        "source": f"DuckDB EOD NFO Lake ({nfo_file.name})",
        "underlying": sym,
        "trading_date": t_date[:10],
        "expiry_date": chosen_exp[:10],
        "dte": dte,
        "spot": round(spot, 2),
        "lot_size": lot_size,
        "available_expiries": available_expiries,
        "summary": {
            "atm_strike": atm_row["strike"],
            "atm_iv": atm_iv,
            "skew_25d": skew_25d,
            "pe_25d_iv": pe_25_iv,
            "ce_25d_iv": ce_25_iv,
            "pcr_oi": pcr_oi,
            "total_ce_oi": total_ce_oi,
            "total_pe_oi": total_pe_oi,
            "total_net_gex_cr": total_net_gex,
            "gamma_regime": "Positive Gamma (Pinning / Mean-Reverting)" if total_net_gex >= 0 else "Negative Gamma (Trend / Volatile)",
            "gamma_flip": gamma_flip,
            "max_pain": max_pain_strike,
            "call_wall": call_wall,
            "put_wall": put_wall,
        },
        "strikes": window_strikes,
    }


# ---------------------------------------------------------------------------
# 2. Multi-Leg POP, Payoff & Combined SL Monitor
# ---------------------------------------------------------------------------
def analyze_multi_leg_payoff(
    spot: float,
    expiry_days: float,
    legs: list[dict[str, Any]],
    risk_free_rate: float = 0.065,
    combined_sl_rs: float | None = None,
    combined_target_rs: float | None = None,
    lot_size: int = 75,
) -> dict[str, Any]:
    """Compute expiry payoff curve, breakevens, lognormal POP%, Greeks & SL guard."""
    if spot <= 0 or not legs:
        return {"error": "Provide a positive spot price and at least one leg."}

    t_years = max(float(expiry_days), 0.25) / 365.0
    parsed_legs: list[dict[str, Any]] = []
    ivs: list[float] = []

    net_delta = net_gamma = net_theta = net_vega = 0.0
    net_credit_rs = 0.0

    for leg in legs:
        action = str(leg.get("action", "SELL")).upper()
        opt_type = str(leg.get("option_type", "CE")).upper()
        strike = float(leg.get("strike", spot))
        lots = max(1, int(leg.get("lots", 1)))
        qty = lots * lot_size
        premium = float(leg.get("premium", 0.0))
        iv_pct = float(leg.get("iv", 14.0))
        sigma = max(0.02, iv_pct / 100.0)
        ivs.append(sigma)

        sign = 1.0 if action == "BUY" else -1.0
        g = bs_greeks(spot, strike, t_years, risk_free_rate, sigma, opt_type)
        net_delta += sign * g["delta"] * qty
        net_gamma += sign * g["gamma"] * qty
        net_theta += sign * g["theta"] * qty
        net_vega += sign * g["vega"] * qty
        net_credit_rs += (-sign) * premium * qty  # SELL adds credit, BUY pays debit

        parsed_legs.append(
            {
                "action": action,
                "option_type": opt_type,
                "strike": strike,
                "lots": lots,
                "qty": qty,
                "premium": round(premium, 2),
                "iv": round(iv_pct, 2),
            }
        )

    # Price grid +-20% around spot (401 points for crisp SVG & accurate breakevens)
    grid_lo = max(1.0, spot * 0.80)
    grid_hi = spot * 1.20
    prices = np.linspace(grid_lo, grid_hi, 401)
    payoff_exp = np.zeros_like(prices)

    for leg in parsed_legs:
        sign = 1.0 if leg["action"] == "BUY" else -1.0
        k = leg["strike"]
        prem = leg["premium"]
        qty = leg["qty"]
        if leg["option_type"] == "CE":
            intrinsic = np.maximum(prices - k, 0.0)
        else:
            intrinsic = np.maximum(k - prices, 0.0)
        payoff_exp += sign * (intrinsic - prem) * qty

    # Breakevens (linear interpolation across zero crossings)
    breakevens: list[float] = []
    for i in range(1, len(prices)):
        y0, y1 = payoff_exp[i - 1], payoff_exp[i]
        if (y0 <= 0 < y1) or (y0 >= 0 > y1):
            frac = abs(y0) / (abs(y0) + abs(y1)) if (abs(y0) + abs(y1)) > 0 else 0.0
            be = float(prices[i - 1] + frac * (prices[i] - prices[i - 1]))
            breakevens.append(round(be, 1))

    # Detect unlimited risk/reward via slope at far tails
    left_slope = float(payoff_exp[1] - payoff_exp[0])
    right_slope = float(payoff_exp[-1] - payoff_exp[-2])
    unlimited_loss = left_slope > 0 or right_slope < 0
    unlimited_profit = left_slope < 0 or right_slope > 0

    max_profit = None if unlimited_profit else round(float(payoff_exp.max()), 0)
    max_loss = None if unlimited_loss else round(float(payoff_exp.min()), 0)

    # Lognormal Probability of Profit (POP) across terminal price distribution
    avg_sigma = float(np.mean(ivs)) if ivs else 0.14
    mu = math.log(spot) + (risk_free_rate - 0.5 * avg_sigma * avg_sigma) * t_years
    std = avg_sigma * math.sqrt(t_years)
    # Numerical CDF integration across grid midpoints
    log_p = np.log(prices)
    z = (log_p - mu) / std
    pdf = np.exp(-0.5 * z * z) / (prices * std * SQRT_2PI)
    weights = pdf / np.sum(pdf)
    pop_pct = float(np.sum(weights[payoff_exp > 0]) * 100.0)

    # Sample ~61 curve points for light JSON payload
    idx = np.linspace(0, len(prices) - 1, 61, dtype=int)
    curve = [{"price": round(float(prices[i]), 1), "pnl": round(float(payoff_exp[i]), 0)} for i in idx]

    risk_reward = None
    if max_profit is not None and max_loss is not None and max_loss < 0:
        risk_reward = round(abs(max_loss) / max_profit, 2) if max_profit > 0 else None

    sl_ratio_vs_credit = None
    if combined_sl_rs is not None and net_credit_rs > 0:
        sl_ratio_vs_credit = round(abs(combined_sl_rs) / net_credit_rs * 100.0, 1)

    return {
        "spot": round(spot, 2),
        "expiry_days": expiry_days,
        "lot_size": lot_size,
        "net_credit_rs": round(net_credit_rs, 0),
        "max_profit_rs": max_profit,
        "max_loss_rs": max_loss,
        "unlimited_profit": unlimited_profit,
        "unlimited_loss": unlimited_loss,
        "breakevens": breakevens,
        "pop_pct": round(pop_pct, 1),
        "risk_reward": risk_reward,
        "greeks": {
            "delta": round(net_delta, 2),
            "gamma": round(net_gamma, 4),
            "theta_per_day_rs": round(net_theta, 0),
            "vega_per_1pct_rs": round(net_vega, 0),
        },
        "combined_sl_monitor": {
            "combined_sl_rs": combined_sl_rs,
            "combined_target_rs": combined_target_rs,
            "sl_pct_of_credit": sl_ratio_vs_credit,
            "status": "ARMED" if (combined_sl_rs or combined_target_rs) else "UNSET",
        },
        "legs": parsed_legs,
        "payoff_curve": curve,
    }


# ---------------------------------------------------------------------------
# 3. Reusable Multi-Leg Execution Priority Templates (Hedge-First, Dry-Run)
# ---------------------------------------------------------------------------
STRATEGY_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "iron_condor",
        "name": "Iron Condor (Hedge-First)",
        "description": "Buys far OTM CE/PE protective wings FIRST for margin relief, then sells closer OTM CE/PE.",
        "legs": [
            {"priority": 1, "role": "HEDGE", "action": "BUY", "option_type": "CE", "offset_steps": 6},
            {"priority": 1, "role": "HEDGE", "action": "BUY", "option_type": "PE", "offset_steps": -6},
            {"priority": 2, "role": "CORE", "action": "SELL", "option_type": "CE", "offset_steps": 3},
            {"priority": 2, "role": "CORE", "action": "SELL", "option_type": "PE", "offset_steps": -3},
        ],
    },
    {
        "id": "iron_fly",
        "name": "Iron Fly (ATM Short + Wings)",
        "description": "Buys protective wings FIRST, then sells ATM Straddle to cap tail risk and reduce margin.",
        "legs": [
            {"priority": 1, "role": "HEDGE", "action": "BUY", "option_type": "CE", "offset_steps": 4},
            {"priority": 1, "role": "HEDGE", "action": "BUY", "option_type": "PE", "offset_steps": -4},
            {"priority": 2, "role": "CORE", "action": "SELL", "option_type": "CE", "offset_steps": 0},
            {"priority": 2, "role": "CORE", "action": "SELL", "option_type": "PE", "offset_steps": 0},
        ],
    },
    {
        "id": "short_straddle",
        "name": "Short Straddle (ATM)",
        "description": "Sells ATM CE and ATM PE together. Always attach a combined SL or leg SL.",
        "legs": [
            {"priority": 1, "role": "CORE", "action": "SELL", "option_type": "CE", "offset_steps": 0},
            {"priority": 1, "role": "CORE", "action": "SELL", "option_type": "PE", "offset_steps": 0},
        ],
    },
    {
        "id": "short_strangle",
        "name": "Short Strangle (OTM ±2 steps)",
        "description": "Sells OTM CE (+2 steps) and OTM PE (-2 steps) for wider breakevens.",
        "legs": [
            {"priority": 1, "role": "CORE", "action": "SELL", "option_type": "CE", "offset_steps": 2},
            {"priority": 1, "role": "CORE", "action": "SELL", "option_type": "PE", "offset_steps": -2},
        ],
    },
]


def list_strategy_templates() -> list[dict[str, Any]]:
    return STRATEGY_TEMPLATES


def build_hedge_first_plan(
    template_id: str,
    spot: float,
    step: float = 50.0,
    lots: int = 1,
    lot_size: int = 75,
) -> dict[str, Any]:
    """Generate a dry-run, hedge-leg-first execution plan (never places live orders)."""
    tpl = next((t for t in STRATEGY_TEMPLATES if t["id"] == template_id), None)
    if tpl is None:
        return {"error": f"Unknown template_id: {template_id}"}
    atm = round(spot / step) * step
    ordered = sorted(tpl["legs"], key=lambda l: (l["priority"], 0 if l["action"] == "BUY" else 1))
    plan_legs = []
    for idx, leg in enumerate(ordered, start=1):
        strike = atm + leg["offset_steps"] * step
        plan_legs.append(
            {
                "seq": idx,
                "priority": leg["priority"],
                "role": leg["role"],
                "action": leg["action"],
                "option_type": leg["option_type"],
                "strike": strike,
                "lots": lots,
                "qty": lots * lot_size,
            }
        )
    return {
        "template_id": tpl["id"],
        "name": tpl["name"],
        "dry_run": True,
        "safety_note": "Execution preview only — BUY hedge legs execute before SELL core legs for margin protection. No live order placed.",
        "atm_strike": atm,
        "legs": plan_legs,
    }
