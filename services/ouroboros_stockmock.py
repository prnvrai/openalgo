"""StockMock-like no-code 1-minute options backtester for OpenAlgo /ouroboros.

Runs directly on the local DuckDB/Parquet 1-minute NFO options lake
(`F:\\OuroborosData\\lake\\1m\\nfo\\<UNDERLYING>\\expiry=YYYY-MM-DD.parquet`).

Features:
  - Any multi-leg straddle, strangle, iron fly, iron condor, or custom legs
  - Entry / exit time (IST HH:MM)
  - Per-leg SL% and Target% (conservative intrabar high/low trigger)
  - Move SL to Cost (when one leg hits SL, open opposing legs move SL to entry)
  - Combined portfolio SL (Rs) and Target (Rs)
  - Day-of-week & DTE filter (e.g. expiry-day only)
  - Slippage (%) and brokerage/charges per leg (Rs)
  - Day-of-week stats, monthly PnL matrix, streaks, drawdown, Sharpe, equity curve
  - Read-only on data lake; never places live orders.
"""
from __future__ import annotations

import math
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_LOT_SIZES: dict[str, int] = {
    "NIFTY": 75,
    "BANKNIFTY": 30,
    "FINNIFTY": 65,
    "MIDCPNIFTY": 120,
}

DEFAULT_STRIKE_STEPS: dict[str, float] = {
    "NIFTY": 50.0,
    "BANKNIFTY": 100.0,
    "FINNIFTY": 50.0,
    "MIDCPNIFTY": 25.0,
}


def _default_lake_root() -> Path:
    return Path(os.getenv("OUROBOROS_LAKE_ROOT", r"F:\OuroborosData\lake"))


def _hhmm_to_min(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _ist_minutes_from_epoch_ms(ts_ms: int) -> int:
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
    return dt.hour * 60 + dt.minute


def _fmt_hhmm_from_epoch_ms(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=IST).strftime("%H:%M")


def get_stockmock_meta(lake_root: Path | None = None) -> dict[str, Any]:
    """Return available underlyings and expiry date ranges for the UI."""
    root = lake_root or _default_lake_root()
    nfo_dir = root / "1m" / "nfo"
    if not nfo_dir.exists():
        return {"has_data": False, "underlyings": [], "message": f"Missing {nfo_dir}"}

    preferred = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]
    items: list[dict[str, Any]] = []
    for sym in preferred:
        d = nfo_dir / sym
        if not d.exists():
            continue
        files = sorted(d.glob("expiry=*.parquet"))
        if not files:
            continue
        expiries = [f.stem.replace("expiry=", "") for f in files]
        items.append(
            {
                "symbol": sym,
                "expiries_count": len(expiries),
                "min_expiry": expiries[0],
                "max_expiry": expiries[-1],
                "default_lot_size": DEFAULT_LOT_SIZES.get(sym, 50),
                "strike_step": DEFAULT_STRIKE_STEPS.get(sym, 50.0),
            }
        )
    return {"has_data": bool(items), "underlyings": items}


def _find_atm_strike(day_df: pd.DataFrame, entry_min: int, step: float) -> float | None:
    """Estimate ATM strike at entry_time via put-call parity (min |CE - PE|)."""
    at_entry = day_df[day_df["ist_min"] == entry_min]
    if at_entry.empty:
        # Fallback to first bar at or after entry_min within 5 minutes
        cand = day_df[(day_df["ist_min"] >= entry_min) & (day_df["ist_min"] <= entry_min + 5)]
        if cand.empty:
            return None
        first_m = int(cand["ist_min"].min())
        at_entry = cand[cand["ist_min"] == first_m]

    ce = at_entry[at_entry["option_type"] == "CE"][["strike", "close"]].rename(columns={"close": "ce"})
    pe = at_entry[at_entry["option_type"] == "PE"][["strike", "close"]].rename(columns={"close": "pe"})
    both = ce.merge(pe, on="strike", how="inner")
    if both.empty:
        return None
    both["diff"] = (both["ce"] - both["pe"]).abs()
    best = both.loc[both["diff"].idxmin()]
    synthetic_spot = float(best["strike"]) + float(best["ce"]) - float(best["pe"])
    return round(synthetic_spot / step) * step


