"""Ouroboros Market Mood Index (MMI) service.

Computes a transparent 0-100 Indian equity sentiment index directly from the
local DuckDB/Parquet EOD lake (no external scraping or third-party APIs).

Components (rolling 252-trading-day percentile rank, auto-renormalized if any
component is unavailable on a given date):
  - Trend (25%): Nifty 50 distance vs 200-DMA
  - Momentum (20%): Nifty 50 14-day RSI
  - Volatility / Fear (20%): India VIX inverted (lower VIX = higher greed)
  - Market Breadth (15%): 5-day SMA of % NSE EQ stocks advancing
  - Valuation (10%): Nifty 50 P/E inverted (lower P/E = less overheated)
  - Risk-On vs Gold (10%): 20-day return spread (Nifty 50 - MCX Gold futures)

Read-only with respect to the data lake. Caches the computed JSON payload under
`db/ouroboros_mmi_cache.json` (overridable via `OUROBOROS_MMI_CACHE_PATH`) so
dashboard reads are instant and the compact snapshot can also be copied to a VM
without mounting the full Parquet archive.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

COMPONENT_WEIGHTS: dict[str, float] = {
    "trend": 0.25,
    "momentum": 0.20,
    "volatility": 0.20,
    "breadth": 0.15,
    "valuation": 0.10,
    "risk_on_gold": 0.10,
}

COMPONENT_META: dict[str, dict[str, str]] = {
    "trend": {
        "label": "Trend",
        "description": "Nifty 50 distance vs 200-DMA (252d percentile)",
    },
    "momentum": {
        "label": "Momentum",
        "description": "Nifty 50 14-day RSI (0-100 Wilder strength)",
    },
    "volatility": {
        "label": "Volatility (Fear)",
        "description": "India VIX inverted (252d percentile; lower VIX = greed)",
    },
    "breadth": {
        "label": "Market Breadth",
        "description": "5-day avg % of NSE EQ stocks closing higher",
    },
    "valuation": {
        "label": "Valuation",
        "description": "Nifty 50 P/E inverted (252d percentile; cheaper = higher)",
    },
    "risk_on_gold": {
        "label": "Risk-On vs Gold",
        "description": "20-day Nifty 50 minus MCX Gold return (252d percentile)",
    },
}

ZONES: list[tuple[str, float, float, str]] = [
    ("Extreme Fear", 0.0, 20.0, "#ef4444"),
    ("Fear", 20.0, 40.0, "#f97316"),
    ("Neutral", 40.0, 60.0, "#eab308"),
    ("Greed", 60.0, 80.0, "#84cc16"),
    ("Extreme Greed", 80.0, 100.01, "#22c55e"),
]


def _default_lake_root() -> Path:
    return Path(os.getenv("OUROBOROS_LAKE_ROOT", r"F:\OuroborosData\lake"))


def _default_cache_path() -> Path:
    override = os.getenv("OUROBOROS_MMI_CACHE_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "db" / "ouroboros_mmi_cache.json"


def classify_mmi_zone(score: float) -> str:
    """Map a 0-100 MMI score to its sentiment zone label."""
    s = max(0.0, min(100.0, float(score)))
    for label, lo, hi, _color in ZONES:
        if lo <= s < hi:
            return label
    return "Extreme Greed"


def _rolling_percentile_0_100(series: pd.Series, window: int = 252, min_periods: int = 60) -> pd.Series:
    """Rolling percentile rank scaled to [0, 100] with zero look-ahead."""
    def _rank_last(arr: np.ndarray) -> float:
        valid = arr[~np.isnan(arr)]
        if len(valid) == 0:
            return np.nan
        last = arr[-1]
        if np.isnan(last):
            return np.nan
        if len(valid) == 1:
            return 50.0
        return float((np.sum(valid <= last) - 1) / (len(valid) - 1) * 100.0)

    return series.rolling(window=window, min_periods=min_periods).apply(_rank_last, raw=True)


def _wilder_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.clip(0.0, 100.0)


def compute_mmi_frame(
    nifty_df: pd.DataFrame,
    vix_df: pd.DataFrame | None = None,
    breadth_df: pd.DataFrame | None = None,
    gold_df: pd.DataFrame | None = None,
    window: int = 252,
) -> pd.DataFrame:
    """Compute daily MMI scores and component sub-scores from aligned EOD frames.

    Expected input columns:
      - nifty_df: `date`, `close`, optional `pe`
      - vix_df: `date`, `vix_close`
      - breadth_df: `date`, `adv_pct` (0-100)
      - gold_df: `date`, `gold_close`
    """
    if nifty_df.empty:
        return pd.DataFrame()

    df = nifty_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    if "pe" in df.columns:
        df["pe"] = pd.to_numeric(df["pe"], errors="coerce")
    else:
        df["pe"] = np.nan

    if vix_df is not None and not vix_df.empty:
        v = vix_df.copy()
        v["date"] = pd.to_datetime(v["date"])
        v = v.sort_values("date").drop_duplicates("date", keep="last")
        v["vix_close"] = pd.to_numeric(v["vix_close"], errors="coerce")
        df = df.merge(v[["date", "vix_close"]], on="date", how="left")
    else:
        df["vix_close"] = np.nan

    if breadth_df is not None and not breadth_df.empty:
        b = breadth_df.copy()
        b["date"] = pd.to_datetime(b["date"])
        b = b.sort_values("date").drop_duplicates("date", keep="last")
        b["adv_pct"] = pd.to_numeric(b["adv_pct"], errors="coerce")
        df = df.merge(b[["date", "adv_pct"]], on="date", how="left")
    else:
        df["adv_pct"] = np.nan

    if gold_df is not None and not gold_df.empty:
        g = gold_df.copy()
        g["date"] = pd.to_datetime(g["date"])
        g = g.sort_values("date").drop_duplicates("date", keep="last")
        g["gold_close"] = pd.to_numeric(g["gold_close"], errors="coerce")
        df = df.merge(g[["date", "gold_close"]], on="date", how="left")
        df["gold_close"] = df["gold_close"].ffill(limit=5)
    else:
        df["gold_close"] = np.nan

    # 1. Trend: distance of Nifty 50 from 200-DMA
    dma_200 = df["close"].rolling(200, min_periods=60).mean()
    df["raw_trend_pct"] = (df["close"] / dma_200 - 1.0) * 100.0
    df["score_trend"] = _rolling_percentile_0_100(df["raw_trend_pct"], window=window)

    # 2. Momentum: 14-day Wilder RSI (already bounded 0-100)
    df["raw_rsi_14"] = _wilder_rsi(df["close"], 14)
    df["score_momentum"] = df["raw_rsi_14"]

    # 3. Volatility / Fear: India VIX inverted
    df["raw_vix"] = df["vix_close"]
    df["score_volatility"] = 100.0 - _rolling_percentile_0_100(df["raw_vix"], window=window)

    # 4. Market Breadth: 5-day SMA of % NSE EQ stocks advancing
    df["raw_breadth_pct"] = df["adv_pct"].rolling(5, min_periods=1).mean()
    df["score_breadth"] = df["raw_breadth_pct"].clip(0.0, 100.0)

    # 5. Valuation: Nifty 50 P/E inverted
    df["raw_pe"] = df["pe"].where(df["pe"] > 0)
    df["score_valuation"] = 100.0 - _rolling_percentile_0_100(df["raw_pe"], window=window)

    # 6. Risk-On vs Gold: 20-day return spread (Nifty 50 - MCX Gold)
    nifty_ret20 = df["close"].pct_change(20) * 100.0
    gold_ret20 = df["gold_close"].pct_change(20) * 100.0
    df["raw_risk_on_gold_pct"] = nifty_ret20 - gold_ret20
    df["score_risk_on_gold"] = _rolling_percentile_0_100(df["raw_risk_on_gold_pct"], window=window)

    # Weighted composite with automatic renormalization across available scores
    score_cols = {k: f"score_{k}" for k in COMPONENT_WEIGHTS}
    weighted_sum = pd.Series(0.0, index=df.index)
    weight_total = pd.Series(0.0, index=df.index)
    for key, col in score_cols.items():
        w = COMPONENT_WEIGHTS[key]
        valid = df[col].notna()
        weighted_sum = weighted_sum + df[col].fillna(0.0) * w * valid.astype(float)
        weight_total = weight_total + w * valid.astype(float)

    df["mmi"] = np.where(weight_total > 0, weighted_sum / weight_total, np.nan)
    df["mmi"] = pd.Series(df["mmi"], index=df.index).clip(0.0, 100.0)
    df["zone"] = df["mmi"].apply(lambda x: classify_mmi_zone(x) if pd.notna(x) else None)
    return df


def compute_zone_forward_returns(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Compute historical forward Nifty 50 returns by MMI zone."""
    if df.empty or "mmi" not in df.columns:
        return []
    work = df[["date", "close", "mmi", "zone"]].dropna(subset=["close", "mmi", "zone"]).copy()
    horizons = [("1M", 21), ("3M", 63), ("6M", 126), ("12M", 252)]
    for label, bars in horizons:
        work[f"fwd_{label}"] = (work["close"].shift(-bars) / work["close"] - 1.0) * 100.0

    results: list[dict[str, Any]] = []
    for zone_label, lo, hi, color in ZONES:
        sub = work[work["zone"] == zone_label]
        row: dict[str, Any] = {
            "zone": zone_label,
            "range": f"{int(lo)}-{int(min(hi, 100))}",
            "color": color,
            "days": int(len(sub)),
            "pct_of_time": round(float(len(sub) / len(work) * 100.0), 1) if len(work) else 0.0,
            "horizons": {},
        }
        for label, _bars in horizons:
            vals = sub[f"fwd_{label}"].dropna()
            if len(vals) == 0:
                row["horizons"][label] = {"avg_return_pct": None, "win_rate_pct": None, "n": 0}
            else:
                row["horizons"][label] = {
                    "avg_return_pct": round(float(vals.mean()), 2),
                    "win_rate_pct": round(float((vals > 0).mean() * 100.0), 1),
                    "n": int(len(vals)),
                }
        results.append(row)
    return results


