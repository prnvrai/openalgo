"""Tests for universal OpenAlgo execution-guard skill helpers."""
from __future__ import annotations

from services.ouroboros_execution_guard import (
    DrawdownThrottle,
    SkipFilterTracker,
    check_spread_guard,
    compute_pnl_leak_summary,
    compute_quant_tearsheet,
    compute_strategy_correlation,
    execute_hedged_legs,
    optimize_strategy_multipliers,
    reconcile_startup_positions,
    smart_limit_chase,
    verify_exchange_sl,
)


class _FakeClient:
    def __init__(self, *, spread_wide=False, fail_sell=False, sl_status="trigger pending"):
        self.spread_wide = spread_wide
        self.fail_sell = fail_sell
        self.sl_status = sl_status
        self.orders = []
        self._oid = 100

    def quotes(self, symbol, exchange):
        if self.spread_wide:
            return {"status": "success", "data": {"bid": 100.0, "ask": 110.0, "ltp": 105.0}}
        return {"status": "success", "data": {"bid": 100.0, "ask": 100.2, "ltp": 100.1}}

    def placeorder(self, **kwargs):
        self._oid += 1
        oid = f"OID{self._oid}"
        if self.fail_sell and kwargs.get("action") == "SELL" and kwargs.get("price_type") == "LIMIT":
            return {"status": "error", "message": "margin rejected"}
        self.orders.append({"order_id": oid, **kwargs})
        return {"status": "success", "orderid": oid}

    def orderstatus(self, order_id, strategy):
        if order_id == "SL1":
            return {"status": "success", "data": {"order_status": self.sl_status}}
        return {"status": "success", "data": {"order_status": "complete", "average_price": 100.25}}

    def modifyorder(self, **kwargs):
        return {"status": "success"}

    def cancelorder(self, **kwargs):
        return {"status": "success"}

    def positionbook(self):
        return {"status": "success", "data": [{"symbol": "NIFTY25JAN24000CE", "quantity": -75}]}


def test_spread_guard_and_limit_chase():
    ok, info = check_spread_guard(_FakeClient(spread_wide=False), "NIFTY25JAN24000CE", "NFO", max_spread_pct=0.5)
    assert ok is True and info["spread_pct"] < 0.5

    bad_ok, bad_info = check_spread_guard(_FakeClient(spread_wide=True), "NIFTY25JAN24000CE", "NFO", max_spread_pct=0.5)
    assert bad_ok is False and bad_info["reason"] == "spread_too_wide"

    res = smart_limit_chase(
        _FakeClient(),
        strategy="s1",
        symbol="NIFTY25JAN24000CE",
        exchange="NFO",
        action="BUY",
        qty=75,
        sleep_fn=lambda _: None,
    )
    assert res["ok"] is True
    assert res["fill_price"] == 100.25


def test_execute_hedged_legs_orders_buy_first_and_repairs_on_sell_fail():
    c_ok = _FakeClient()
    res_ok = execute_hedged_legs(
        c_ok,
        [
            {"symbol": "NIFTY25JAN24000CE", "exchange": "NFO", "action": "SELL", "qty": 75},
            {"symbol": "NIFTY25JAN24500CE", "exchange": "NFO", "action": "BUY", "qty": 75},
        ],
        strategy="ic",
        sleep_fn=lambda _: None,
    )
    assert res_ok["ok"] is True
    assert c_ok.orders[0]["action"] == "BUY"
    assert c_ok.orders[1]["action"] == "SELL"

    c_fail = _FakeClient(fail_sell=True)
    res_fail = execute_hedged_legs(
        c_fail,
        [
            {"symbol": "NIFTY25JAN24000CE", "exchange": "NFO", "action": "SELL", "qty": 75},
            {"symbol": "NIFTY25JAN24500CE", "exchange": "NFO", "action": "BUY", "qty": 75},
        ],
        strategy="ic",
        sleep_fn=lambda _: None,
    )
    assert res_fail["ok"] is False and res_fail["repaired"] is True
    assert c_fail.orders[-1]["action"] == "SELL"  # auto-flattened the BUY hedge


def test_sl_verify_reconcile_throttle_and_leak_summary():
    assert verify_exchange_sl(_FakeClient(sl_status="trigger pending"), strategy="s1", sl_order_id="SL1", timeout_sec=0.1, sleep_fn=lambda _: None) == (True, "trigger pending")
    assert verify_exchange_sl(_FakeClient(sl_status="rejected"), strategy="s1", sl_order_id="SL1", timeout_sec=0.1, sleep_fn=lambda _: None) == (False, "rejected")

    rec_ok = reconcile_startup_positions(_FakeClient(), {"NIFTY25JAN24000CE": -75})
    assert rec_ok["clean"] is True
    rec_bad = reconcile_startup_positions(_FakeClient(), {"NIFTY25JAN24000CE": 0})
    assert rec_bad["clean"] is False

    th = DrawdownThrottle(max_daily_loss_rs=5000.0, max_consecutive_losses=2, base_lots=4)
    th.record_trade(-1000.0)
    r2 = th.record_trade(-1000.0)
    assert r2["current_lots"] == 2
    r3 = th.record_trade(-3500.0)
    assert r3["paused_to_analyzer"] is True and r3["current_lots"] == 0

    leak = compute_pnl_leak_summary([{"gross_pnl": 1500.0, "charges": 120.0, "ref_price": 100.0, "fill_price": 100.5, "qty": 75, "action": "BUY"}])
    assert leak["net_pnl_rs"] == 1380.0
    assert leak["slippage_cost_rs"] == 37.5


