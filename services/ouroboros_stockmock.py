"""StockMock / AlgoTest-grade no-code 1-minute options backtester.

Runs directly on the local DuckDB/Parquet 1-minute NFO options lake
(`F:\\OuroborosData\\lake\\1m\\nfo\\<UNDERLYING>\\expiry=YYYY-MM-DD.parquet`).

Supported features (zero look-ahead):
  - Any multi-leg straddle, strangle, iron fly, iron condor, or custom legs
  - Strike rounding to nearest 50 / 100 / 200 / 500 / 1000 (or custom)
  - Strike selection modes: ATM offset (pts), Closest Premium (Rs), Straddle Width (x)
  - Custom Index EMA filter (any period, e.g. 5/10/15/20/22/30/50/100/180/200,
    ABOVE / BELOW on prior trading day EOD close — zero look-ahead)
  - India VIX min/max & MMI zone filters (prior trading day — zero look-ahead)
  - Day-of-week checkboxes + min/max DTE + expiry-day-only filter
  - Wait & Trade (enter only after premium moves +-X%)
  - Range Breakout / ORB (enter on break of [entry_time, orb_end_time] high/low)
  - Per-leg SL%, Target%, Trailing SL%, Move SL to Cost
  - Re-Entry / Re-Execute (RE_COST or RE_ASAP, 0..3 times per leg)
  - Combined portfolio SL (Rs), Target (Rs), and Portfolio Trailing SL (trigger/step Rs)
  - Slippage (%) and brokerage/charges per leg (Rs)
  - 2D Parameter Heatmap sweep (Entry Time x SL% or EMA Period x SL%)
  - 1-click Save to Backtest Library (experiments.jsonl)
  - Read-only on data lake; never places live orders.
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))

EXCHANGE_FOR_SYMBOL: dict[str, str] = {
    "NIFTY": "nfo",
    "BANKNIFTY": "nfo",
    "FINNIFTY": "nfo",
    "MIDCPNIFTY": "nfo",
    "SENSEX": "bfo",
    "BANKEX": "bfo",
}

DEFAULT_LOT_SIZES: dict[str, int] = {
    "NIFTY": 65,
    "BANKNIFTY": 30,
    "FINNIFTY": 65,
    "MIDCPNIFTY": 120,
    "SENSEX": 20,
    "BANKEX": 30,
}

DEFAULT_STRIKE_STEPS: dict[str, float] = {
    "NIFTY": 50.0,
    "BANKNIFTY": 100.0,
    "FINNIFTY": 50.0,
    "MIDCPNIFTY": 25.0,
    "SENSEX": 100.0,
    "BANKEX": 100.0,
}

INDEX_NAME_MAP: dict[str, str] = {
    "NIFTY": "nifty 50",
    "BANKNIFTY": "nifty bank",
    "FINNIFTY": "nifty fin service",
    "MIDCPNIFTY": "nifty midcap select",
    "SENSEX": "sensex",
    "BANKEX": "bankex",
}


def historical_lot_size(symbol: str, date_str: str) -> int:
    """Historical NSE/BSE lot size revisions by trading date."""
    s = symbol.upper().strip()
    if s == "NIFTY":
        if date_str < "2021-07-01":
            return 75
        if date_str < "2024-04-26":
            return 50
        if date_str < "2024-11-21":
            return 25
        if date_str < "2025-12-31":
            return 75
        return 65
    if s == "BANKNIFTY":
        if date_str < "2020-07-31":
            return 20
        if date_str < "2023-07-28":
            return 25
        if date_str < "2024-11-21":
            return 15
        if date_str < "2025-04-25":
            return 30
        if date_str < "2025-12-31":
            return 35
        return 30
    if s == "SENSEX":
        return 10 if date_str < "2025-01-01" else 20
    return DEFAULT_LOT_SIZES.get(s, 50)


def _default_lake_root() -> Path:
    return Path(os.getenv("OUROBOROS_LAKE_ROOT", r"F:\OuroborosData\lake"))


def _default_lab_dir() -> Path:
    return Path(os.getenv("OUROBOROS_RESEARCH_LAB_DIR", r"F:\openalgo-trial\research-lab"))


def _default_mmi_cache() -> Path:
    override = os.getenv("OUROBOROS_MMI_CACHE_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "db" / "ouroboros_mmi_cache.json"


def _hhmm_to_min(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _ist_minutes_from_epoch_ms(ts_ms: int) -> int:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
    return dt.hour * 60 + dt.minute


def _round_strike(value: float, round_to: float) -> float:
    r = max(1.0, float(round_to))
    return round(value / r) * r


def get_stockmock_meta(lake_root: Path | None = None) -> dict[str, Any]:
    """Return available underlyings (NFO + BFO) and expiry date ranges for the UI."""
    root = lake_root or _default_lake_root()
    preferred = ["NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "BANKEX"]
    items: list[dict[str, Any]] = []
    for sym in preferred:
        ex = EXCHANGE_FOR_SYMBOL.get(sym, "nfo")
        d = root / "1m" / ex / sym
        if not d.exists():
            continue
        files = sorted(d.glob("expiry=*.parquet"))
        if not files:
            continue
        expiries = [f.stem.replace("expiry=", "") for f in files]
        items.append(
            {
                "symbol": sym,
                "exchange": ex.upper(),
                "expiries_count": len(expiries),
                "min_expiry": expiries[0],
                "max_expiry": expiries[-1],
                "default_lot_size": DEFAULT_LOT_SIZES.get(sym, 50),
                "strike_step": DEFAULT_STRIKE_STEPS.get(sym, 50.0),
            }
        )
    return {"has_data": bool(items), "underlyings": items}


# ---------------------------------------------------------------------------
# Prior-day Regime Lookup (EMA, VIX, MMI) — strictly zero look-ahead
# ---------------------------------------------------------------------------
def load_prior_day_regime_map(
    underlying: str,
    ema_period: int | None = None,
    lake_root: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Map trading_date -> PRIOR session's close, EMA, VIX, and MMI zone.

    Uses shift(1) so a decision at 09:15 IST on date D only sees data known
    at the close of trading day D-1 (strictly zero look-ahead).
    """
    root = lake_root or _default_lake_root()
    idx_name = INDEX_NAME_MAP.get(underlying.upper().strip(), "nifty 50")
    frames: list[pd.DataFrame] = []
    con = duckdb.connect(database=":memory:")

    hist_dir = root / "eod" / "index_eod"
    if hist_dir.exists() and list(hist_dir.glob("year=*.parquet")):
        glob_str = (hist_dir / "year=*.parquet").as_posix()
        try:
            q = f"""
                SELECT
                    CAST(trading_date AS DATE) AS date,
                    lower(trim(index_name)) AS idx,
                    TRY_CAST(close AS DOUBLE) AS close
                FROM read_parquet('{glob_str}', union_by_name=true)
                WHERE lower(trim(index_name)) IN (?, 'india vix')
                  AND trading_date >= DATE '2016-01-01'
            """
            frames.append(con.execute(q, [idx_name]).df())
        except Exception:
            pass

    daily_dir = root / "daily" / "eod" / "index_eod"
    if daily_dir.exists() and list(daily_dir.glob("*.parquet")):
        glob_str = (daily_dir / "*.parquet").as_posix()
        try:
            q = f"""
                SELECT
                    COALESCE(
                        TRY_STRPTIME(CAST("Index Date" AS VARCHAR), '%d-%m-%Y'),
                        TRY_CAST("Index Date" AS DATE)
                    )::DATE AS date,
                    lower(trim(CAST("Index Name" AS VARCHAR))) AS idx,
                    TRY_CAST("Closing Index Value" AS DOUBLE) AS close
                FROM read_parquet('{glob_str}', union_by_name=true)
                WHERE lower(trim(CAST("Index Name" AS VARCHAR))) IN (?, 'india vix')
            """
            frames.append(con.execute(q, [idx_name]).df())
        except Exception:
            pass

    # Optional MMI zone history from cached JSON
    mmi_by_date: dict[str, str] = {}
    cpath = _default_mmi_cache()
    if cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            for pt in cached.get("history", []):
                if pt.get("date") and pt.get("zone"):
                    mmi_by_date[str(pt["date"])] = str(pt["zone"])
        except Exception:
            pass

    if not frames:
        return {}

    combined = pd.concat(frames, ignore_index=True).dropna(subset=["date", "close"])
    combined["date"] = pd.to_datetime(combined["date"])
    idx_df = (
        combined[combined["idx"] == idx_name][["date", "close"]]
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )
    vix_df = (
        combined[combined["idx"] == "india vix"][["date", "close"]]
        .rename(columns={"close": "vix"})
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )
    merged = idx_df.merge(vix_df, on="date", how="left")
    if ema_period is not None and ema_period >= 2:
        merged["ema"] = merged["close"].ewm(span=int(ema_period), adjust=False).mean()
    else:
        merged["ema"] = np.nan

    merged["prev_close"] = merged["close"].shift(1)
    merged["prev_ema"] = merged["ema"].shift(1)
    merged["prev_vix"] = merged["vix"].shift(1)
    merged["date_str"] = merged["date"].dt.strftime("%Y-%m-%d")
    merged["prev_date_str"] = merged["date_str"].shift(1)

    regime_map: dict[str, dict[str, Any]] = {}
    for r in merged.itertuples(index=False):
        prev_d = r.prev_date_str if isinstance(r.prev_date_str, str) else None
        ema_val = float(r.prev_ema) if pd.notna(r.prev_ema) else None
        cls_val = float(r.prev_close) if pd.notna(r.prev_close) else None
        vix_val = float(r.prev_vix) if pd.notna(r.prev_vix) else None
        above = None
        if cls_val is not None and ema_val is not None:
            above = cls_val >= ema_val
        regime_map[r.date_str] = {
            "prev_close": cls_val,
            "prev_ema": ema_val,
            "above_ema": above,
            "prev_vix": vix_val,
            "prev_mmi_zone": mmi_by_date.get(prev_d) if prev_d else None,
        }
    return regime_map