def _load_index_data(con: duckdb.DuckDBPyConnection, lake_root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    hist_glob = (lake_root / "eod" / "index_eod" / "year=*.parquet").as_posix()
    daily_glob = (lake_root / "daily" / "eod" / "index_eod" / "*.parquet").as_posix()

    frames: list[pd.DataFrame] = []
    if list((lake_root / "eod" / "index_eod").glob("year=*.parquet")):
        q_hist = f"""
            SELECT
                CAST(trading_date AS DATE) AS date,
                lower(trim(index_name)) AS idx,
                TRY_CAST(close AS DOUBLE) AS close,
                TRY_CAST(pe AS DOUBLE) AS pe
            FROM read_parquet('{hist_glob}', union_by_name=true)
            WHERE lower(trim(index_name)) IN ('nifty 50', 'india vix')
              AND trading_date IS NOT NULL
        """
        frames.append(con.execute(q_hist).df())

    if list((lake_root / "daily" / "eod" / "index_eod").glob("*.parquet")):
        q_daily = f"""
            SELECT
                COALESCE(
                    TRY_STRPTIME(CAST("Index Date" AS VARCHAR), '%d-%m-%Y'),
                    TRY_CAST("Index Date" AS DATE)
                )::DATE AS date,
                lower(trim(CAST("Index Name" AS VARCHAR))) AS idx,
                TRY_CAST("Closing Index Value" AS DOUBLE) AS close,
                TRY_CAST("P/E" AS DOUBLE) AS pe
            FROM read_parquet('{daily_glob}', union_by_name=true)
            WHERE lower(trim(CAST("Index Name" AS VARCHAR))) IN ('nifty 50', 'india vix')
        """
        frames.append(con.execute(q_daily).df())

    if not frames:
        return pd.DataFrame(), pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True).dropna(subset=["date", "close"])
    nifty = combined[combined["idx"] == "nifty 50"][["date", "close", "pe"]].copy()
    vix = combined[combined["idx"] == "india vix"][["date", "close"]].rename(columns={"close": "vix_close"}).copy()
    return nifty, vix