def test_skip_filter_tracker_daily_and_historical(tmp_path):
    log_file = tmp_path / "skip_shadow.jsonl"
    tr = SkipFilterTracker(log_file)
    tr.record_taken(trading_date="2026-12-17", strategy="s1", symbol="NIFTY", net_pnl_rs=1200.0, charges_rs=90.0)
    tr.record_skipped(
        trading_date="2026-12-17",
        strategy="s1",
        symbol="NIFTY",
        skip_reason="wide_spread",
        hypothetical_net_pnl_rs=-900.0,
        est_charges_rs=85.0,
        orders_saved=2,
    )
    tr.record_skipped(
        trading_date="2026-12-18",
        strategy="s1",
        symbol="BANKNIFTY",
        skip_reason="regime_chop",
        hypothetical_net_pnl_rs=300.0,
        est_charges_rs=85.0,
        orders_saved=2,
    )

    d1 = tr.daily_report("2026-12-17")
    assert d1["taken_net_pnl_rs"] == 1200.0
    assert d1["non_skip_pnl_rs"] == 300.0
    assert d1["skip_pnl_saved_rs"] == 900.0
    assert d1["orders_saved"] == 2
    assert d1["charges_saved_rs"] == 85.0

    # Reload from JSONL to verify persistence
    hist = SkipFilterTracker(log_file).historical_stats()
    assert hist["total_days"] == 2
    assert hist["days_skip_helped"] == 1
    assert hist["orders_saved"] == 4
    assert hist["skip_pnl_saved_rs"] == 600.0
    assert hist["by_reason"]["wide_spread"]["pnl_saved_rs"] == 900.0
    assert hist["by_reason"]["regime_chop"]["pnl_saved_rs"] == -300.0


def test_portfolio_correlation_and_multiplier_optimizer():
    pnls = {
        "straddle": [500, -200, 400, 300, -100, 450],
        "straddle_clone": [480, -190, 390, 290, -95, 440],  # highly correlated
        "trend_breakout": [-100, 600, 100, -50, 550, 150],   # uncorrelated diversifier
        "losing_strat": [-300, -200, -400, -100, -250, -300],
    }
    corr = compute_strategy_correlation(pnls, high_corr_threshold=0.7)
    assert corr["matrix"]["straddle"]["straddle_clone"] > 0.99
    assert any({p["a"], p["b"]} == {"straddle", "straddle_clone"} for p in corr["high_overlap_pairs"])

    opt = optimize_strategy_multipliers(pnls, max_total_lots=6, max_lots_per_strategy=3, min_lots_per_strategy=0)
    assert opt["multipliers"]["losing_strat"] == 0
    assert sum(opt["multipliers"].values()) <= 6
    assert opt["multipliers"]["trend_breakout"] >= 1
    assert opt["portfolio_sharpe"] > 0


def test_quant_tearsheet_metrics_and_charts():
    pnls = {f"2026-01-{d:02d}": (500.0 if d % 3 else -250.0) for d in range(1, 26)}
    ts = compute_quant_tearsheet(pnls, initial_capital_rs=100_000.0)
    m = ts["metrics"]
    assert m["days"] == 25
    assert m["sharpe"] > 0 and m["sortino"] > 0 and m["omega_ratio"] > 1.0
    assert m["max_drawdown_rs"] <= -250.0
    assert len(ts["charts"]["equity_curve"]) == 25
    assert len(ts["charts"]["drawdown_curve"]) == 25
    assert len(ts["charts"]["rolling_sharpe_20d"]) == 6
    assert "2026" in ts["charts"]["monthly_heatmap"]


def test_ops_digest_and_quant_blueprint(tmp_path, monkeypatch):
    from flask import Flask
    import utils.session as sess_mod
    from blueprints.ouroboros import ouroboros_bp
    from services.ouroboros_ops_digest import build_eod_leak_digest, check_morning_readiness

    monkeypatch.setattr(sess_mod, "is_session_valid", lambda: True)

    class _FundsClient:
        def funds(self):
            return {"status": "success", "data": {"availablecash": 250000.0}}

    mr = check_morning_readiness(_FundsClient(), min_cash_rs=50000.0)
    assert mr["status"] == "ALL_GREEN" and mr["checks"]["available_cash_rs"] == 250000.0

    digest = build_eod_leak_digest(
        trading_date="2026-12-17",
        trades=[{"gross_pnl": 2000.0, "charges": 150.0, "ref_price": 100.0, "fill_price": 100.5, "qty": 50, "action": "BUY"}],
        analyzer_net_pnl_rs=1900.0,
    )
    assert digest["leak_summary"]["net_pnl_rs"] == 1850.0
    assert digest["live_vs_analyzer_drift_rs"] == -50.0

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.add_url_rule("/login", endpoint="auth.login", view_func=lambda: ("login", 200))
    app.register_blueprint(ouroboros_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user"] = "pranav"

    r_ts = client.post("/api/ouroboros/quant/tearsheet", json={"daily_pnls": [100, -50, 200]})
    assert r_ts.status_code == 200 and r_ts.get_json()["data"]["metrics"]["days"] == 3

    r_opt = client.post("/api/ouroboros/quant/portfolio-optimize", json={"daily_pnl_by_strategy": {"s1": [100, 200, -50]}})
    assert r_opt.status_code == 200 and "s1" in r_opt.get_json()["data"]["multipliers"]

    ops_dir = tmp_path / "ops"
    ops_dir.mkdir()
    (ops_dir / "strategy_daily_pnl.jsonl").write_text(
        '{"trading_date": "2026-12-17", "strategy": "s1", "net_pnl_rs": 1200.0}\n',
        encoding="utf-8",
    )
    from services.ouroboros_ops_digest import load_live_quant_summary
    live_sum = load_live_quant_summary(ops_dir)
    assert live_sum["has_live_data"] is True
    assert live_sum["tearsheet"]["metrics"]["total_return_rs"] == 1200.0
