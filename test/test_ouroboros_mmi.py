"""Unit tests for Ouroboros Market Mood Index (MMI) service."""
from __future__ import annotations

import numpy as np
import pandas as pd

from services.ouroboros_mmi import (
    classify_mmi_zone,
    compute_mmi_frame,
    compute_zone_forward_returns,
    get_market_mood,
)


def test_classify_mmi_zone_boundaries():
    assert classify_mmi_zone(0) == "Extreme Fear"
    assert classify_mmi_zone(19.9) == "Extreme Fear"
    assert classify_mmi_zone(20.0) == "Fear"
    assert classify_mmi_zone(40.0) == "Neutral"
    assert classify_mmi_zone(60.0) == "Greed"
    assert classify_mmi_zone(80.0) == "Extreme Greed"
    assert classify_mmi_zone(100.0) == "Extreme Greed"
    assert classify_mmi_zone(-5.0) == "Extreme Fear"
    assert classify_mmi_zone(120.0) == "Extreme Greed"


def test_compute_mmi_frame_renormalizes_when_components_missing():
    dates = pd.date_range("2024-01-01", periods=320, freq="B")
    trend = np.linspace(20000.0, 24000.0, len(dates))
    nifty = pd.DataFrame({"date": dates, "close": trend, "pe": np.linspace(20.0, 24.0, len(dates))})

    # Omit breadth and gold completely — weights must auto-renormalize cleanly
    out = compute_mmi_frame(nifty_df=nifty, vix_df=None, breadth_df=None, gold_df=None, window=252)
    valid = out.dropna(subset=["mmi"])
    assert not valid.empty
    assert (valid["mmi"] >= 0.0).all()
    assert (valid["mmi"] <= 100.0).all()
    assert valid.iloc[-1]["score_breadth"] != valid.iloc[-1]["score_breadth"]  # NaN
    assert valid.iloc[-1]["zone"] in {"Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed"}


def test_compute_zone_forward_returns_schema():
    dates = pd.date_range("2023-01-01", periods=400, freq="B")
    rng = np.random.default_rng(7)
    close = 20000.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.008, len(dates)))
    vix = 15.0 + rng.normal(0.0, 2.0, len(dates))
    nifty = pd.DataFrame({"date": dates, "close": close, "pe": 22.0})
    vix_df = pd.DataFrame({"date": dates, "vix_close": np.clip(vix, 9.0, 40.0)})
    df = compute_mmi_frame(nifty_df=nifty, vix_df=vix_df, window=120)
    rows = compute_zone_forward_returns(df.dropna(subset=["mmi"]))
    assert len(rows) == 5
    zones = [r["zone"] for r in rows]
    assert zones == ["Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed"]
    for r in rows:
        assert set(r["horizons"].keys()) == {"1M", "3M", "6M", "12M"}


def test_get_market_mood_empty_lake(tmp_path):
    res = get_market_mood(
        lake_root=tmp_path / "does_not_exist",
        cache_path=tmp_path / "missing_cache.json",
    )
    assert res["has_data"] is False
    assert res["history"] == []
    assert res["components"] == []