def _load_breadth_data(con: duckdb.DuckDBPyConnection, lake_root: Path, start_year: int = 2015) -> pd.DataFrame:
    cash_dir = lake_root / "eod" / "cash" / "NSE"
    daily_dir = lake_root / "daily" / "eod" / "nse"
    frames: list[pd.DataFrame] = []

    hist_files = [
        p for p in sorted(cash_dir.glob("*.parquet"))
        if len(p.stem) >= 4 and p.stem[:4].isdigit() and int(p.stem[:4]) >= start_year
    ] if cash_dir.exists() else []

    if hist_files:
        file_list = ", ".join(f"'{p.as_posix()}'" for p in hist_files)
        q_hist = f"""
            SELECT
                TRY_CAST(trading_date AS DATE) AS date,
                100.0 * AVG(CASE WHEN close > previous_close THEN 1.0 ELSE 0.0 END) AS adv_pct,
                COUNT(*) AS stock_count
            FROM read_parquet([{file_list}], union_by_name=true)
            WHERE previous_close > 0
              AND close > 0
            GROUP BY 1
            HAVING COUNT(*) >= 100
        """
        frames.append(con.execute(q_hist).df())

    if daily_dir.exists() and list(daily_dir.glob("*.parquet")):
        daily_glob = (daily_dir / "*.parquet").as_posix()
        q_daily = f"""
            SELECT
                TRY_CAST(TradDt AS DATE) AS date,
                100.0 * AVG(CASE WHEN ClsPric > PrvsClsgPric THEN 1.0 ELSE 0.0 END) AS adv_pct,
                COUNT(*) AS stock_count
            FROM read_parquet('{daily_glob}', union_by_name=true)
            WHERE SctySrs = 'EQ'
              AND PrvsClsgPric > 0
              AND ClsPric > 0
            GROUP BY 1
            HAVING COUNT(*) >= 100
        """
        frames.append(con.execute(q_daily).df())

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).dropna(subset=["date", "adv_pct"])


