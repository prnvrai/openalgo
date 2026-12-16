"""Ouroboros Research Engine Service (native OpenAlgo integration).

Queries the normalized Parquet lake (F:\\OuroborosData\\normalized) and Track A
intraday Parquet partitions (F:\\openalgo-trial\\track-a\\data, data_mcx) in-process
via DuckDB. Read-only: never modifies lake files or places live orders.
"""
from __future__ import annotations

import json
import math
import os
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd


def _paths() -> dict[str, Path]:
    return {
        "lake": Path(os.getenv("OUROBOROS_DATA_DIR", r"F:\OuroborosData\normalized")),
        "tracka": Path(os.getenv("TRACKA_DATA_DIR", r"F:\openalgo-trial\track-a\data")),
        "mcx": Path(os.getenv("TRACKA_MCX_DIR", r"F:\openalgo-trial\track-a\data_mcx")),
        "bse_manifest": Path(
            os.getenv("BSE_BHAVCOPY_MANIFEST", r"F:\openalgo-trial\track-a\bse_bhavcopy_manifest.jsonl")
        ),
    }


def _count_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "total": 0, "ok": 0, "no_data": 0, "errors": 0}
    counts: Counter[str] = Counter()
    total = 0
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            total += 1
            note = obj.get("status_note") or obj.get("result") or obj.get("status") or "ok"
            if note in ("ok", "done"):
                counts["ok"] += 1
            elif note in ("no_data", "validation_error"):
                counts["no_data"] += 1
            else:
                counts["errors"] += 1
    return {
        "exists": True,
        "total": total,
        "ok": counts["ok"],
        "no_data": counts["no_data"],
        "errors": counts["errors"],
    }


def get_overview() -> dict[str, Any]:
    """Return live inventory of OuroborosData, Track A P1/TA6, MCX, and BSE bhavcopy."""
    p = _paths()
    lake = p["lake"]
    segments: dict[str, int] = {}
    if lake.exists():
        for seg in ("cash", "derivatives", "index"):
            seg_dir = lake / seg
            segments[seg] = sum(1 for _ in seg_dir.rglob("*.parquet")) if seg_dir.exists() else 0

    tracka_parquets = sum(1 for _ in p["tracka"].rglob("*.parquet")) if p["tracka"].exists() else 0
    mcx_parquets = sum(1 for _ in p["mcx"].rglob("*.parquet")) if p["mcx"].exists() else 0

    return {
        "lake": {"path": str(lake), "exists": lake.exists(), "parquet_files": segments},
        "tracka": {
            "path": str(p["tracka"]),
            "parquet_files": tracka_parquets,
            "manifest": _count_manifest(p["tracka"] / "manifest.jsonl"),
        },
        "mcx": {
            "path": str(p["mcx"]),
            "parquet_files": mcx_parquets,
            "manifest": _count_manifest(p["mcx"] / "manifest.jsonl"),
            "verified": False,
        },
        "bse_bhavcopy": _count_manifest(p["bse_manifest"]),
    }


