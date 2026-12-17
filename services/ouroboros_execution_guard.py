"""Universal execution-tightening and PnL-leak guardrails for OpenAlgo strategies.

Complements algo-expert's preflight/risk_manager/state modules with:
- Bid-ask spread & liquidity guard
- Smart limit-chase order router (replaces blind MARKET orders)
- Hedge-first multi-leg sequencing with orphan auto-flatten
- Exchange-side SL order verification
- Startup positionbook reconciliation
- Drawdown auto-throttle & EOD slippage / PnL-leak summary
"""
from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd


def _round_tick(price: float, tick_size: float = 0.05) -> float:
    if tick_size <= 0:
        return round(float(price), 2)
    steps = round(float(price) / tick_size)
    return round(steps * tick_size, 4)


def check_spread_guard(
    client: Any,
    symbol: str,
    exchange: str,
    *,
    max_spread_pct: float = 0.5,
) -> tuple[bool, dict[str, Any]]:
    """Verify bid/ask validity and spread <= max_spread_pct (fail-closed)."""
    try:
        resp = client.quotes(symbol=symbol, exchange=exchange)
    except Exception as exc:
        return False, {"reason": f"quotes_error:{exc}", "symbol": symbol}

    if not isinstance(resp, dict) or resp.get("status") != "success":
        return False, {"reason": "quotes_non_success", "resp": resp}

    data = resp.get("data") or {}
    bid = float(data.get("bid") or 0.0)
    ask = float(data.get("ask") or 0.0)
    ltp = float(data.get("ltp") or 0.0)

    if bid <= 0 or ask <= 0 or ask < bid:
        return False, {"reason": "invalid_bid_ask", "bid": bid, "ask": ask, "ltp": ltp}

    mid = (bid + ask) / 2.0
    spread_pct = ((ask - bid) / mid) * 100.0 if mid > 0 else math.inf
    ok = spread_pct <= float(max_spread_pct)
    return ok, {
        "reason": "ok" if ok else "spread_too_wide",
        "bid": bid,
        "ask": ask,
        "ltp": ltp,
        "mid": round(mid, 4),
        "spread_pct": round(spread_pct, 4),
    }


def _extract_order_id(resp: Any) -> str | None:
    if not isinstance(resp, dict) or resp.get("status") != "success":
        return None
    oid = resp.get("orderid") or (resp.get("data") or {}).get("orderid")
    return str(oid) if oid else None