def _load_gold_data(con: duckdb.DuckDBPyConnection, lake_root: Path, start_year: int = 2015) -> pd.DataFrame:
    hist_dir = lake_root / "eod" / "mcx"
    daily_dir = lake_root / "daily" / "eod" / "mcx"
    frames: list[pd.DataFrame] = []

    hist_files = [
        p for p in sorted(hist_dir.glob("year=*.parquet"))
        if p.stem.startswith("year=") and p.stem.split("=")[1].isdigit() and int(p.stem.split("=")[1]) >= start_year
    ] if hist_dir.exists() else []

    if hist_files:
        file_list = ", ".join(f"'{p.as_posix()}'" for p in hist_files)
        q_hist = f"""
            WITH gold AS (
                SELECT
                    TRY_CAST(trading_date AS DATE) AS date,
                    TRY_CAST(Close AS DOUBLE) AS gold_close,
                    TRY_CAST(OpenInterest AS DOUBLE) AS oi
                FROM read_parquet([{file_list}], union_by_name=true)
                WHERE upper(trim(Symbol)) = 'GOLD'
                  AND upper(trim(InstrumentName)) = 'FUTCOM'
                  AND TRY_CAST(Close AS DOUBLE) > 0
            )
            SELECT date, gold_close
            FROM (
                SELECT date, gold_close, ROW_NUMBER() OVER (PARTITION BY date ORDER BY oi DESC NULLS LAST) AS rn
                FROM gold
            )
            WHERE rn = 1 AND date IS NOT NULL
        """
        frames.append(con.execute(q_hist).df())

    if daily_dir.exists() and list(daily_dir.glob("*.parquet")):
        daily_glob = (daily_dir / "*.parquet").as_posix()
        try:
            cols = [
                r[0]
                for r in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet('{daily_glob}', union_by_name=true)"
                ).fetchall()
            ]
            col_map = {c.lower(): c for c in cols}
            sym_c = col_map.get("symbol") or col_map.get("tckrsymb")
            inst_c = col_map.get("instrumentname") or col_map.get("fininstrmtp")
            cls_c = col_map.get("close") or col_map.get("clspric")
            oi_c = col_map.get("openinterest") or col_map.get("opnintrst")
            dt_c = col_map.get("trading_date") or col_map.get("traddt") or col_map.get("date")
            if sym_c and cls_c and dt_c:
                inst_filter = f"AND upper(trim(CAST(\"{inst_c}\" AS VARCHAR))) = 'FUTCOM'" if inst_c else ""
                oi_expr = f"TRY_CAST(\"{oi_c}\" AS DOUBLE)" if oi_c else "0.0"
                q_daily = f"""
                    WITH gold AS (
                        SELECT
                            COALESCE(
                                TRY_CAST("{dt_c}" AS DATE),
                                TRY_STRPTIME(CAST("{dt_c}" AS VARCHAR), '%d/%m/%Y')
                            )::DATE AS date,
                            TRY_CAST("{cls_c}" AS DOUBLE) AS gold_close,
                            {oi_expr} AS oi
                        FROM read_parquet('{daily_glob}', union_by_name=true)
                        WHERE upper(trim(CAST("{sym_c}" AS VARCHAR))) = 'GOLD'
                          {inst_filter}
                          AND TRY_CAST("{cls_c}" AS DOUBLE) > 0
                    )
                    SELECT date, gold_close
                    FROM (
                        SELECT date, gold_close, ROW_NUMBER() OVER (PARTITION BY date ORDER BY oi DESC NULLS LAST) AS rn
                        FROM gold
                    )
                    WHERE rn = 1 AND date IS NOT NULL
                """
                frames.append(con.execute(q_daily).df())
        except Exception:
            pass

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).dropna(subset=["date", "gold_close"])