# ---------------------------------------------------------------------------
# Strike Resolution (Offset / Closest Premium / Straddle Width + Rounding)
# ---------------------------------------------------------------------------
def _snapshot_at_entry(day_df: pd.DataFrame, entry_min: int) -> pd.DataFrame:
    at_entry = day_df[day_df["ist_min"] == entry_min]
    if not at_entry.empty:
        return at_entry
    cand = day_df[(day_df["ist_min"] >= entry_min) & (day_df["ist_min"] <= entry_min + 5)]
    if cand.empty:
        return pd.DataFrame()
    first_m = int(cand["ist_min"].min())
    return cand[cand["ist_min"] == first_m]


def _find_atm_and_straddle_width(
    at_entry: pd.DataFrame,
    step: float,
    round_to: float | None = None,
) -> tuple[float | None, float]:
    """Estimate ATM strike via put-call parity + combined ATM straddle premium."""
    if at_entry.empty:
        return None, 0.0
    ce = at_entry[at_entry["option_type"] == "CE"][["strike", "close"]].rename(columns={"close": "ce"})
    pe = at_entry[at_entry["option_type"] == "PE"][["strike", "close"]].rename(columns={"close": "pe"})
    both = ce.merge(pe, on="strike", how="inner")
    if both.empty:
        return None, 0.0
    both["diff"] = (both["ce"] - both["pe"]).abs()
    best = both.loc[both["diff"].idxmin()]
    synthetic_spot = float(best["strike"]) + float(best["ce"]) - float(best["pe"])
    atm_raw = _round_strike(synthetic_spot, round_to or step)
    straddle_w = float(best["ce"]) + float(best["pe"])
    return atm_raw, straddle_w


def _resolve_leg_strike(
    cfg: dict[str, Any],
    at_entry: pd.DataFrame,
    atm: float,
    straddle_w: float,
    step: float,
    round_to: float | None = None,
    dte: int = 0,
) -> float | None:
    mode = str(cfg.get("strike_mode", "offset")).lower()
    opt_type = str(cfg.get("option_type", "CE")).upper()
    snap = round_to or step

    if mode == "dte_pct_wing":
        # Ouroboros Flagship formula: width = min(cap_pct, base_pct + dte_step_pct * DTE)
        base_pct = float(cfg.get("wing_base_pct") or 1.75) / 100.0
        dte_step = float(cfg.get("wing_dte_step_pct") or 0.25) / 100.0
        cap_pct = float(cfg.get("wing_cap_pct") or 2.0) / 100.0
        width = min(cap_pct, base_pct + dte_step * max(dte, 0))
        raw = atm * (1.0 + width if opt_type == "CE" else 1.0 - width)
        return _round_strike(raw, snap)

    if mode == "closest_premium":
        target_prem = float(cfg.get("target_premium") or 100.0)
        sub = at_entry[(at_entry["option_type"] == opt_type) & (at_entry["close"] > 0)].copy()
        if sub.empty:
            return None
        sub["pdiff"] = (sub["close"] - target_prem).abs()
        chosen = float(sub.loc[sub["pdiff"].idxmin()]["strike"])
        if round_to:
            rounded = _round_strike(chosen, round_to)
            if not sub[sub["strike"] == rounded].empty:
                return rounded
        return chosen

    if mode == "straddle_width":
        mult = float(cfg.get("straddle_width_mult") or 1.0)
        sign = 1.0 if opt_type == "CE" else -1.0
        # Allow explicit sign via strike_offset if negative for ITM
        if cfg.get("strike_offset") and float(cfg["strike_offset"]) < 0:
            sign = -sign
        raw = atm + sign * mult * straddle_w
        return _round_strike(raw, snap)

    # Default: ATM + offset points, snapped to round_to (or exchange step)
    offset = float(cfg.get("strike_offset") or 0.0)
    return _round_strike(atm + offset, snap)