def smart_limit_chase(
    client: Any,
    *,
    strategy: str,
    symbol: str,
    exchange: str,
    action: str,
    qty: int,
    product: str = "MIS",
    max_steps: int = 3,
    step_sec: float = 1.5,
    tick_size: float = 0.05,
    max_slippage_pct: float = 1.0,
    fallback_market: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Place a limit order near bid/ask and chase toward LTP up to max_steps."""
    side = str(action).upper()
    if side not in ("BUY", "SELL") or int(qty) <= 0:
        return {"ok": False, "reason": "invalid_order_params"}

    ok, qinfo = check_spread_guard(client, symbol, exchange, max_spread_pct=max(max_slippage_pct, 0.5))
    if not ok:
        return {"ok": False, "reason": qinfo.get("reason", "spread_guard_failed"), "quote": qinfo}

    ref_price = qinfo["ask"] if side == "BUY" else qinfo["bid"]
    limit_price = _round_tick(ref_price, tick_size)

    place_resp = client.placeorder(
        strategy=strategy,
        symbol=symbol,
        exchange=exchange,
        action=side,
        quantity=int(qty),
        price_type="LIMIT",
        product=product,
        price=limit_price,
    )
    order_id = _extract_order_id(place_resp)
    if not order_id:
        return {"ok": False, "reason": "placeorder_failed", "resp": place_resp}

    last_status = "open"
    fill_price = limit_price
    for step in range(max_steps):
        st_resp = client.orderstatus(order_id=order_id, strategy=strategy)
        st_data = (st_resp or {}).get("data") or {}
        last_status = str(st_data.get("order_status") or "").lower()
        if st_data.get("average_price"):
            fill_price = float(st_data["average_price"])
        if last_status in ("complete", "filled"):
            slip = (fill_price - ref_price) if side == "BUY" else (ref_price - fill_price)
            return {
                "ok": True,
                "order_id": order_id,
                "fill_price": fill_price,
                "ref_price": ref_price,
                "slippage_per_unit": round(slip, 4),
                "steps": step,
            }
        if last_status in ("rejected", "cancelled", "canceled"):
            return {"ok": False, "reason": f"order_{last_status}", "order_id": order_id}

        if step + 1 < max_steps:
            sleep_fn(step_sec)
            # Step 1-2 ticks in the favorable direction without exceeding max_slippage_pct
            delta = tick_size * (step + 1)
            next_price = _round_tick(ref_price + delta if side == "BUY" else ref_price - delta, tick_size)
            slip_pct = abs(next_price - ref_price) / ref_price * 100.0
            if slip_pct <= max_slippage_pct and next_price > 0:
                limit_price = next_price
                client.modifyorder(
                    order_id=order_id,
                    strategy=strategy,
                    symbol=symbol,
                    exchange=exchange,
                    action=side,
                    quantity=int(qty),
                    price_type="LIMIT",
                    product=product,
                    price=limit_price,
                )

    if fallback_market:
        client.modifyorder(
            order_id=order_id,
            strategy=strategy,
            symbol=symbol,
            exchange=exchange,
            action=side,
            quantity=int(qty),
            price_type="MARKET",
            product=product,
            price=0,
        )
        return {"ok": True, "order_id": order_id, "fill_price": limit_price, "ref_price": ref_price, "fallback_market": True}

    client.cancelorder(order_id=order_id, strategy=strategy)
    return {"ok": False, "reason": "chase_timeout_cancelled", "order_id": order_id, "last_status": last_status}


def execute_hedged_legs(
    client: Any,
    legs: list[dict[str, Any]],
    *,
    strategy: str,
    product: str = "MIS",
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute BUY (hedge) legs before SELL (short) legs; auto-flatten filled legs on failure."""
    ordered = sorted(legs, key=lambda l: 0 if str(l.get("action", "")).upper() == "BUY" else 1)
    filled: list[dict[str, Any]] = []
    for leg in ordered:
        res = smart_limit_chase(
            client,
            strategy=strategy,
            symbol=leg["symbol"],
            exchange=leg["exchange"],
            action=leg["action"],
            qty=int(leg["qty"]),
            product=leg.get("product", product),
            fallback_market=bool(leg.get("fallback_market", False)),
            sleep_fn=sleep_fn,
        )
        if not res.get("ok"):
            repairs = []
            for done in reversed(filled):
                rev_action = "SELL" if str(done["action"]).upper() == "BUY" else "BUY"
                rep = client.placeorder(
                    strategy=strategy,
                    symbol=done["symbol"],
                    exchange=done["exchange"],
                    action=rev_action,
                    quantity=int(done["qty"]),
                    price_type="MARKET",
                    product=done.get("product", product),
                )
                repairs.append({"symbol": done["symbol"], "action": rev_action, "resp": rep})
            return {
                "ok": False,
                "failed_leg": leg,
                "reason": res.get("reason"),
                "repaired": True,
                "repairs": repairs,
            }
        filled.append({**leg, "result": res})
    return {"ok": True, "filled": filled}


def verify_exchange_sl(
    client: Any,
    *,
    strategy: str,
    sl_order_id: str,
    timeout_sec: float = 5.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, str]:
    """Confirm an exchange/broker SL order is open or trigger-pending (not rejected)."""
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    last_status = "unknown"
    while True:
        resp = client.orderstatus(order_id=sl_order_id, strategy=strategy)
        data = (resp or {}).get("data") or {}
        last_status = str(data.get("order_status") or "unknown").lower()
        if last_status in ("open", "trigger pending", "pending", "complete"):
            return True, last_status
        if last_status in ("rejected", "cancelled", "canceled"):
            return False, last_status
        if time.monotonic() >= deadline:
            return False, last_status
        sleep_fn(0.5)


def reconcile_startup_positions(
    client: Any,
    expected_net_qty: dict[str, int],
) -> dict[str, Any]:
    """Compare saved strategy net quantities against live OpenAlgo positionbook()."""
    resp = client.positionbook()
    rows = (resp or {}).get("data") or [] if isinstance(resp, dict) else []
    actual: dict[str, int] = {}
    for row in rows:
        sym = str(row.get("symbol") or "").strip().upper()
        if not sym:
            continue
        actual[sym] = actual.get(sym, 0) + int(float(row.get("quantity") or 0))

    mismatches: dict[str, dict[str, int]] = {}
    all_syms = set(expected_net_qty) | set(actual)
    for sym in sorted(all_syms):
        exp_q = int(expected_net_qty.get(sym, 0))
        act_q = int(actual.get(sym, 0))
        if exp_q != act_q:
            mismatches[sym] = {"expected": exp_q, "actual": act_q}

    return {"clean": len(mismatches) == 0, "mismatches": mismatches, "actual": actual}


@dataclass
class DrawdownThrottle:
    """Auto-halve lots on consecutive losses and pause to Analyzer on daily loss limit."""

    max_daily_loss_rs: float
    max_consecutive_losses: int = 3
    base_lots: int = 1
    current_lots: int = field(init=False)
    daily_pnl_rs: float = 0.0
    consecutive_losses: int = 0
    paused_to_analyzer: bool = False

    def __post_init__(self) -> None:
        self.current_lots = max(1, int(self.base_lots))

    def record_trade(self, net_pnl_rs: float) -> dict[str, Any]:
        pnl = float(net_pnl_rs)
        self.daily_pnl_rs += pnl
        if pnl < 0:
            self.consecutive_losses += 1
        elif pnl > 0:
            self.consecutive_losses = 0

        if self.daily_pnl_rs <= -abs(float(self.max_daily_loss_rs)):
            self.paused_to_analyzer = True
            self.current_lots = 0
        elif self.consecutive_losses >= self.max_consecutive_losses and self.current_lots > 1:
            self.current_lots = max(1, self.current_lots // 2)

        return {
            "daily_pnl_rs": round(self.daily_pnl_rs, 2),
            "consecutive_losses": self.consecutive_losses,
            "current_lots": self.current_lots,
            "paused_to_analyzer": self.paused_to_analyzer,
        }


def compute_pnl_leak_summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize gross PnL, charges, net PnL, and execution slippage from trade dicts."""
    gross = 0.0
    charges = 0.0
    slip_rs = 0.0
    for tr in trades:
        gross += float(tr.get("gross_pnl", 0.0) or 0.0)
        charges += float(tr.get("charges", 0.0) or 0.0)
        ref_p = float(tr.get("ref_price", 0.0) or 0.0)
        fill_p = float(tr.get("fill_price", ref_p) or ref_p)
        qty = float(tr.get("qty", 0.0) or 0.0)
        side = str(tr.get("action", "BUY")).upper()
        diff = (fill_p - ref_p) if side == "BUY" else (ref_p - fill_p)
        slip_rs += diff * qty
    net = gross - charges
    return {
        "trades": len(trades),
        "gross_pnl_rs": round(gross, 2),
        "charges_rs": round(charges, 2),
        "net_pnl_rs": round(net, 2),
        "slippage_cost_rs": round(slip_rs, 2),
    }


class SkipFilterTracker:
    """Compare skip-filtered vs unfiltered trading daily and historically (JSONL-backed)."""

    def __init__(self, log_path: str | Path | None = None) -> None:
        self.log_path = Path(log_path) if log_path else None
        self._records: list[dict[str, Any]] = []
        if self.log_path and self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    self._records.append(json.loads(line))

    def _append(self, rec: dict[str, Any]) -> None:
        self._records.append(rec)
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    def record_taken(
        self,
        *,
        trading_date: str,
        strategy: str,
        symbol: str,
        net_pnl_rs: float,
        charges_rs: float = 0.0,
        orders_count: int = 2,
    ) -> None:
        self._append(
            {
                "kind": "taken",
                "trading_date": str(trading_date),
                "strategy": strategy,
                "symbol": symbol,
                "net_pnl_rs": float(net_pnl_rs),
                "charges_rs": float(charges_rs),
                "orders_count": int(orders_count),
            }
        )

    def record_skipped(
        self,
        *,
        trading_date: str,
        strategy: str,
        symbol: str,
        skip_reason: str,
        hypothetical_net_pnl_rs: float,
        est_charges_rs: float = 0.0,
        orders_saved: int = 2,
    ) -> None:
        self._append(
            {
                "kind": "skipped",
                "trading_date": str(trading_date),
                "strategy": strategy,
                "symbol": symbol,
                "skip_reason": skip_reason,
                "net_pnl_rs": float(hypothetical_net_pnl_rs),
                "charges_rs": float(est_charges_rs),
                "orders_saved": int(orders_saved),
            }
        )

    def _summarize(self, recs: list[dict[str, Any]]) -> dict[str, Any]:
        taken_pnl = 0.0
        skipped_hyp_pnl = 0.0
        taken_count = 0
        skipped_count = 0
        orders_saved = 0
        charges_saved = 0.0
        by_reason: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"skipped": 0, "orders_saved": 0, "pnl_saved_rs": 0.0, "charges_saved_rs": 0.0}
        )
        for r in recs:
            if r["kind"] == "taken":
                taken_count += 1
                taken_pnl += float(r["net_pnl_rs"])
            else:
                skipped_count += 1
                hyp = float(r["net_pnl_rs"])
                chg = float(r.get("charges_rs", 0.0))
                ords = int(r.get("orders_saved", 1))
                skipped_hyp_pnl += hyp
                orders_saved += ords
                charges_saved += chg
                bucket = by_reason[r["skip_reason"]]
                bucket["skipped"] += 1
                bucket["orders_saved"] += ords
                bucket["pnl_saved_rs"] += -hyp
                bucket["charges_saved_rs"] += chg

        non_skip_pnl = taken_pnl + skipped_hyp_pnl
        skip_pnl_saved = taken_pnl - non_skip_pnl  # == -skipped_hyp_pnl
        for b in by_reason.values():
            b["pnl_saved_rs"] = round(b["pnl_saved_rs"], 2)
            b["charges_saved_rs"] = round(b["charges_saved_rs"], 2)
        return {
            "taken_trades": taken_count,
            "skipped_trades": skipped_count,
            "orders_saved": orders_saved,
            "charges_saved_rs": round(charges_saved, 2),
            "taken_net_pnl_rs": round(taken_pnl, 2),
            "non_skip_pnl_rs": round(non_skip_pnl, 2),
            "skip_pnl_saved_rs": round(skip_pnl_saved, 2),
            "by_reason": dict(by_reason),
        }

    def daily_report(self, trading_date: str) -> dict[str, Any]:
        day_recs = [r for r in self._records if r["trading_date"] == str(trading_date)]
        return {"trading_date": str(trading_date), **self._summarize(day_recs)}

    def historical_stats(self) -> dict[str, Any]:
        dates = sorted({r["trading_date"] for r in self._records})
        days_saved = sum(1 for d in dates if self.daily_report(d)["skip_pnl_saved_rs"] > 0)
        return {
            "total_days": len(dates),
            "days_skip_helped": days_saved,
            **self._summarize(self._records),
        }


def _align_strategy_pnls(daily_pnl_by_strategy: dict[str, Any]) -> pd.DataFrame:
    """Normalize {strategy: {date: pnl} | list[pnl]} into an aligned float DataFrame."""
    if not daily_pnl_by_strategy:
        return pd.DataFrame()
    series_map: dict[str, pd.Series] = {}
    for name, vals in daily_pnl_by_strategy.items():
        if isinstance(vals, dict):
            series_map[name] = pd.Series(vals, dtype=float)
        else:
            series_map[name] = pd.Series(list(vals), dtype=float)
    df = pd.DataFrame(series_map).fillna(0.0)
    return df


def compute_strategy_correlation(
    daily_pnl_by_strategy: dict[str, Any],
    *,
    high_corr_threshold: float = 0.7,
) -> dict[str, Any]:
    """Compute pairwise daily-PnL Pearson correlation matrix and flag crowded pairs."""
    df = _align_strategy_pnls(daily_pnl_by_strategy)
    if df.empty or df.shape[1] == 0:
        return {"strategies": [], "matrix": {}, "high_overlap_pairs": []}

    corr = df.corr().fillna(0.0)
    names = list(corr.columns)
    matrix = {
        s1: {s2: round(float(corr.loc[s1, s2]), 4) for s2 in names}
        for s1 in names
    }
    high_pairs: list[dict[str, Any]] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            c = float(corr.iloc[i, j])
            if abs(c) >= float(high_corr_threshold):
                high_pairs.append({"a": names[i], "b": names[j], "corr": round(c, 4)})
    return {"strategies": names, "matrix": matrix, "high_overlap_pairs": high_pairs}


def optimize_strategy_multipliers(
    daily_pnl_by_strategy: dict[str, Any],
    *,
    max_total_lots: int = 10,
    max_lots_per_strategy: int = 4,
    min_lots_per_strategy: int = 0,
    target_daily_vol_rs: float | None = None,
) -> dict[str, Any]:
    """Recommend integer lot multipliers per strategy using edge-weighted, correlation-penalized inverse volatility."""
    df = _align_strategy_pnls(daily_pnl_by_strategy)
    if df.empty or df.shape[1] == 0:
        return {"multipliers": {}, "portfolio_daily_vol_rs": 0.0, "expected_daily_pnl_rs": 0.0, "portfolio_sharpe": 0.0}

    names = list(df.columns)
    corr_info = compute_strategy_correlation(daily_pnl_by_strategy)
    corr_mat = corr_info["matrix"]

    raw_scores: dict[str, float] = {}
    for s in names:
        arr = df[s].to_numpy(dtype=float)
        mean = float(np.mean(arr))
        vol = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
        if vol <= 0 or mean <= 0:
            raw_scores[s] = 0.0
            continue
        others = [max(0.0, float(corr_mat[s][o])) for o in names if o != s]
        avg_pos_corr = float(np.mean(others)) if others else 0.0
        # Penalize correlated overlap and scale by Sharpe / vol (risk-parity tilt)
        raw_scores[s] = (mean / (vol * vol)) / (1.0 + avg_pos_corr)

    total_score = sum(raw_scores.values())
    mults: dict[str, int] = {s: int(min_lots_per_strategy) for s in names}
    budget = max(0, int(max_total_lots) - sum(mults.values()))

    if total_score > 0 and budget > 0:
        # Allocate integer lots proportionally to raw_scores, respecting max_lots_per_strategy
        remaining = budget
        frac_order = sorted(names, key=lambda s: raw_scores[s], reverse=True)
        for s in frac_order:
            if remaining <= 0:
                break
            share = int(round((raw_scores[s] / total_score) * budget))
            cap = max(0, int(max_lots_per_strategy) - mults[s])
            add = min(share, cap, remaining)
            mults[s] += add
            remaining -= add
        for s in frac_order:
            if remaining <= 0:
                break
            if raw_scores[s] > 0 and mults[s] < max_lots_per_strategy:
                mults[s] += 1
                remaining -= 1

    # Optional volatility ceiling scaling
    weights = np.array([mults[s] for s in names], dtype=float)
    port_pnl = df.to_numpy(dtype=float) @ weights
    port_vol = float(np.std(port_pnl, ddof=1)) if len(port_pnl) > 1 else 0.0
    if target_daily_vol_rs and port_vol > float(target_daily_vol_rs) and port_vol > 0:
        scale = float(target_daily_vol_rs) / port_vol
        for s in names:
            mults[s] = max(int(min_lots_per_strategy), int(math.floor(mults[s] * scale)))
        weights = np.array([mults[s] for s in names], dtype=float)
        port_pnl = df.to_numpy(dtype=float) @ weights
        port_vol = float(np.std(port_pnl, ddof=1)) if len(port_pnl) > 1 else 0.0

    exp_pnl = float(np.mean(port_pnl)) if len(port_pnl) else 0.0
    sharpe = (exp_pnl / port_vol * math.sqrt(252.0)) if port_vol > 0 else 0.0
    return {
        "multipliers": mults,
        "expected_daily_pnl_rs": round(exp_pnl, 2),
        "portfolio_daily_vol_rs": round(port_vol, 2),
        "portfolio_sharpe": round(sharpe, 2),
        "correlation": corr_info,
    }


def compute_quant_tearsheet(
    daily_pnls: dict[str, float] | list[float],
    *,
    initial_capital_rs: float = 1_000_000.0,
) -> dict[str, Any]:
    """Compute quant metrics (Sharpe, Sortino, Calmar, Omega, VaR/CVaR, Ulcer) and chart series."""
    if isinstance(daily_pnls, dict):
        items = sorted((str(k), float(v)) for k, v in daily_pnls.items())
    else:
        items = [(f"D{i + 1}", float(v)) for i, v in enumerate(daily_pnls)]

    if not items:
        return {"metrics": {}, "charts": {"equity_curve": [], "drawdown_curve": [], "rolling_sharpe_20d": [], "monthly_heatmap": {}}}

    dates = [d for d, _ in items]
    pnls = np.array([v for _, v in items], dtype=float)
    cap = float(initial_capital_rs)
    equity = cap + np.cumsum(pnls)
    peaks = np.maximum.accumulate(np.insert(equity, 0, cap))[1:]
    dd_rs = equity - peaks
    dd_pct = np.where(peaks > 0, (dd_rs / peaks) * 100.0, 0.0)

    rets = pnls / np.maximum(np.insert(equity[:-1], 0, cap), 1.0)
    mean_r = float(np.mean(rets))
    std_r = float(np.std(rets, ddof=1)) if len(rets) > 1 else 0.0
    down_r = rets[rets < 0]
    down_std = float(np.sqrt(np.mean(down_r ** 2))) if len(down_r) > 0 else 0.0

    sharpe = (mean_r / std_r * math.sqrt(252.0)) if std_r > 0 else 0.0
    sortino = (mean_r / down_std * math.sqrt(252.0)) if down_std > 0 else 0.0

    total_ret_rs = float(np.sum(pnls))
    years = max(len(pnls) / 252.0, 1.0 / 252.0)
    end_eq = float(equity[-1])
    cagr_pct = (((end_eq / cap) ** (1.0 / years) - 1.0) * 100.0) if (cap > 0 and end_eq > 0) else -100.0
    max_dd_rs = float(np.min(dd_rs))
    max_dd_pct = float(np.min(dd_pct))
    calmar = (cagr_pct / abs(max_dd_pct)) if max_dd_pct < 0 else 0.0

    gains = float(np.sum(pnls[pnls > 0]))
    losses = float(abs(np.sum(pnls[pnls < 0])))
    omega = (gains / losses) if losses > 0 else (float("inf") if gains > 0 else 0.0)
    profit_factor = omega

    wins = pnls[pnls > 0]
    losers = pnls[pnls < 0]
    win_rate = (len(wins) / len(pnls)) * 100.0
    avg_win = float(np.mean(wins)) if len(wins) else 0.0
    avg_loss = float(abs(np.mean(losers))) if len(losers) else 0.0
    payoff = (avg_win / avg_loss) if avg_loss > 0 else 0.0
    expectancy = float(np.mean(pnls))

    p95 = float(np.percentile(pnls, 95))
    p05 = float(np.percentile(pnls, 5))
    tail_ratio = (p95 / abs(p05)) if p05 < 0 else 0.0
    var_95 = p05
    tail_vals = pnls[pnls <= p05]
    cvar_95 = float(np.mean(tail_vals)) if len(tail_vals) else p05
    ulcer_index = float(np.sqrt(np.mean(dd_pct ** 2)))

    # Longest drawdown duration in days/bars
    longest_dd, cur_dd = 0, 0
    for d in dd_rs:
        if d < 0:
            cur_dd += 1
            longest_dd = max(longest_dd, cur_dd)
        else:
            cur_dd = 0

    # Chart series
    equity_curve = [
        {"date": dates[i], "equity": round(float(equity[i]), 2), "pnl": round(float(pnls[i]), 2)}
        for i in range(len(dates))
    ]
    drawdown_curve = [
        {"date": dates[i], "dd_rs": round(float(dd_rs[i]), 2), "dd_pct": round(float(dd_pct[i]), 3)}
        for i in range(len(dates))
    ]
    rolling_sharpe = []
    for i in range(19, len(rets)):
        w = rets[i - 19 : i + 1]
        ws = float(np.std(w, ddof=1))
        rs = (float(np.mean(w)) / ws * math.sqrt(252.0)) if ws > 0 else 0.0
        rolling_sharpe.append({"date": dates[i], "sharpe": round(rs, 2)})

    monthly_heatmap: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for d, v in items:
        if len(d) >= 7 and d[4] == "-":
            monthly_heatmap[d[:4]][d[5:7]] += v
    heatmap_clean = {
        yr: {mo: round(val, 2) for mo, val in mos.items()}
        for yr, mos in monthly_heatmap.items()
    }

    return {
        "metrics": {
            "days": len(pnls),
            "total_return_rs": round(total_ret_rs, 2),
            "cagr_pct": round(cagr_pct, 2),
            "sharpe": round(sharpe, 2),
            "sortino": round(sortino, 2),
            "calmar": round(calmar, 2),
            "omega_ratio": round(omega, 2) if math.isfinite(omega) else None,
            "profit_factor": round(profit_factor, 2) if math.isfinite(profit_factor) else None,
            "win_rate_pct": round(win_rate, 1),
            "payoff_ratio": round(payoff, 2),
            "expectancy_rs": round(expectancy, 2),
            "max_drawdown_rs": round(max_dd_rs, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "longest_dd_days": longest_dd,
            "ulcer_index": round(ulcer_index, 3),
            "tail_ratio": round(tail_ratio, 2),
            "var_95_rs": round(var_95, 2),
            "cvar_95_rs": round(cvar_95, 2),
        },
        "charts": {
            "equity_curve": equity_curve,
            "drawdown_curve": drawdown_curve,
            "rolling_sharpe_20d": rolling_sharpe,
            "monthly_heatmap": heatmap_clean,
        },
    }