def _load_dma_breadth_series(
    con: duckdb.DuckDBPyConnection,
    lake_root: Path,
    start_year: int = 2021,
) -> dict[str, Any]:
    """Compute % of active NSE cash stocks above their 20/50/100/200-DMA via DuckDB."""
    cash_dir = lake_root / "eod" / "cash" / "NSE"
    daily_dir = lake_root / "daily" / "eod" / "nse"

    hist_files = [
        p for p in sorted(cash_dir.glob("*.parquet"))
        if len(p.stem) >= 4 and p.stem[:4].isdigit() and int(p.stem[:4]) >= start_year
    ] if cash_dir.exists() else []

    union_parts: list[str] = []
    if hist_files:
        file_list = ", ".join(f"'{p.as_posix()}'" for p in hist_files)
        union_parts.append(f"""
            SELECT
                TRY_CAST(trading_date AS DATE) AS date,
                upper(trim(symbol)) AS symbol,
                TRY_CAST(close AS DOUBLE) AS close
            FROM read_parquet([{file_list}], union_by_name=true)
            WHERE close > 0
              AND previous_close > 0
              AND symbol IS NOT NULL
        """)

    if daily_dir.exists() and list(daily_dir.glob("*.parquet")):
        daily_glob = (daily_dir / "*.parquet").as_posix()
        union_parts.append(f"""
            SELECT
                TRY_CAST(TradDt AS DATE) AS date,
                upper(trim(TckrSymb)) AS symbol,
                TRY_CAST(ClsPric AS DOUBLE) AS close
            FROM read_parquet('{daily_glob}', union_by_name=true)
            WHERE SctySrs = 'EQ'
              AND PrvsClsgPric > 0
              AND ClsPric > 0
              AND TckrSymb IS NOT NULL
        """)

    if not union_parts:
        return {"has_data": False, "current": None, "history": []}

    union_sql = " UNION ALL ".join(union_parts)
    q = f"""
        WITH dedup AS (
            SELECT date, symbol, MAX(close) AS close
            FROM ({union_sql})
            WHERE date IS NOT NULL
            GROUP BY date, symbol
        ),
        ma AS (
            SELECT
                date,
                symbol,
                close,
                COUNT(*) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS cnt_200,
                AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS sma_20,
                AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma_50,
                AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 99 PRECEDING AND CURRENT ROW) AS sma_100,
                AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma_200
            FROM dedup
        )
        SELECT
            date,
            COUNT(*) AS stocks_tracked,
            ROUND(100.0 * AVG(CASE WHEN close > sma_20 THEN 1.0 ELSE 0.0 END), 1) AS pct_above_20dma,
            ROUND(100.0 * AVG(CASE WHEN close > sma_50 THEN 1.0 ELSE 0.0 END), 1) AS pct_above_50dma,
            ROUND(100.0 * AVG(CASE WHEN close > sma_100 THEN 1.0 ELSE 0.0 END), 1) AS pct_above_100dma,
            ROUND(100.0 * AVG(CASE WHEN close > sma_200 THEN 1.0 ELSE 0.0 END), 1) AS pct_above_200dma
        FROM ma
        WHERE cnt_200 >= 200
        GROUP BY date
        HAVING COUNT(*) >= 200
        ORDER BY date ASC
    """
    try:
        bdf = con.execute(q).df()
    except Exception:
        return {"has_data": False, "current": None, "history": []}

    if bdf.empty:
        return {"has_data": False, "current": None, "history": []}

    bdf["date_str"] = pd.to_datetime(bdf["date"]).dt.strftime("%Y-%m-%d")
    tail = bdf.tail(1260)
    history = [
        {
            "date": r.date_str,
            "stocks_tracked": int(r.stocks_tracked),
            "pct_above_20dma": _safe_round(r.pct_above_20dma, 1),
            "pct_above_50dma": _safe_round(r.pct_above_50dma, 1),
            "pct_above_100dma": _safe_round(r.pct_above_100dma, 1),
            "pct_above_200dma": _safe_round(r.pct_above_200dma, 1),
        }
        for r in tail.itertuples(index=False)
    ]
    return {
        "has_data": True,
        "current": history[-1],
        "history": history,
    }


