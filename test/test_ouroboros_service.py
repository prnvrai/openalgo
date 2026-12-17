"""Tests for native Ouroboros research service & blueprint."""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from services.ouroboros_service import (
    evaluate_workbench,
    get_index_sheet,
    get_options_lab_coverage,
    get_overview,
    query_options_lab,
)


def _setup_synthetic_lake(tmp_path, monkeypatch):
    lake = tmp_path / "normalized"
    idx_dir = lake / "index" / "NSE"
    idx_dir.mkdir(parents=True)
    tracka = tmp_path / "tracka"
    (tracka / "NSE" / "NIFTY").mkdir(parents=True)
    mcx = tmp_path / "mcx"
    mcx.mkdir(parents=True)
    bse_manifest = tmp_path / "bse_bhavcopy_manifest.jsonl"
    bse_manifest.write_text(json.dumps({"date": "2024-07-05", "result": "ok"}) + "\n", encoding="utf-8")

    # Build 400 days of synthetic upward-drifting index data across 2023-2024
    start = date(2023, 1, 1)
    dates = [start + timedelta(days=i) for i in range(400)]
    closes = 18000.0 * np.cumprod(1.0 + np.full(400, 0.0012))
    df_idx = pd.DataFrame(
        {
            "date": dates,
            "symbol": "NIFTY",
            "open": closes * 0.999,
            "high": closes * 1.002,
            "low": closes * 0.998,
            "close": closes,
        }
    )
    df_idx.to_parquet(idx_dir / "2023-01.parquet", index=False)

    df_opt = pd.DataFrame(
        {
            "symbol": ["NSE:NIFTY25JAN22000CE"],
            "instrument_type": ["OPTIDX"],
            "expiry_date": [date(2025, 1, 30)],
            "strike": [22000.0],
            "option_type": ["CE"],
            "trading_date": [date(2025, 1, 20)],
            "ts_epoch_ms": [1737344700000],
            "open": [100.0],
            "high": [105.0],
            "low": [95.0],
            "close": [102.0],
            "volume": [1000],
            "open_interest": [5000],
        }
    )
    df_opt.to_parquet(tracka / "NSE" / "NIFTY" / "2025-01-30.parquet", index=False)

    monkeypatch.setenv("OUROBOROS_DATA_DIR", str(lake))
    monkeypatch.setenv("TRACKA_DATA_DIR", str(tracka))
    monkeypatch.setenv("TRACKA_MCX_DIR", str(mcx))
    monkeypatch.setenv("BSE_BHAVCOPY_MANIFEST", str(bse_manifest))


def test_ouroboros_overview_sheet_workbench_and_lab(tmp_path, monkeypatch):
    _setup_synthetic_lake(tmp_path, monkeypatch)

    ov = get_overview()
    assert ov["lake"]["parquet_files"]["index"] == 1
    assert ov["tracka"]["parquet_files"] == 1
    assert ov["bse_bhavcopy"]["ok"] == 1

    sheet = get_index_sheet("NIFTY", limit=10)
    assert sheet["total_days"] == 400
    assert len(sheet["rows"]) == 10
    assert sheet["rows"][0]["hv_ratio"] is not None

    wb_pass = evaluate_workbench("NIFTY", hv_ratio_max=2.0, roc_min=0.0, horizon_days=5, num_tests=1)
    assert wb_pass["verdict"] == "PASS"
    assert wb_pass["sample_gate"] is True
    assert wb_pass["validation_gate"] is True

    wb_fail = evaluate_workbench("NIFTY", hv_ratio_max=0.01, roc_min=999.0, horizon_days=5, num_tests=1)
    assert wb_fail["verdict"] == "STAND_ASIDE"

    cov = get_options_lab_coverage()
    assert len(cov["datasets"]) == 1
    assert cov["datasets"][0]["underlying"] == "NIFTY"

    bars = query_options_lab("tracka", "NSE", "NIFTY", limit=10)
    assert len(bars["rows"]) == 1
    assert bars["rows"][0]["symbol"] == "NSE:NIFTY25JAN22000CE"


def test_ouroboros_route_requires_session():
    from flask import Flask
    from blueprints.ouroboros import ouroboros_bp

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.add_url_rule("/login", endpoint="auth.login", view_func=lambda: ("login", 200))
    app.register_blueprint(ouroboros_bp)
    client = app.test_client()
    resp = client.get("/api/ouroboros/overview")
    assert resp.status_code in (401, 302)


def test_query_parquet_bars_index_and_tracka(tmp_path, monkeypatch):
    from services.ouroboros_service import query_parquet_bars
    from services.agent.tools.backtest import BacktestToolkit

    _setup_synthetic_lake(tmp_path, monkeypatch)

    # 1. Index daily bars from OuroborosData
    idx_bars = query_parquet_bars("NIFTY", "NSE_INDEX", "D", "2023-01-01", "2024-12-31")
    assert idx_bars is not None and len(idx_bars) == 400
    assert list(idx_bars.columns) == ["timestamp", "open", "high", "low", "close", "volume"]

    # 2. Track A 1-min option bars via NFO->NSE mapping
    opt_bars = query_parquet_bars("NIFTY25JAN22000CE", "NFO", "1m", "2025-01-19", "2025-01-21")
    assert opt_bars is not None and len(opt_bars) == 1
    assert float(opt_bars["close"].iloc[0]) == 102.0

    # 3. BacktestToolkit._candles(..., "parquet")
    from types import SimpleNamespace

    tk = BacktestToolkit(context=SimpleNamespace(api_key="test-key", user_id="u1"))
    frame, problem = tk._candles(("NIFTY25JAN22000CE", "NFO", "1m"), "2025-01-19", "2025-01-21", "parquet")
    assert problem == ""
    assert frame is not None and len(frame) == 1