# ---------------------------------------------------------------------------
# Minute-by-Minute Session Simulator
# ---------------------------------------------------------------------------
def simulate_session(
    day_df: pd.DataFrame,
    trading_date: str,
    expiry_date: str,
    legs_cfg: list[dict[str, Any]],
    entry_time: str = "09:20",
    exit_time: str = "15:15",
    step: float = 50.0,
    strike_round_to: float | None = None,
    lot_size: int = 75,
    move_sl_to_cost: bool = False,
    reentry_mode: str = "NONE",
    max_reentries: int = 0,
    wt_pct: float | None = None,
    wt_dir: str = "UP",
    orb_end_time: str | None = None,
    orb_dir: str = "NONE",
    combined_sl_rs: float | None = None,
    combined_target_rs: float | None = None,
    combined_sl_pct: float | None = None,
    port_trail_mode: str = "RS",
    port_trail_trigger_rs: float | None = None,
    port_trail_step_rs: float | None = None,
    port_trail_trigger_pct: float | None = None,
    port_trail_floor_pct: float | None = None,
    slippage_pct: float = 0.5,
    charges_per_leg_rs: float = 40.0,
    is_positional: bool = False,
) -> dict[str, Any] | None:
    """Simulate a single trading session minute-by-minute (zero look-ahead)."""
    if day_df.empty or not legs_cfg:
        return None

    entry_min = _hhmm_to_min(entry_time)
    exit_min = _hhmm_to_min(exit_time)
    if exit_min <= entry_min:
        return None
    orb_end_min = _hhmm_to_min(orb_end_time) if orb_end_time else None

    work = day_df.copy()
    if "ist_min" not in work.columns:
        work["ist_min"] = work["ts_epoch_ms"].apply(_ist_minutes_from_epoch_ms)
    if is_positional:
        # In positional mode, rows span multiple trading dates (use ts_epoch_ms as ordering key)
        work = work.sort_values("ts_epoch_ms")
        first_date = str(work.iloc[0]["trading_date"])[:10]
        last_date = str(work.iloc[-1]["trading_date"])[:10]
        keep_mask = ~(
            ((work["trading_date"].astype(str).str[:10] == first_date) & (work["ist_min"] < entry_min))
            | ((work["trading_date"].astype(str).str[:10] == last_date) & (work["ist_min"] > exit_min))
        )
        work = work[keep_mask]
        # Map each bar to a monotonic minute-index via ts_epoch_ms // 60000
        work["bar_key"] = (work["ts_epoch_ms"].astype("int64") // 60000)
        at_entry_df = work[work["trading_date"].astype(str).str[:10] == first_date]
        at_entry = _snapshot_at_entry(at_entry_df, entry_min)
    else:
        work = work[(work["ist_min"] >= entry_min) & (work["ist_min"] <= exit_min)]
        work["bar_key"] = work["ist_min"].astype("int64")
        at_entry = _snapshot_at_entry(work, entry_min)
    if work.empty:
        return None

    atm, straddle_w = _find_atm_and_straddle_width(at_entry, step, round_to=strike_round_to)
    if atm is None:
        return None

    slip = max(0.0, float(slippage_pct)) / 100.0
    re_mode = str(reentry_mode or "NONE").upper()
    max_re = max(0, min(3, int(max_reentries or 0)))
    use_wt = wt_pct is not None and float(wt_pct) != 0.0
    use_orb = orb_end_min is not None and orb_end_min > entry_min and str(orb_dir).upper() in ("HIGH", "LOW")

    def _make_leg_state(cfg: dict[str, Any], strike: float, sub_df: pd.DataFrame, is_reentry: bool = False, fixed_cost: float | None = None) -> dict[str, Any] | None:
        action = str(cfg.get("action", "SELL")).upper()
        opt_type = str(cfg.get("option_type", "CE")).upper()
        lots = max(1, int(cfg.get("lots", 1)))
        qty = lots * lot_size
        sl_pct = cfg.get("sl_pct")
        tgt_pct = cfg.get("tgt_pct")
        trail_pct = cfg.get("trail_pct")
        trail_pts = cfg.get("trail_pts")
        trail_mode = str(cfg.get("trail_mode") or ("PTS" if trail_pts else ("PCT" if trail_pct else "NONE"))).upper()

        bars_by_min = {
            int(r.bar_key): (float(r.open), float(r.high), float(r.low), float(r.close))
            for r in sub_df.itertuples(index=False)
        }
        if not bars_by_min:
            return None
        first_m = int(sub_df.iloc[0]["bar_key"])
        ref_px = fixed_cost if fixed_cost is not None else float(sub_df.iloc[0]["close"])
        if ref_px <= 0:
            return None

        # Determine entry trigger price if Wait & Trade or ORB applies (only on initial entry)
        entered = not (use_wt or use_orb) or is_reentry
        entry_px = ref_px * (1.0 - slip if action == "SELL" else 1.0 + slip) if entered else ref_px
        wt_trigger = None
        if not is_reentry and use_wt:
            frac = abs(float(wt_pct)) / 100.0
            wt_trigger = ref_px * (1.0 + frac if str(wt_dir).upper() == "UP" else 1.0 - frac)

        orb_high = orb_low = None
        if not is_reentry and use_orb and orb_end_min is not None:
            orb_bars = sub_df[sub_df["ist_min"] <= orb_end_min]
            if not orb_bars.empty:
                orb_high = float(orb_bars["high"].max())
                orb_low = float(orb_bars["low"].min())

        sl_px = tgt_px = None
        if entered:
            if sl_pct is not None and float(sl_pct) > 0:
                sl_px = entry_px * (1.0 + float(sl_pct) / 100.0 if action == "SELL" else 1.0 - float(sl_pct) / 100.0)
            if tgt_pct is not None and float(tgt_pct) > 0:
                tgt_px = max(0.05, entry_px * (1.0 - float(tgt_pct) / 100.0 if action == "SELL" else 1.0 + float(tgt_pct) / 100.0))

        return {
            "cfg": cfg,
            "action": action,
            "option_type": opt_type,
            "strike": strike,
            "lots": lots,
            "qty": qty,
            "ref_px": ref_px,
            "entry_px": entry_px,
            "entry_min": first_m if entered else None,
            "sl_pct": float(sl_pct) if sl_pct is not None and float(sl_pct) > 0 else None,
            "tgt_pct": float(tgt_pct) if tgt_pct is not None and float(tgt_pct) > 0 else None,
            "trail_mode": trail_mode,
            "trail_pct": float(trail_pct) if trail_pct is not None and float(trail_pct) > 0 else None,
            "trail_pts": float(trail_pts) if trail_pts is not None and float(trail_pts) > 0 else None,
            "sl_px": sl_px,
            "tgt_px": tgt_px,
            "best_px": entry_px,
            "bars": bars_by_min,
            "last_close": entry_px,
            "entered": entered,
            "wt_trigger": wt_trigger,
            "orb_high": orb_high,
            "orb_low": orb_low,
            "closed": False,
            "exit_px": None,
            "exit_min": None,
            "exit_reason": None,
            "is_reentry": is_reentry,
            "reentries_used": 0,
            "waiting_reentry_cost": False,
        }

    def _activate_entry(leg: dict[str, Any], px: float, m: int) -> None:
        fill = px * (1.0 - slip if leg["action"] == "SELL" else 1.0 + slip)
        leg["entered"] = True
        leg["entry_px"] = max(0.05, fill)
        leg["entry_min"] = m
        leg["best_px"] = leg["entry_px"]
        if leg["sl_pct"] is not None:
            leg["sl_px"] = leg["entry_px"] * (1.0 + leg["sl_pct"] / 100.0 if leg["action"] == "SELL" else 1.0 - leg["sl_pct"] / 100.0)
        if leg["tgt_pct"] is not None:
            leg["tgt_px"] = max(0.05, leg["entry_px"] * (1.0 - leg["tgt_pct"] / 100.0 if leg["action"] == "SELL" else 1.0 + leg["tgt_pct"] / 100.0))

    def _close_leg(leg: dict[str, Any], px: float, m: int, reason: str) -> None:
        fill = px * (1.0 + slip if leg["action"] == "SELL" else 1.0 - slip)
        leg["closed"] = True
        leg["exit_px"] = max(0.05, fill)
        leg["exit_min"] = m
        leg["exit_reason"] = reason

    def _leg_pnl(leg: dict[str, Any], px: float) -> float:
        if not leg["entered"]:
            return 0.0
        sign = 1.0 if leg["action"] == "BUY" else -1.0
        return sign * (px - leg["entry_px"]) * leg["qty"]

    active_legs: list[dict[str, Any]] = []
    closed_history: list[dict[str, Any]] = []
    all_mins: set[int] = set()

    dt_t_pre = datetime.strptime(trading_date, "%Y-%m-%d")
    dt_e_pre = datetime.strptime(expiry_date, "%Y-%m-%d")
    dte_pre = max((dt_e_pre - dt_t_pre).days, 0)

    for cfg in legs_cfg:
        opt_type = str(cfg.get("option_type", "CE")).upper()
        strike = _resolve_leg_strike(cfg, at_entry, atm, straddle_w, step, round_to=strike_round_to, dte=dte_pre)
        if strike is None:
            return None
        sub = work[(work["strike"] == strike) & (work["option_type"] == opt_type)].sort_values("bar_key")
        if sub.empty:
            return None
        state = _make_leg_state(cfg, strike, sub, is_reentry=False)
        if state is None:
            return None
        active_legs.append(state)
        all_mins.update(k for k in state["bars"] if k > int(sub.iloc[0]["bar_key"]))

    # Optional combined SL % based on initial net credit (e.g. 20% = 1.20x combined short premium)
    short_credit_rs = sum(l["entry_px"] * l["qty"] for l in active_legs if l["action"] == "SELL")
    effective_comb_sl_rs = combined_sl_rs
    if (effective_comb_sl_rs is None or effective_comb_sl_rs <= 0) and combined_sl_pct is not None and float(combined_sl_pct) > 0:
        if short_credit_rs > 0:
            effective_comb_sl_rs = short_credit_rs * (float(combined_sl_pct) / 100.0)
    use_port_pct_trail = str(port_trail_mode).upper() == "PCT" and port_trail_trigger_pct is not None and float(port_trail_trigger_pct) > 0 and short_credit_rs > 0
    port_pct_trig_rs = (short_credit_rs * float(port_trail_trigger_pct) / 100.0) if use_port_pct_trail else None
    port_pct_floor_rs = (short_credit_rs * float(port_trail_floor_pct or 0.0) / 100.0) if use_port_pct_trail else None

    peak_mtm = 0.0
    port_trail_sl_floor: float | None = None
    realized_pnl_so_far = 0.0

    timeline = sorted(all_mins)
    for m in timeline:
        if all(l["closed"] and not l["waiting_reentry_cost"] for l in active_legs):
            break

        sl_hit_this_min = False
        new_reentries: list[dict[str, Any]] = []

        for leg in active_legs:
            bar = leg["bars"].get(m)
            if bar is None:
                continue
            _o, h, lo, c = bar
            leg["last_close"] = c

            # Handle RE_COST waiting leg
            if leg["closed"] and leg["waiting_reentry_cost"]:
                cost = leg["ref_px"]
                triggered = (lo <= cost <= h) or (leg["action"] == "SELL" and lo <= cost) or (leg["action"] == "BUY" and h >= cost)
                if triggered:
                    leg["waiting_reentry_cost"] = False
                    sub_dict = {k: v for k, v in leg["bars"].items() if k >= m}
                    re_leg = {
                        **leg,
                        "bars": sub_dict,
                        "closed": False,
                        "exit_px": None,
                        "exit_min": None,
                        "exit_reason": None,
                        "is_reentry": True,
                        "reentries_used": leg["reentries_used"],
                        "waiting_reentry_cost": False,
                    }
                    _activate_entry(re_leg, cost, m)
                    new_reentries.append(re_leg)
                continue

            if leg["closed"]:
                continue

            # Handle Wait & Trade or ORB pending entry
            if not leg["entered"]:
                if use_wt and leg["wt_trigger"] is not None:
                    if str(wt_dir).upper() == "UP" and h >= leg["wt_trigger"]:
                        _activate_entry(leg, leg["wt_trigger"], m)
                    elif str(wt_dir).upper() == "DOWN" and lo <= leg["wt_trigger"]:
                        _activate_entry(leg, leg["wt_trigger"], m)
                elif use_orb and orb_end_min is not None and m > orb_end_min:
                    if str(orb_dir).upper() == "HIGH" and leg["orb_high"] is not None and h >= leg["orb_high"]:
                        _activate_entry(leg, leg["orb_high"], m)
                    elif str(orb_dir).upper() == "LOW" and leg["orb_low"] is not None and lo <= leg["orb_low"]:
                        _activate_entry(leg, leg["orb_low"], m)
                continue

            # Leg-wise trailing SL update (by % OR by fixed points/Rs)
            if leg["sl_px"] is not None:
                tmode = leg.get("trail_mode", "PCT")
                if tmode == "PCT" and leg["trail_pct"] is not None:
                    if leg["action"] == "SELL" and lo < leg["best_px"]:
                        drop_pct = (leg["best_px"] - lo) / leg["best_px"] * 100.0
                        if drop_pct >= leg["trail_pct"]:
                            steps = int(drop_pct // leg["trail_pct"])
                            shift = leg["best_px"] * (leg["trail_pct"] * steps / 100.0)
                            leg["sl_px"] = min(leg["sl_px"], leg["sl_px"] - shift)
                            leg["best_px"] = lo
                    elif leg["action"] == "BUY" and h > leg["best_px"]:
                        rise_pct = (h - leg["best_px"]) / leg["best_px"] * 100.0
                        if rise_pct >= leg["trail_pct"]:
                            steps = int(rise_pct // leg["trail_pct"])
                            shift = leg["best_px"] * (leg["trail_pct"] * steps / 100.0)
                            leg["sl_px"] = max(leg["sl_px"], leg["sl_px"] + shift)
                            leg["best_px"] = h
                elif tmode == "PTS" and leg.get("trail_pts") is not None:
                    step_pts = leg["trail_pts"]
                    if leg["action"] == "SELL" and lo <= leg["best_px"] - step_pts:
                        steps = int((leg["best_px"] - lo) // step_pts)
                        leg["sl_px"] = min(leg["sl_px"], leg["sl_px"] - step_pts * steps)
                        leg["best_px"] -= step_pts * steps
                    elif leg["action"] == "BUY" and h >= leg["best_px"] + step_pts:
                        steps = int((h - leg["best_px"]) // step_pts)
                        leg["sl_px"] = max(leg["sl_px"], leg["sl_px"] + step_pts * steps)
                        leg["best_px"] += step_pts * steps

            # Intrabar SL / Target check
            if leg["action"] == "SELL":
                if leg["sl_px"] is not None and h >= leg["sl_px"]:
                    _close_leg(leg, leg["sl_px"], m, "SL")
                    sl_hit_this_min = True
                elif leg["tgt_px"] is not None and lo <= leg["tgt_px"]:
                    _close_leg(leg, leg["tgt_px"], m, "TGT")
            else:
                if leg["sl_px"] is not None and lo <= leg["sl_px"]:
                    _close_leg(leg, leg["sl_px"], m, "SL")
                    sl_hit_this_min = True
                elif leg["tgt_px"] is not None and h >= leg["tgt_px"]:
                    _close_leg(leg, leg["tgt_px"], m, "TGT")

            if leg["closed"]:
                pnl_leg = _leg_pnl(leg, leg["exit_px"])
                realized_pnl_so_far += pnl_leg
                closed_history.append(leg)
                if leg["exit_reason"] == "SL" and re_mode != "NONE" and leg["reentries_used"] < max_re:
                    leg["reentries_used"] += 1
                    if re_mode == "RE_COST":
                        leg["waiting_reentry_cost"] = True
                    elif re_mode == "RE_ASAP":
                        re_leg = {
                            **leg,
                            "closed": False,
                            "exit_px": None,
                            "exit_min": None,
                            "exit_reason": None,
                            "is_reentry": True,
                            "reentries_used": leg["reentries_used"],
                            "waiting_reentry_cost": False,
                        }
                        _activate_entry(re_leg, c, m)
                        new_reentries.append(re_leg)

        if new_reentries:
            active_legs = [l for l in active_legs if not l["closed"] or l["waiting_reentry_cost"]] + new_reentries

        # Move SL to Cost on surviving open legs when a leg stops out
        if move_sl_to_cost and sl_hit_this_min:
            for leg in active_legs:
                if leg["entered"] and not leg["closed"]:
                    leg["sl_px"] = leg["entry_px"]

        # Combined portfolio SL / Target / Trailing SL check on MTM close (Rs OR %)
        open_mtm = sum(_leg_pnl(l, l["last_close"]) for l in active_legs if l["entered"] and not l["closed"])
        total_mtm = realized_pnl_so_far + open_mtm
        if total_mtm > peak_mtm:
            peak_mtm = total_mtm
            if use_port_pct_trail and port_pct_trig_rs is not None and peak_mtm >= port_pct_trig_rs:
                port_trail_sl_floor = max(port_trail_sl_floor or 0.0, port_pct_floor_rs or 0.0)
            elif port_trail_trigger_rs and port_trail_step_rs and peak_mtm >= port_trail_trigger_rs:
                excess = peak_mtm - port_trail_trigger_rs
                port_trail_sl_floor = max(
                    port_trail_sl_floor or 0.0,
                    port_trail_step_rs * math.floor(excess / port_trail_step_rs),
                )

        port_exit_reason = None
        if effective_comb_sl_rs is not None and effective_comb_sl_rs > 0 and total_mtm <= -abs(effective_comb_sl_rs):
            port_exit_reason = "PORT_SL"
        elif combined_target_rs is not None and combined_target_rs > 0 and total_mtm >= abs(combined_target_rs):
            port_exit_reason = "PORT_TGT"
        elif port_trail_sl_floor is not None and total_mtm <= port_trail_sl_floor:
            port_exit_reason = "PORT_TRAIL"

        if port_exit_reason:
            for leg in active_legs:
                leg["waiting_reentry_cost"] = False
                if leg["entered"] and not leg["closed"]:
                    _close_leg(leg, leg["last_close"], m, port_exit_reason)
                    closed_history.append(leg)
            break

    # Exit remaining open legs at session exit time
    final_m = timeline[-1] if timeline else exit_min
    for leg in active_legs:
        if leg["entered"] and not leg["closed"]:
            _close_leg(leg, leg["last_close"], final_m, "TIME")
            closed_history.append(leg)

    if not closed_history:
        return None  # No leg ever triggered (e.g. W&T / ORB never broke)

    gross_pnl = sum(_leg_pnl(l, l["exit_px"]) for l in closed_history)
    total_charges = sum(charges_per_leg_rs * l["lots"] for l in closed_history)
    net_pnl = gross_pnl - total_charges

    dt_t = datetime.strptime(trading_date, "%Y-%m-%d")
    dt_e = datetime.strptime(expiry_date, "%Y-%m-%d")
    dte = max((dt_e - dt_t).days, 0)

    return {
        "date": trading_date,
        "weekday": dt_t.strftime("%a"),
        "expiry": expiry_date,
        "dte": dte,
        "atm": atm,
        "gross_pnl_rs": round(gross_pnl, 0),
        "charges_rs": round(total_charges, 0),
        "net_pnl_rs": round(net_pnl, 0),
        "legs": [
            {
                "action": l["action"],
                "option_type": l["option_type"],
                "strike": l["strike"],
                "lots": l["lots"],
                "entry_px": round(l["entry_px"], 2),
                "exit_px": round(l["exit_px"], 2),
                "exit_time": (
                    datetime.fromtimestamp((l["exit_min"] * 60), tz=IST).strftime("%m-%d %H:%M")
                    if is_positional and l["exit_min"] is not None
                    else f"{(l['exit_min'] % 1440) // 60:02d}:{l['exit_min'] % 60:02d}"
                ),
                "reason": ("RE_" if l.get("is_reentry") else "") + str(l["exit_reason"]),
                "pnl_rs": round(_leg_pnl(l, l["exit_px"]), 0),
            }
            for l in closed_history
        ],
    }


def _aggregate_stats(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    if not sessions:
        return {"total_days": 0}
    pnls = np.array([float(s["net_pnl_rs"]) for s in sessions], dtype=float)
    cum = np.cumsum(pnls)
    peak = np.maximum.accumulate(np.maximum(cum, 0.0))
    dd = cum - peak
    max_dd = float(dd.min()) if len(dd) else 0.0

    wins = pnls[pnls > 0]
    losses = pnls[pnls < 0]
    win_rate = float(len(wins) / len(pnls) * 100.0) if len(pnls) else 0.0
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else (99.9 if len(wins) else 0.0)
    std = float(pnls.std(ddof=1)) if len(pnls) > 1 else 0.0
    sharpe = float((pnls.mean() / std) * math.sqrt(252.0)) if std > 0 else 0.0
    ret_to_dd = float(pnls.sum() / abs(max_dd)) if max_dd < 0 else None

    cur_w = max_w = cur_l = max_l = 0
    for p in pnls:
        if p > 0:
            cur_w += 1
            cur_l = 0
            max_w = max(max_w, cur_w)
        elif p < 0:
            cur_l += 1
            cur_w = 0
            max_l = max(max_l, cur_l)
        else:
            cur_w = cur_l = 0

    dow_order = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    dow_map: dict[str, list[float]] = defaultdict(list)
    monthly_map: dict[str, float] = defaultdict(float)
    for s in sessions:
        dow_map[s["weekday"]].append(float(s["net_pnl_rs"]))
        monthly_map[s["date"][:7]] += float(s["net_pnl_rs"])

    dow_stats = []
    for d in dow_order:
        vals = dow_map.get(d, [])
        if vals:
            arr = np.array(vals, dtype=float)
            dow_stats.append(
                {
                    "day": d,
                    "days": len(vals),
                    "total_pnl_rs": round(float(arr.sum()), 0),
                    "avg_pnl_rs": round(float(arr.mean()), 0),
                    "win_rate_pct": round(float((arr > 0).mean() * 100.0), 1),
                }
            )

    equity_curve = [
        {
            "date": sessions[i]["date"],
            "equity_rs": round(float(cum[i]), 0),
            "pnl_rs": round(float(pnls[i]), 0),
            "dd_rs": round(float(dd[i]), 0),
        }
        for i in range(len(sessions))
    ]

    return {
        "total_days": len(sessions),
        "win_days": int(len(wins)),
        "loss_days": int(len(losses)),
        "win_rate_pct": round(win_rate, 1),
        "net_pnl_rs": round(float(pnls.sum()), 0),
        "total_charges_rs": round(float(sum(s["charges_rs"] for s in sessions)), 0),
        "expectancy_rs": round(float(pnls.mean()), 0),
        "avg_win_rs": round(float(wins.mean()), 0) if len(wins) else 0.0,
        "avg_loss_rs": round(float(losses.mean()), 0) if len(losses) else 0.0,
        "max_profit_rs": round(float(pnls.max()), 0),
        "max_loss_rs": round(float(pnls.min()), 0),
        "max_drawdown_rs": round(max_dd, 0),
        "return_to_dd": round(ret_to_dd, 2) if ret_to_dd is not None else None,
        "profit_factor": round(pf, 2),
        "sharpe": round(sharpe, 2),
        "max_win_streak": max_w,
        "max_loss_streak": max_l,
        "day_of_week": dow_stats,
        "monthly_pnl": [{"month": k, "pnl_rs": round(v, 0)} for k, v in sorted(monthly_map.items())],
        "equity_curve": equity_curve,
    }


def _load_matching_day_frames(
    sym: str,
    start_date: str,
    end_date: str,
    weekdays: list[str] | None,
    expiry_only: bool,
    min_dte: int | None,
    max_dte: int | None,
    ema_period: int | None,
    ema_condition: str,
    vix_min: float | None,
    vix_max: float | None,
    mmi_zones: list[str] | None,
    root: Path,
) -> tuple[list[tuple[str, str, pd.DataFrame]], int]:
    """Load & filter candidate trading day DataFrames once (reused by heatmaps!)."""
    ex = EXCHANGE_FOR_SYMBOL.get(sym.upper().strip(), "nfo")
    opt_dir = root / "1m" / ex / sym
    if not opt_dir.exists():
        return [], 0

    end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=10)
    files_with_exp: list[tuple[str, Path]] = []
    for f in sorted(opt_dir.glob("expiry=*.parquet")):
        exp = f.stem.replace("expiry=", "")
        if start_date <= exp <= end_dt.strftime("%Y-%m-%d"):
            files_with_exp.append((exp, f))

    if not files_with_exp:
        return [], 0

    use_regime = (
        (ema_period is not None and ema_condition.upper() in ("ABOVE", "BELOW"))
        or vix_min is not None
        or vix_max is not None
        or bool(mmi_zones)
    )
    regime_map = load_prior_day_regime_map(sym, ema_period=ema_period, lake_root=root) if use_regime else {}
    allowed_days = {d[:3].title() for d in weekdays} if weekdays else None
    allowed_mmi = {z.strip().lower() for z in mmi_zones} if mmi_zones else None

    con = duckdb.connect(database=":memory:")
    day_frames: list[tuple[str, str, pd.DataFrame]] = []
    seen_dates: set[str] = set()
    skipped_by_regime = 0

    prev_exp = start_date
    for idx, (exp, path) in enumerate(files_with_exp):
        window_start = start_date if idx == 0 else (datetime.strptime(prev_exp, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        window_end = min(exp, end_date)
        prev_exp = exp
        if window_start > window_end:
            continue
        if expiry_only:
            window_start = exp
            if exp < start_date or exp > end_date:
                continue

        q = f"""
            SELECT
                CAST(trading_date AS VARCHAR) AS trading_date,
                ts_epoch_ms,
                strike,
                option_type,
                open,
                high,
                low,
                close
            FROM read_parquet('{path.as_posix()}')
            WHERE CAST(trading_date AS VARCHAR) BETWEEN ? AND ?
              AND option_type IN ('CE', 'PE')
              AND close > 0
            ORDER BY trading_date, ts_epoch_ms
        """
        try:
            df_exp = con.execute(q, [window_start, window_end]).df()
        except Exception:
            continue
        if df_exp.empty:
            continue

        for t_date, g in df_exp.groupby("trading_date", sort=True):
            t_str = str(t_date)[:10]
            if t_str in seen_dates:
                continue
            dt_t = datetime.strptime(t_str, "%Y-%m-%d")
            if allowed_days and dt_t.strftime("%a") not in allowed_days:
                continue
            dt_e = datetime.strptime(exp, "%Y-%m-%d")
            dte = max((dt_e - dt_t).days, 0)
            if min_dte is not None and dte < min_dte:
                continue
            if max_dte is not None and dte > max_dte:
                continue

            if use_regime:
                reg = regime_map.get(t_str, {})
                if ema_period is not None and ema_condition.upper() in ("ABOVE", "BELOW"):
                    above = reg.get("above_ema")
                    if above is None:
                        skipped_by_regime += 1
                        continue
                    if ema_condition.upper() == "ABOVE" and not above:
                        skipped_by_regime += 1
                        continue
                    if ema_condition.upper() == "BELOW" and above:
                        skipped_by_regime += 1
                        continue
                vix = reg.get("prev_vix")
                if vix_min is not None and (vix is None or vix < vix_min):
                    skipped_by_regime += 1
                    continue
                if vix_max is not None and (vix is None or vix > vix_max):
                    skipped_by_regime += 1
                    continue
                if allowed_mmi:
                    zm = (reg.get("prev_mmi_zone") or "").lower()
                    if zm not in allowed_mmi:
                        skipped_by_regime += 1
                        continue

            gc = g.copy()
            gc["ist_min"] = gc["ts_epoch_ms"].apply(_ist_minutes_from_epoch_ms)
            day_frames.append((t_str, exp, gc))
            seen_dates.add(t_str)

    return day_frames, skipped_by_regime


def run_stockmock_backtest(
    underlying: str = "NIFTY",
    start_date: str = "2026-01-01",
    end_date: str = "2026-12-08",
    entry_time: str = "09:20",
    exit_time: str = "15:15",
    backtest_mode: str = "intraday",
    legs: list[dict[str, Any]] | None = None,
    weekdays: list[str] | None = None,
    expiry_only: bool = False,
    min_dte: int | None = None,
    max_dte: int | None = None,
    strike_round_to: float | None = None,
    ema_period: int | None = None,
    ema_condition: str = "OFF",
    vix_min: float | None = None,
    vix_max: float | None = None,
    mmi_zones: list[str] | None = None,
    move_sl_to_cost: bool = False,
    reentry_mode: str = "NONE",
    max_reentries: int = 0,
    wt_pct: float | None = None,
    wt_dir: str = "UP",
    orb_end_time: str | None = None,
    orb_dir: str = "NONE",
    combined_sl_rs: float | None = None,
    combined_target_rs: float | None = None,
    combined_sl_pct: float | None = None,
    use_historical_lot_size: bool = True,
    port_trail_mode: str = "RS",
    port_trail_trigger_rs: float | None = None,
    port_trail_step_rs: float | None = None,
    port_trail_trigger_pct: float | None = None,
    port_trail_floor_pct: float | None = None,
    slippage_pct: float = 0.5,
    charges_per_leg_rs: float = 40.0,
    lot_size: int | None = None,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Run a multi-session intraday OR positional 1m options backtest."""
    root = lake_root or _default_lake_root()
    sym = underlying.upper().strip()
    is_pos = str(backtest_mode).lower() == "positional"
    legs_cfg = legs or [
        {"action": "SELL", "option_type": "CE", "strike_mode": "offset", "strike_offset": 0, "lots": 1, "sl_pct": 25},
        {"action": "SELL", "option_type": "PE", "strike_mode": "offset", "strike_offset": 0, "lots": 1, "sl_pct": 25},
    ]
    step = DEFAULT_STRIKE_STEPS.get(sym, 50.0)
    ls = int(lot_size) if lot_size else DEFAULT_LOT_SIZES.get(sym, 75)

    day_frames, skipped_regime = _load_matching_day_frames(
        sym=sym,
        start_date=start_date,
        end_date=end_date,
        weekdays=None if is_pos else weekdays,
        expiry_only=False if is_pos else expiry_only,
        min_dte=None if is_pos else min_dte,
        max_dte=None if is_pos else max_dte,
        ema_period=ema_period,
        ema_condition=ema_condition,
        vix_min=vix_min,
        vix_max=vix_max,
        mmi_zones=mmi_zones,
        root=root,
    )

    sessions: list[dict[str, Any]] = []
    if is_pos:
        # Group consecutive trading day frames by expiry cycle and hold across the expiry!
        by_exp: dict[str, list[tuple[str, pd.DataFrame]]] = defaultdict(list)
        for t_str, exp, g in day_frames:
            by_exp[exp].append((t_str, g))
        for exp in sorted(by_exp.keys()):
            items = sorted(by_exp[exp], key=lambda x: x[0])
            if not items:
                continue
            entry_d = items[0][0]
            eff_lot = historical_lot_size(sym, entry_d) if use_historical_lot_size else ls
            merged_df = pd.concat([g for _d, g in items], ignore_index=True)
            res = simulate_session(
                day_df=merged_df,
                trading_date=entry_d,
                expiry_date=exp,
                legs_cfg=legs_cfg,
                entry_time=entry_time,
                exit_time=exit_time,
                step=step,
                strike_round_to=strike_round_to,
                lot_size=eff_lot,
                move_sl_to_cost=move_sl_to_cost,
                reentry_mode=reentry_mode,
                max_reentries=max_reentries,
                wt_pct=wt_pct,
                wt_dir=wt_dir,
                orb_end_time=orb_end_time,
                orb_dir=orb_dir,
                combined_sl_rs=combined_sl_rs,
                combined_target_rs=combined_target_rs,
                combined_sl_pct=combined_sl_pct,
                port_trail_mode=port_trail_mode,
                port_trail_trigger_rs=port_trail_trigger_rs,
                port_trail_step_rs=port_trail_step_rs,
                port_trail_trigger_pct=port_trail_trigger_pct,
                port_trail_floor_pct=port_trail_floor_pct,
                slippage_pct=slippage_pct,
                charges_per_leg_rs=charges_per_leg_rs,
                is_positional=True,
            )
            if res is not None:
                sessions.append(res)
    else:
        for t_str, exp, g in day_frames:
            eff_lot = historical_lot_size(sym, t_str) if use_historical_lot_size else ls
            res = simulate_session(
                day_df=g,
                trading_date=t_str,
                expiry_date=exp,
                legs_cfg=legs_cfg,
                entry_time=entry_time,
                exit_time=exit_time,
                step=step,
                strike_round_to=strike_round_to,
                lot_size=eff_lot,
                move_sl_to_cost=move_sl_to_cost,
                reentry_mode=reentry_mode,
                max_reentries=max_reentries,
                wt_pct=wt_pct,
                wt_dir=wt_dir,
                orb_end_time=orb_end_time,
                orb_dir=orb_dir,
                combined_sl_rs=combined_sl_rs,
                combined_target_rs=combined_target_rs,
                combined_sl_pct=combined_sl_pct,
                port_trail_mode=port_trail_mode,
                port_trail_trigger_rs=port_trail_trigger_rs,
                port_trail_step_rs=port_trail_step_rs,
                port_trail_trigger_pct=port_trail_trigger_pct,
                port_trail_floor_pct=port_trail_floor_pct,
                slippage_pct=slippage_pct,
                charges_per_leg_rs=charges_per_leg_rs,
                is_positional=False,
            )
            if res is not None:
                sessions.append(res)

    if not sessions:
        return {
            "has_data": True,
            "error": f"No complete matching sessions found (skipped_by_regime={skipped_regime}).",
            "skipped_by_regime": skipped_regime,
            "summary": {"total_days": 0},
            "trades": [],
        }

    stats = _aggregate_stats(sessions)
    return {
        "has_data": True,
        "source": f"DuckDB 1m NFO Lake ({sym})",
        "skipped_by_regime": skipped_regime,
        "params": {
            "underlying": sym,
            "start_date": start_date,
            "end_date": end_date,
            "entry_time": entry_time,
            "exit_time": exit_time,
            "lot_size": ls,
            "strike_round_to": strike_round_to,
            "ema_period": ema_period,
            "ema_condition": ema_condition,
            "vix_min": vix_min,
            "vix_max": vix_max,
            "mmi_zones": mmi_zones,
            "move_sl_to_cost": move_sl_to_cost,
            "reentry_mode": reentry_mode,
            "max_reentries": max_reentries,
            "wt_pct": wt_pct,
            "wt_dir": wt_dir,
            "orb_end_time": orb_end_time,
            "orb_dir": orb_dir,
            "combined_sl_rs": combined_sl_rs,
            "combined_target_rs": combined_target_rs,
            "port_trail_trigger_rs": port_trail_trigger_rs,
            "port_trail_step_rs": port_trail_step_rs,
            "slippage_pct": slippage_pct,
            "charges_per_leg_rs": charges_per_leg_rs,
            "expiry_only": expiry_only,
            "min_dte": min_dte,
            "max_dte": max_dte,
            "weekdays": weekdays,
            "legs": legs_cfg,
        },
        "summary": stats,
        "trades": sessions[-120:][::-1],
    }


def run_stockmock_heatmap(
    underlying: str = "NIFTY",
    start_date: str = "2026-06-01",
    end_date: str = "2026-12-08",
    exit_time: str = "15:15",
    legs: list[dict[str, Any]] | None = None,
    entry_times: list[str] | None = None,
    sl_pcts: list[float] | None = None,
    strike_round_to: float | None = None,
    weekdays: list[str] | None = None,
    expiry_only: bool = False,
    ema_period: int | None = None,
    ema_condition: str = "OFF",
    move_sl_to_cost: bool = False,
    reentry_mode: str = "NONE",
    max_reentries: int = 0,
    slippage_pct: float = 0.5,
    charges_per_leg_rs: float = 40.0,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Fast 2D parameter sweep (Entry Time x Leg SL%) reusing loaded Parquet frames."""
    root = lake_root or _default_lake_root()
    sym = underlying.upper().strip()
    times = entry_times or ["09:20", "09:30", "10:00", "10:30", "11:00"]
    sls = sl_pcts or [15, 20, 25, 30, 40, 50]
    base_legs = legs or [
        {"action": "SELL", "option_type": "CE", "strike_mode": "offset", "strike_offset": 0, "lots": 1, "sl_pct": 25},
        {"action": "SELL", "option_type": "PE", "strike_mode": "offset", "strike_offset": 0, "lots": 1, "sl_pct": 25},
    ]
    step = DEFAULT_STRIKE_STEPS.get(sym, 50.0)
    ls = DEFAULT_LOT_SIZES.get(sym, 75)

    day_frames, _skipped = _load_matching_day_frames(
        sym=sym,
        start_date=start_date,
        end_date=end_date,
        weekdays=weekdays,
        expiry_only=expiry_only,
        min_dte=None,
        max_dte=None,
        ema_period=ema_period,
        ema_condition=ema_condition,
        vix_min=None,
        vix_max=None,
        mmi_zones=None,
        root=root,
    )
    if not day_frames:
        return {"has_data": False, "error": "No matching sessions for heatmap.", "rows": []}

    rows: list[dict[str, Any]] = []
    for et in times:
        cells: list[dict[str, Any]] = []
        for sl in sls:
            cfg_legs = [{**l, "sl_pct": sl if l.get("action", "SELL").upper() == "SELL" else l.get("sl_pct")} for l in base_legs]
            sess = []
            for t_str, exp, g in day_frames:
                res = simulate_session(
                    day_df=g,
                    trading_date=t_str,
                    expiry_date=exp,
                    legs_cfg=cfg_legs,
                    entry_time=et,
                    exit_time=exit_time,
                    step=step,
                    strike_round_to=strike_round_to,
                    lot_size=ls,
                    move_sl_to_cost=move_sl_to_cost,
                    reentry_mode=reentry_mode,
                    max_reentries=max_reentries,
                    slippage_pct=slippage_pct,
                    charges_per_leg_rs=charges_per_leg_rs,
                )
                if res is not None:
                    sess.append(res)
            st = _aggregate_stats(sess)
            cells.append(
                {
                    "entry_time": et,
                    "sl_pct": sl,
                    "days": st.get("total_days", 0),
                    "net_pnl_rs": st.get("net_pnl_rs", 0.0),
                    "win_rate_pct": st.get("win_rate_pct", 0.0),
                    "max_drawdown_rs": st.get("max_drawdown_rs", 0.0),
                    "return_to_dd": st.get("return_to_dd"),
                    "sharpe": st.get("sharpe", 0.0),
                }
            )
        rows.append({"entry_time": et, "cells": cells})

    return {
        "has_data": True,
        "entry_times": times,
        "sl_pcts": sls,
        "sessions_loaded": len(day_frames),
        "rows": rows,
    }


def save_stockmock_to_library(
    title: str,
    backtest_result: dict[str, Any],
    initial_capital_rs: float = 500_000.0,
    num_tests: int = 1,
    lab_dir: Path | None = None,
) -> dict[str, Any]:
    """Score a StockMock run with tearsheet.py and append to Backtest Library."""
    summary = backtest_result.get("summary") or {}
    eq_curve = summary.get("equity_curve") or []
    if len(eq_curve) < 5:
        return {"saved": False, "error": "Need at least 5 trading sessions to score & save."}

    daily_pnls = {pt["date"]: float(pt["pnl_rs"]) for pt in eq_curve}
    params = backtest_result.get("params") or {}
    slug = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in title.lower().replace(" ", "_"))[:40]
    strategy_id = f"sm_{slug}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    target_lab = lab_dir or _default_lab_dir()
    if str(target_lab) not in sys.path and (target_lab / "tearsheet.py").exists():
        sys.path.insert(0, str(target_lab))

    try:
        import tearsheet  # type: ignore

        record = tearsheet.evaluate_experiment(
            strategy_id=strategy_id,
            title=title,
            daily_pnls=daily_pnls,
            initial_capital_rs=initial_capital_rs,
            num_tests=max(1, int(num_tests)),
            charges_rs=float(summary.get("total_charges_rs", 0.0)),
            params=params,
            notes="Saved from /ouroboros Options Backtest (StockMock-style UI)",
        )
        tearsheet.log_experiment(
            record,
            experiments_file=target_lab / "experiments.jsonl",
            log_file=target_lab / "BACKTEST_LOG.md",
        )
        return {
            "saved": True,
            "strategy_id": strategy_id,
            "score": record.get("score"),
            "verdict": record.get("verdict"),
            "experiments_file": str(target_lab / "experiments.jsonl"),
        }
    except Exception as exc:
        return {"saved": False, "error": f"Failed to score via tearsheet.py: {exc}"}