def _safe_round(val: Any, digits: int = 2) -> float | None:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    try:
        f = float(val)
        return None if np.isnan(f) or np.isinf(f) else round(f, digits)
    except (TypeError, ValueError):
        return None


def _build_snapshot_from_lake(lake_root: Path, start_year: int = 2015) -> dict[str, Any]:
    con = duckdb.connect(database=":memory:")
    nifty, vix = _load_index_data(con, lake_root)
    if nifty.empty:
        return {
            "has_data": False,
            "source": "DuckDB EOD Lake",
            "lake_root": str(lake_root),
            "message": f"No index_eod Parquet data found under {lake_root}.",
            "history": [],
            "zone_returns": [],
            "components": [],
        }

    # Filter Nifty/VIX from start_year - 1 so 200-DMA & 252d percentiles warm up cleanly
    nifty["date"] = pd.to_datetime(nifty["date"])
    nifty = nifty[nifty["date"] >= f"{start_year - 1}-01-01"].copy()
    if not vix.empty:
        vix["date"] = pd.to_datetime(vix["date"])
        vix = vix[vix["date"] >= f"{start_year - 1}-01-01"].copy()

    breadth = _load_breadth_data(con, lake_root, start_year=start_year)
    gold = _load_gold_data(con, lake_root, start_year=start_year)
    dma_breadth = _load_dma_breadth_series(con, lake_root, start_year=2021)

    df = compute_mmi_frame(nifty_df=nifty, vix_df=vix, breadth_df=breadth, gold_df=gold, window=252)
    valid = df.dropna(subset=["mmi"]).reset_index(drop=True)
    if valid.empty:
        return {
            "has_data": False,
            "source": "DuckDB EOD Lake",
            "lake_root": str(lake_root),
            "message": "Not enough history to compute rolling MMI percentiles yet.",
            "history": [],
            "zone_returns": [],
            "components": [],
        }

    latest = valid.iloc[-1]
    def _delta(offset: int) -> float | None:
        if len(valid) <= offset:
            return None
        return _safe_round(float(latest["mmi"]) - float(valid.iloc[-1 - offset]["mmi"]), 1)

    raw_keys = {
        "trend": ("raw_trend_pct", "% vs 200-DMA"),
        "momentum": ("raw_rsi_14", "RSI(14)"),
        "volatility": ("raw_vix", "India VIX"),
        "breadth": ("raw_breadth_pct", "% Adv (5d)"),
        "valuation": ("raw_pe", "Nifty P/E"),
        "risk_on_gold": ("raw_risk_on_gold_pct", "20d spread %"),
    }

    components: list[dict[str, Any]] = []
    for key, weight in COMPONENT_WEIGHTS.items():
        score_val = _safe_round(latest.get(f"score_{key}"), 1)
        raw_col, unit = raw_keys[key]
        components.append(
            {
                "key": key,
                "label": COMPONENT_META[key]["label"],
                "description": COMPONENT_META[key]["description"],
                "weight_pct": int(round(weight * 100)),
                "score": score_val,
                "zone": classify_mmi_zone(score_val) if score_val is not None else None,
                "raw_value": _safe_round(latest.get(raw_col), 2),
                "raw_unit": unit,
            }
        )

    # Keep last ~5 years (~1260 sessions) for charts
    tail = valid.tail(1260)
    history = [
        {
            "date": row["date"].strftime("%Y-%m-%d"),
            "mmi": _safe_round(row["mmi"], 1),
            "nifty": _safe_round(row["close"], 2),
            "vix": _safe_round(row["vix_close"], 2),
            "zone": row["zone"],
        }
        for _, row in tail.iterrows()
    ]

    return {
        "has_data": True,
        "source": "DuckDB EOD Lake",
        "lake_root": str(lake_root),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_range": {
            "start": valid.iloc[0]["date"].strftime("%Y-%m-%d"),
            "end": latest["date"].strftime("%Y-%m-%d"),
            "sessions": int(len(valid)),
        },
        "current": {
            "date": latest["date"].strftime("%Y-%m-%d"),
            "score": _safe_round(latest["mmi"], 1),
            "zone": latest["zone"],
            "nifty_close": _safe_round(latest["close"], 2),
            "vix_close": _safe_round(latest["vix_close"], 2),
            "change_1d": _delta(1),
            "change_1w": _delta(5),
            "change_1m": _delta(21),
        },
        "components": components,
        "dma_breadth": dma_breadth,
        "zone_returns": compute_zone_forward_returns(valid),
        "history": history,
    }