def simulate_session(
    day_df: pd.DataFrame,
    trading_date: str,
    expiry_date: str,
    legs_cfg: list[dict[str, Any]],
    entry_time: str = "09:20",
    exit_time: str = "15:15",
    step: float = 50.0,
    lot_size: int = 75,
    move_sl_to_cost: bool = False,
    combined_sl_rs: float | None = None,
    combined_target_rs: float | None = None,
    slippage_pct: float = 0.5,
    charges_per_leg_rs: float = 40.0,
) -> dict[str, Any] | None:
    """Simulate a single trading session minute-by-minute (zero look-ahead)."""
    if day_df.empty or not legs_cfg:
        return None

    entry_min = _hhmm_to_min(entry_time)
    exit_min = _hhmm_to_min(exit_time)
    if exit_min <= entry_min:
        return None

    work = day_df.copy()
    if "ist_min" not in work.columns:
        work["ist_min"] = work["ts_epoch_ms"].apply(_ist_minutes_from_epoch_ms)
    work = work[(work["ist_min"] >= entry_min) & (work["ist_min"] <= exit_min)]
    if work.empty:
        return None

    atm = _find_atm_strike(work, entry_min, step)
    if atm is None:
        return None

    # Resolve each leg's concrete strike & price series
    active_legs: list[dict[str, Any]] = []
    slip = max(0.0, float(slippage_pct)) / 100.0
    all_mins: set[int] = set()

    for idx, cfg in enumerate(legs_cfg):
        action = str(cfg.get("action", "SELL")).upper()
        opt_type = str(cfg.get("option_type", "CE")).upper()
        offset = float(cfg.get("strike_offset", 0.0))
        lots = max(1, int(cfg.get("lots", 1)))
        qty = lots * lot_size
        sl_pct = cfg.get("sl_pct")
        tgt_pct = cfg.get("tgt_pct")

        target_strike = atm + offset
        sub = work[(work["strike"] == target_strike) & (work["option_type"] == opt_type)].sort_values("ist_min")
        if sub.empty:
            return None  # Skip incomplete sessions rather than hallucinating fills

        first_row = sub.iloc[0]
        raw_entry = float(first_row["close"])
        if raw_entry <= 0:
            return None

        # Slippage hurts fill: SELL lower, BUY higher
        entry_px = raw_entry * (1.0 - slip if action == "SELL" else 1.0 + slip)
        entry_m = int(first_row["ist_min"])
        sl_px = None
        if sl_pct is not None and float(sl_pct) > 0:
            sl_frac = float(sl_pct) / 100.0
            sl_px = entry_px * (1.0 + sl_frac if action == "SELL" else 1.0 - sl_frac)
        tgt_px = None
        if tgt_pct is not None and float(tgt_pct) > 0:
            tgt_frac = float(tgt_pct) / 100.0
            tgt_px = max(0.05, entry_px * (1.0 - tgt_frac if action == "SELL" else 1.0 + tgt_frac))

        bars_by_min = {
            int(r.ist_min): (float(r.open), float(r.high), float(r.low), float(r.close), int(r.ts_epoch_ms))
            for r in sub.itertuples(index=False)
        }
        all_mins.update(k for k in bars_by_min if k > entry_m)

        active_legs.append(
            {
                "id": idx,
                "action": action,
                "option_type": opt_type,
                "strike": target_strike,
                "lots": lots,
                "qty": qty,
                "entry_px": entry_px,
                "entry_min": entry_m,
                "sl_px": sl_px,
                "tgt_px": tgt_px,
                "bars": bars_by_min,
                "last_close": entry_px,
                "closed": False,
                "exit_px": None,
                "exit_min": None,
                "exit_reason": None,
            }
        )

    def _close_leg(leg: dict[str, Any], px: float, m: int, reason: str) -> None:
        fill = px * (1.0 + slip if leg["action"] == "SELL" else 1.0 - slip)
        leg["closed"] = True
        leg["exit_px"] = max(0.05, fill)
        leg["exit_min"] = m
        leg["exit_reason"] = reason

    def _leg_pnl(leg: dict[str, Any], px: float) -> float:
        sign = 1.0 if leg["action"] == "BUY" else -1.0
        return sign * (px - leg["entry_px"]) * leg["qty"]

    timeline = sorted(all_mins)
    for m in timeline:
        if all(l["closed"] for l in active_legs):
            break

        # Update last close & check per-leg SL/Target intrabar
        sl_hit_this_min = False
        for leg in active_legs:
            if leg["closed"]:
                continue
            bar = leg["bars"].get(m)
            if bar is None:
                continue
            _o, h, lo, c, _ts = bar
            leg["last_close"] = c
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

        # Move SL to Cost on remaining open legs if requested
        if move_sl_to_cost and sl_hit_this_min:
            for leg in active_legs:
                if not leg["closed"]:
                    leg["sl_px"] = leg["entry_px"]

        # Combined portfolio SL / Target check on MTM close
        if (combined_sl_rs is not None and combined_sl_rs > 0) or (combined_target_rs is not None and combined_target_rs > 0):
            mtm = sum(
                _leg_pnl(l, l["exit_px"] if l["closed"] else l["last_close"])
                for l in active_legs
            )
            if combined_sl_rs is not None and combined_sl_rs > 0 and mtm <= -abs(combined_sl_rs):
                for l in active_legs:
                    if not l["closed"]:
                        _close_leg(l, l["last_close"], m, "PORT_SL")
                break
            if combined_target_rs is not None and combined_target_rs > 0 and mtm >= abs(combined_target_rs):
                for l in active_legs:
                    if not l["closed"]:
                        _close_leg(l, l["last_close"], m, "PORT_TGT")
                break

    # Exit remaining open legs at session exit time
    final_m = timeline[-1] if timeline else exit_min
    for leg in active_legs:
        if not leg["closed"]:
            _close_leg(leg, leg["last_close"], final_m, "TIME")

    gross_pnl = sum(_leg_pnl(l, l["exit_px"]) for l in active_legs)
    total_charges = sum(charges_per_leg_rs * l["lots"] for l in active_legs)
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
                "exit_time": f"{l['exit_min'] // 60:02d}:{l['exit_min'] % 60:02d}",
                "reason": l["exit_reason"],
                "pnl_rs": round(_leg_pnl(l, l["exit_px"]), 0),
            }
            for l in active_legs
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

    # Streaks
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

    # Day of week breakdown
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