def _load_index_df(symbol: str) -> pd.DataFrame:
    p = _paths()
    lake = p["lake"]
    sym = symbol.strip().upper()
    exchange = "BSE" if sym in ("SENSEX", "BANKEX") else "NSE"
    idx_dir = lake / "index" / exchange
    if not idx_dir.exists():
        return pd.DataFrame()
    glob_path = (idx_dir / "*.parquet").as_posix()
    con = duckdb.connect(":memory:")
    try:
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{glob_path}')").fetchall()]
        date_col = "date" if "date" in cols else ("trading_date" if "trading_date" in cols else None)
        sym_col = "symbol" if "symbol" in cols else ("index_name" if "index_name" in cols else None)
        if not date_col or not sym_col:
            return pd.DataFrame()
        df = con.execute(
            f"""
            SELECT CAST({date_col} AS DATE) AS dt,
                   CAST(open AS DOUBLE) AS open,
                   CAST(high AS DOUBLE) AS high,
                   CAST(low AS DOUBLE) AS low,
                   CAST(close AS DOUBLE) AS close
            FROM read_parquet('{glob_path}')
            WHERE upper({sym_col}) = ?
            ORDER BY dt ASC
            """,
            [sym],
        ).df()
    finally:
        con.close()

    if df.empty:
        return df

    df = df.drop_duplicates(subset=["dt"]).sort_values("dt").reset_index(drop=True)
    log_ret = np.log(df["close"] / df["close"].shift(1))
    df["roc_20"] = (df["close"] / df["close"].shift(20) - 1.0) * 100.0
    df["hv_20"] = log_ret.rolling(20).std() * math.sqrt(252.0) * 100.0
    df["hv_250"] = log_ret.rolling(250).std() * math.sqrt(252.0) * 100.0
    df["hv_ratio"] = np.where(df["hv_250"] > 0, df["hv_20"] / df["hv_250"], np.nan)
    hi20 = df["high"].rolling(20).max()
    lo20 = df["low"].rolling(20).min()
    span20 = hi20 - lo20
    df["range_20_pos"] = np.where(span20 > 0, (df["close"] - lo20) / span20 * 100.0, np.nan)

    def _regime(row: pd.Series) -> str:
        hr = row["hv_ratio"]
        roc = row["roc_20"]
        if pd.isna(hr) or pd.isna(roc):
            return "insufficient_history"
        if hr < 1.0 and roc > 0:
            return "quiet_bull"
        if hr < 1.0 and roc <= 0:
            return "quiet_bear"
        return "volatile"

    df["regime"] = df.apply(_regime, axis=1)
    return df


def get_index_sheet(symbol: str = "NIFTY", limit: int = 60) -> dict[str, Any]:
    """Return recent Index Sheet rows with EOD OHLC, ROC(20), HV20/HV250, and regime."""
    df = _load_index_df(symbol)
    if df.empty:
        return {"symbol": symbol.upper(), "rows": [], "total_days": 0}

    tail = df.tail(max(1, min(int(limit), 500))).iloc[::-1]
    rows = []
    for _, r in tail.iterrows():
        rows.append(
            {
                "date": str(r["dt"])[:10],
                "open": round(float(r["open"]), 2),
                "high": round(float(r["high"]), 2),
                "low": round(float(r["low"]), 2),
                "close": round(float(r["close"]), 2),
                "roc_20": None if pd.isna(r["roc_20"]) else round(float(r["roc_20"]), 2),
                "hv_20": None if pd.isna(r["hv_20"]) else round(float(r["hv_20"]), 2),
                "hv_250": None if pd.isna(r["hv_250"]) else round(float(r["hv_250"]), 2),
                "hv_ratio": None if pd.isna(r["hv_ratio"]) else round(float(r["hv_ratio"]), 3),
                "range_20_pos": None if pd.isna(r["range_20_pos"]) else round(float(r["range_20_pos"]), 1),
                "regime": str(r["regime"]),
            }
        )
    return {"symbol": symbol.upper(), "rows": rows, "total_days": int(len(df))}