def _latest_lake_marker(lake_root: Path) -> str | None:
    """Fast check of latest daily/historical parquet filename & mtime for cache invalidation."""
    candidates: list[str] = []
    for rel in ("daily/eod/index_eod", "eod/index_eod"):
        d = lake_root / rel
        if d.exists():
            files = sorted(d.glob("*.parquet"))
            if files:
                last = files[-1]
                st = last.stat()
                candidates.append(f"{rel}:{last.name}:{int(st.st_mtime)}:{st.st_size}")
    return "|".join(candidates) if candidates else None


def get_market_mood(
    lookback_days: int = 756,
    force_refresh: bool = False,
    lake_root: Path | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Return cached or freshly computed Ouroboros Market Mood Index snapshot."""
    root = lake_root or _default_lake_root()
    cpath = cache_path or _default_cache_path()
    marker = _latest_lake_marker(root) if root.exists() else None

    payload: dict[str, Any] | None = None
    if not force_refresh and cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            if cached.get("has_data") and (marker is None or cached.get("_lake_marker") == marker):
                payload = cached
        except (OSError, json.JSONDecodeError):
            payload = None

    if payload is None:
        if root.exists():
            payload = _build_snapshot_from_lake(root)
            payload["_lake_marker"] = marker
            if payload.get("has_data"):
                try:
                    cpath.parent.mkdir(parents=True, exist_ok=True)
                    cpath.write_text(json.dumps(payload), encoding="utf-8")
                except OSError:
                    pass
        elif cpath.exists():
            try:
                payload = json.loads(cpath.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = None

    if payload is None:
        return {
            "has_data": False,
            "source": "DuckDB EOD Lake",
            "lake_root": str(root),
            "cache_path": str(cpath),
            "message": "Market Mood cache not found and local EOD lake is not mounted.",
            "history": [],
            "zone_returns": [],
            "components": [],
        }

    out = {k: v for k, v in payload.items() if not k.startswith("_")}
    if lookback_days > 0 and isinstance(out.get("history"), list):
        out["history"] = out["history"][-lookback_days:]
    if lookback_days > 0 and isinstance(out.get("dma_breadth"), dict) and isinstance(out["dma_breadth"].get("history"), list):
        out["dma_breadth"] = {
            **out["dma_breadth"],
            "history": out["dma_breadth"]["history"][-lookback_days:],
        }
    out["cache_path"] = str(cpath)
    return out