def run_stockmock_backtest(
    underlying: str = "NIFTY",
    start_date: str = "2025-01-01",
    end_date: str = "2026-12-08",
    entry_time: str = "09:20",
    exit_time: str = "15:15",
    legs: list[dict[str, Any]] | None = None,
    weekdays: list[str] | None = None,
    expiry_only: bool = False,
    max_dte: int | None = None,
    move_sl_to_cost: bool = False,
    combined_sl_rs: float | None = None,
    combined_target_rs: float | None = None,
    slippage_pct: float = 0.5,
    charges_per_leg_rs: float = 40.0,
    lot_size: int | None = None,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Run a multi-session StockMock-like 1m options backtest on real Parquet data."""
    root = lake_root or _default_lake_root()
    sym = underlying.upper().strip()
    opt_dir = root / "1m" / "nfo" / sym
    if not opt_dir.exists():
        return {"has_data": False, "error": f"No 1m NFO options directory for {sym} at {opt_dir}"}

    legs_cfg = legs or [
        {"action": "SELL", "option_type": "CE", "strike_offset": 0, "lots": 1, "sl_pct": 25},
        {"action": "SELL", "option_type": "PE", "strike_offset": 0, "lots": 1, "sl_pct": 25},
    ]
    step = DEFAULT_STRIKE_STEPS.get(sym, 50.0)
    ls = int(lot_size) if lot_size else DEFAULT_LOT_SIZES.get(sym, 75)
    allowed_days = {d[:3].title() for d in weekdays} if weekdays else None

    # Find relevant expiry files covering [start_date, end_date + 10d]
    end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=10)
    files_with_exp: list[tuple[str, Path]] = []
    for f in sorted(opt_dir.glob("expiry=*.parquet")):
        exp = f.stem.replace("expiry=", "")
        if start_date <= exp <= end_dt.strftime("%Y-%m-%d"):
            files_with_exp.append((exp, f))

    if not files_with_exp:
        return {"has_data": False, "error": f"No expiry parquet files for {sym} in {start_date}..{end_date}"}

    con = duckdb.connect(database=":memory:")
    sessions: list[dict[str, Any]] = []
    seen_dates: set[str] = set()

    # Map each expiry to the nearest trading dates it covers (non-overlapping)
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
            if max_dte is not None and dte > max_dte:
                continue

            res = simulate_session(
                day_df=g,
                trading_date=t_str,
                expiry_date=exp,
                legs_cfg=legs_cfg,
                entry_time=entry_time,
                exit_time=exit_time,
                step=step,
                lot_size=ls,
                move_sl_to_cost=move_sl_to_cost,
                combined_sl_rs=combined_sl_rs,
                combined_target_rs=combined_target_rs,
                slippage_pct=slippage_pct,
                charges_per_leg_rs=charges_per_leg_rs,
            )
            if res is not None:
                sessions.append(res)
                seen_dates.add(t_str)

    if not sessions:
        return {
            "has_data": True,
            "error": "No complete matching sessions found for those filters/dates.",
            "summary": {"total_days": 0},
            "trades": [],
        }

    stats = _aggregate_stats(sessions)
    return {
        "has_data": True,
        "source": f"DuckDB 1m NFO Lake ({sym})",
        "params": {
            "underlying": sym,
            "start_date": start_date,
            "end_date": end_date,
            "entry_time": entry_time,
            "exit_time": exit_time,
            "lot_size": ls,
            "move_sl_to_cost": move_sl_to_cost,
            "combined_sl_rs": combined_sl_rs,
            "combined_target_rs": combined_target_rs,
            "slippage_pct": slippage_pct,
            "charges_per_leg_rs": charges_per_leg_rs,
            "expiry_only": expiry_only,
            "max_dte": max_dte,
            "legs": legs_cfg,
        },
        "summary": stats,
        "trades": sessions[-120:][::-1],  # latest 120 sessions newest-first
    }