def evaluate_workbench(
    symbol: str = "NIFTY",
    hv_ratio_max: float = 1.0,
    roc_min: float = 0.0,
    horizon_days: int = 5,
    num_tests: int = 1,
) -> dict[str, Any]:
    """Evaluate pattern filter against Ouroboros Sample Gate (N>=25) and Validation Gate."""
    df = _load_index_df(symbol)
    if df.empty:
        return {"verdict": "STAND_ASIDE", "reason": "no_index_data", "n": 0}

    h = max(1, min(int(horizon_days), 60))
    df["fwd_ret"] = (df["close"].shift(-h) / df["close"] - 1.0) * 100.0
    mask = (
        df["hv_ratio"].notna()
        & df["roc_20"].notna()
        & df["fwd_ret"].notna()
        & (df["hv_ratio"] <= float(hv_ratio_max))
        & (df["roc_20"] >= float(roc_min))
    )
    matched = df.loc[mask].copy()
    n = int(len(matched))
    if n == 0:
        return {"verdict": "STAND_ASIDE", "reason": "zero_matches", "n": 0}

    rets = matched["fwd_ret"].to_numpy(dtype=float)
    mean_ret = float(np.mean(rets))
    std_ret = float(np.std(rets, ddof=1)) if n > 1 else 0.0
    win_rate = float(np.mean(rets > 0) * 100.0)
    t_stat = (mean_ret / (std_ret / math.sqrt(n))) if (n > 1 and std_ret > 0) else 0.0
    # Two-sided normal approximation for large N; conservative fallback for small N
    p_value = math.erfc(abs(t_stat) / math.sqrt(2.0)) if t_stat != 0 else 1.0

    matched["year"] = pd.to_datetime(matched["dt"]).dt.year
    yearly = matched.groupby("year")["fwd_ret"].agg(["count", "mean"]).reset_index()
    positive_years = int((yearly["mean"] > 0).sum())
    total_years = int(len(yearly))

    sample_gate = n >= 25
    inv_p = (1.0 / p_value) if p_value > 0 else float("inf")
    validation_gate = inv_p >= (20.0 * max(1, int(num_tests))) and mean_ret > 0
    loyo_gate = total_years >= 2 and (positive_years / total_years) >= 0.6

    reasons = []
    if not sample_gate:
        reasons.append(f"sample_gate_failed (N={n} < 25)")
    if not validation_gate:
        reasons.append(f"validation_gate_failed (1/p={inv_p:.1f} < {20 * max(1, int(num_tests))})")
    if not loyo_gate:
        reasons.append(f"year_consistency_low ({positive_years}/{total_years} positive)")

    verdict = "PASS" if (sample_gate and validation_gate and loyo_gate) else "STAND_ASIDE"
    return {
        "symbol": symbol.upper(),
        "verdict": verdict,
        "reasons": reasons,
        "n": n,
        "horizon_days": h,
        "mean_return_pct": round(mean_ret, 3),
        "win_rate_pct": round(win_rate, 1),
        "t_stat": round(t_stat, 2),
        "p_value": round(p_value, 6),
        "sample_gate": sample_gate,
        "validation_gate": validation_gate,
        "loyo_gate": loyo_gate,
        "positive_years": f"{positive_years}/{total_years}",
    }


def get_options_lab_coverage() -> dict[str, Any]:
    """List available Track A & MCX underlying directories and sample parquet partitions."""
    p = _paths()
    datasets: list[dict[str, Any]] = []
    for label, base in (("tracka", p["tracka"]), ("mcx", p["mcx"])):
        if not base.exists():
            continue
        for ex_dir in sorted(d for d in base.iterdir() if d.is_dir() and not d.name.startswith("_")):
            for u_dir in sorted(d for d in ex_dir.iterdir() if d.is_dir()):
                files = sorted(u_dir.glob("*.parquet"))
                if files:
                    datasets.append(
                        {
                            "dataset": label,
                            "exchange": ex_dir.name,
                            "underlying": u_dir.name,
                            "files": len(files),
                            "sample_file": files[-1].name,
                        }
                    )
    return {"datasets": datasets}


def query_options_lab(
    dataset: str, exchange: str, underlying: str, limit: int = 100
) -> dict[str, Any]:
    """Query recent 1-min option/future bars for an underlying from Track A / MCX Parquet."""
    p = _paths()
    base = p["mcx"] if dataset == "mcx" else p["tracka"]
    u_dir = base / exchange.upper() / underlying.upper()
    if not u_dir.exists():
        return {"rows": [], "error": f"not_found: {u_dir}"}
    files = sorted(u_dir.glob("*.parquet"))
    if not files:
        return {"rows": [], "error": "no_parquet_files"}
    target = files[-1].as_posix()
    con = duckdb.connect(":memory:")
    try:
        df = con.execute(
            f"""
            SELECT symbol, instrument_type, CAST(expiry_date AS VARCHAR) AS expiry_date,
                   strike, option_type, CAST(trading_date AS VARCHAR) AS trading_date,
                   ts_epoch_ms, open, high, low, close, volume, open_interest
            FROM read_parquet('{target}')
            ORDER BY ts_epoch_ms DESC
            LIMIT ?
            """,
            [max(1, min(int(limit), 500))],
        ).df()
    finally:
        con.close()

    rows = df.where(pd.notna(df), None).to_dict("records")
    return {"file": files[-1].name, "rows": rows}
