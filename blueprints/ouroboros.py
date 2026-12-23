"""Ouroboros Research Engine Blueprint (session-authenticated)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from flask import Blueprint, jsonify, request, session

from services.ouroboros_execution_guard import (
    SkipFilterTracker,
    compute_quant_tearsheet,
    compute_strategy_correlation,
    optimize_strategy_multipliers,
)
from services.ouroboros_mmi import get_market_mood
from services.ouroboros_multiacct import check_algomirror_health
from services.ouroboros_options_analytics import (
    analyze_multi_leg_payoff,
    build_hedge_first_plan,
    get_gex_snapshot,
    list_strategy_templates,
)
from services.ouroboros_stockmock import (
    get_stockmock_meta,
    run_stockmock_backtest,
    run_stockmock_heatmap,
    save_stockmock_to_library,
)
from services.ouroboros_ops_digest import build_eod_leak_digest, check_morning_readiness
from services.ouroboros_safety import (
    AggregateRMS,
    OrderIdempotencyStore,
    load_portfolio_lab_data,
)
from services.ouroboros_service import (
    evaluate_workbench,
    get_index_sheet,
    get_options_lab_coverage,
    get_overview,
    query_options_lab,
)
from utils.logging import get_logger
from utils.session import check_session_validity

logger = get_logger(__name__)

ouroboros_bp = Blueprint("ouroboros_bp", __name__, url_prefix="/api/ouroboros")


def _require_user():
    if not session.get("user"):
        return jsonify({"status": "error", "message": "Authentication required"}), 401
    return None


@ouroboros_bp.route("/overview", methods=["GET"])
@check_session_validity
def overview():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    return jsonify({"status": "success", "data": get_overview()}), 200


@ouroboros_bp.route("/index-sheet", methods=["GET"])
@check_session_validity
def index_sheet():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    symbol = request.args.get("symbol", "NIFTY")
    limit = int(request.args.get("limit", "60"))
    return jsonify({"status": "success", "data": get_index_sheet(symbol=symbol, limit=limit)}), 200


@ouroboros_bp.route("/workbench/evaluate", methods=["POST"])
@check_session_validity
def workbench_evaluate():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = evaluate_workbench(
        symbol=str(body.get("symbol", "NIFTY")),
        hv_ratio_max=float(body.get("hv_ratio_max", 1.0)),
        roc_min=float(body.get("roc_min", 0.0)),
        horizon_days=int(body.get("horizon_days", 5)),
        num_tests=int(body.get("num_tests", 1)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options-lab/coverage", methods=["GET"])
@check_session_validity
def options_lab_coverage():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    return jsonify({"status": "success", "data": get_options_lab_coverage()}), 200


@ouroboros_bp.route("/options-lab/query", methods=["POST"])
@check_session_validity
def options_lab_query():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = query_options_lab(
        dataset=str(body.get("dataset", "tracka")),
        exchange=str(body.get("exchange", "NSE")),
        underlying=str(body.get("underlying", "NIFTY")),
        limit=int(body.get("limit", 100)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/quant/tearsheet", methods=["POST"])
@check_session_validity
def quant_tearsheet():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = compute_quant_tearsheet(
        body.get("daily_pnls") or [],
        initial_capital_rs=float(body.get("initial_capital_rs", 1_000_000.0)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/quant/portfolio-optimize", methods=["POST"])
@check_session_validity
def quant_portfolio_optimize():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    pnls = body.get("daily_pnl_by_strategy") or {}
    opt = optimize_strategy_multipliers(
        pnls,
        max_total_lots=int(body.get("max_total_lots", 10)),
        max_lots_per_strategy=int(body.get("max_lots_per_strategy", 4)),
        min_lots_per_strategy=int(body.get("min_lots_per_strategy", 0)),
        target_daily_vol_rs=(
            float(body["target_daily_vol_rs"]) if body.get("target_daily_vol_rs") is not None else None
        ),
    )
    return jsonify({"status": "success", "data": opt}), 200


@ouroboros_bp.route("/quant/skip-report", methods=["POST"])
@check_session_validity
def quant_skip_report():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    tracker = SkipFilterTracker(body.get("log_path"))
    for rec in body.get("taken", []):
        tracker.record_taken(**rec)
    for rec in body.get("skipped", []):
        tracker.record_skipped(**rec)
    tdate = body.get("trading_date")
    data = tracker.daily_report(str(tdate)) if tdate else tracker.historical_stats()
    return jsonify({"status": "success", "data": data}), 200


@ouroboros_bp.route("/quant/portfolio-lab", methods=["GET"])
@check_session_validity
def quant_portfolio_lab():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    max_total_lots = int(request.args.get("max_total_lots", "8"))
    max_lots_per_strategy = int(request.args.get("max_lots_per_strategy", "4"))
    initial_capital_rs = float(request.args.get("initial_capital_rs", "500000"))
    trading_date = request.args.get("trading_date") or None

    raw = load_portfolio_lab_data(trading_date=trading_date)
    tearsheet = (
        compute_quant_tearsheet(raw["combined_daily_pnls"], initial_capital_rs=initial_capital_rs)
        if raw["has_pnl"]
        else None
    )
    portfolio_opt = (
        optimize_strategy_multipliers(
            raw["daily_pnl_by_strategy"],
            max_total_lots=max_total_lots,
            max_lots_per_strategy=max_lots_per_strategy,
        )
        if raw["has_pnl"]
        else None
    )
    return (
        jsonify(
            {
                "status": "success",
                "data": {
                    "has_data": raw["has_data"],
                    "has_pnl": raw["has_pnl"],
                    "has_skip": raw["has_skip"],
                    "source": raw["source"],
                    "log_dir": raw["log_dir"],
                    "skip_log_path": raw["skip_log_path"],
                    "pnl_log_path": raw["pnl_log_path"],
                    "tearsheet": tearsheet,
                    "portfolio_opt": portfolio_opt,
                    "skip_report": raw["skip_report"],
                },
            }
        ),
        200,
    )


@ouroboros_bp.route("/backtests", methods=["GET"])
@check_session_validity
def list_backtests():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    lab_dir = Path(os.getenv("OUROBOROS_RESEARCH_LAB_DIR", r"F:\openalgo-trial\research-lab"))
    exp_file = lab_dir / "experiments.jsonl"
    items: list[dict] = []
    if exp_file.exists():
        for line in exp_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except json.JSONDecodeError:
                continue
    # Sort highest score first, then newest
    items.sort(key=lambda r: (int(r.get("score") or 0), str(r.get("created_at") or "")), reverse=True)
    return (
        jsonify(
            {
                "status": "success",
                "data": {
                    "lab_dir": str(lab_dir),
                    "experiments_file": str(exp_file),
                    "count": len(items),
                    "experiments": items,
                },
            }
        ),
        200,
    )


@ouroboros_bp.route("/copy-trading/status", methods=["GET"])
@check_session_validity
def copy_trading_status():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    am = check_algomirror_health()
    store = OrderIdempotencyStore()
    return (
        jsonify(
            {
                "status": "success",
                "data": {
                    "algomirror": am,
                    "broadcaster": {
                        "ready": True,
                        "default_dry_run": True,
                        "idempotency_intents_count": store.count_intents(),
                        "module": "services/ouroboros_multiacct.py",
                    },
                    "safety_note": "Route each account/signal through either AlgoMirror OR the built-in broadcaster — never both at once.",
                },
            }
        ),
        200,
    )


@ouroboros_bp.route("/market-mood", methods=["GET"])
@check_session_validity
def market_mood():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    lookback = request.args.get("lookback_days", "756")
    try:
        lookback_days = max(30, min(2000, int(lookback)))
    except ValueError:
        lookback_days = 756
    force_refresh = request.args.get("refresh", "0").lower() in ("1", "true", "yes")
    res = get_market_mood(lookback_days=lookback_days, force_refresh=force_refresh)
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options/gex", methods=["GET"])
@check_session_validity
def options_gex():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    underlying = request.args.get("underlying", "NIFTY")
    expiry = request.args.get("expiry") or None
    trading_date = request.args.get("trading_date") or None
    res = get_gex_snapshot(underlying=underlying, expiry_date=expiry, trading_date=trading_date)
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options/payoff", methods=["POST"])
@check_session_validity
def options_payoff():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = analyze_multi_leg_payoff(
        spot=float(body.get("spot", 25000.0)),
        expiry_days=float(body.get("expiry_days", 5.0)),
        legs=body.get("legs") or [],
        risk_free_rate=float(body.get("risk_free_rate", 0.065)),
        combined_sl_rs=float(body["combined_sl_rs"]) if body.get("combined_sl_rs") not in (None, "") else None,
        combined_target_rs=float(body["combined_target_rs"]) if body.get("combined_target_rs") not in (None, "") else None,
        lot_size=int(body.get("lot_size", 75)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options/templates", methods=["GET"])
@check_session_validity
def options_templates():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    template_id = request.args.get("template_id")
    if template_id:
        plan = build_hedge_first_plan(
            template_id=template_id,
            spot=float(request.args.get("spot", "25000")),
            step=float(request.args.get("step", "50")),
            lots=int(request.args.get("lots", "1")),
            lot_size=int(request.args.get("lot_size", "75")),
        )
        return jsonify({"status": "success", "data": plan}), 200
    return jsonify({"status": "success", "data": {"templates": list_strategy_templates()}}), 200


@ouroboros_bp.route("/options/stockmock/meta", methods=["GET"])
@check_session_validity
def options_stockmock_meta():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    return jsonify({"status": "success", "data": get_stockmock_meta()}), 200


@ouroboros_bp.route("/options/stockmock", methods=["POST"])
@check_session_validity
def options_stockmock_run():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = run_stockmock_backtest(
        underlying=str(body.get("underlying", "NIFTY")),
        start_date=str(body.get("start_date", "2026-01-01")),
        end_date=str(body.get("end_date", "2026-12-08")),
        entry_time=str(body.get("entry_time", "09:20")),
        exit_time=str(body.get("exit_time", "15:15")),
        backtest_mode=str(body.get("backtest_mode", "intraday")),
        legs=body.get("legs") or None,
        weekdays=body.get("weekdays") or None,
        expiry_only=bool(body.get("expiry_only", False)),
        min_dte=int(body["min_dte"]) if body.get("min_dte") not in (None, "") else None,
        max_dte=int(body["max_dte"]) if body.get("max_dte") not in (None, "") else None,
        strike_round_to=float(body["strike_round_to"]) if body.get("strike_round_to") not in (None, "") else None,
        ema_period=int(body["ema_period"]) if body.get("ema_period") not in (None, "") else None,
        ema_condition=str(body.get("ema_condition", "OFF")),
        vix_min=float(body["vix_min"]) if body.get("vix_min") not in (None, "") else None,
        vix_max=float(body["vix_max"]) if body.get("vix_max") not in (None, "") else None,
        mmi_zones=body.get("mmi_zones") or None,
        move_sl_to_cost=bool(body.get("move_sl_to_cost", False)),
        reentry_mode=str(body.get("reentry_mode", "NONE")),
        max_reentries=int(body.get("max_reentries", 0) or 0),
        wt_pct=float(body["wt_pct"]) if body.get("wt_pct") not in (None, "") else None,
        wt_dir=str(body.get("wt_dir", "UP")),
        orb_end_time=str(body["orb_end_time"]) if body.get("orb_end_time") not in (None, "") else None,
        orb_dir=str(body.get("orb_dir", "NONE")),
        combined_sl_rs=float(body["combined_sl_rs"]) if body.get("combined_sl_rs") not in (None, "") else None,
        combined_target_rs=float(body["combined_target_rs"]) if body.get("combined_target_rs") not in (None, "") else None,
        combined_sl_pct=float(body["combined_sl_pct"]) if body.get("combined_sl_pct") not in (None, "") else None,
        use_historical_lot_size=bool(body.get("use_historical_lot_size", True)),
        port_trail_mode=str(body.get("port_trail_mode", "RS")),
        port_trail_trigger_rs=float(body["port_trail_trigger_rs"]) if body.get("port_trail_trigger_rs") not in (None, "") else None,
        port_trail_step_rs=float(body["port_trail_step_rs"]) if body.get("port_trail_step_rs") not in (None, "") else None,
        port_trail_trigger_pct=float(body["port_trail_trigger_pct"]) if body.get("port_trail_trigger_pct") not in (None, "") else None,
        port_trail_floor_pct=float(body["port_trail_floor_pct"]) if body.get("port_trail_floor_pct") not in (None, "") else None,
        slippage_pct=float(body.get("slippage_pct", 0.5)),
        charges_per_leg_rs=float(body.get("charges_per_leg_rs", 40.0)),
        lot_size=int(body["lot_size"]) if body.get("lot_size") not in (None, "") else None,
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options/stockmock/heatmap", methods=["POST"])
@check_session_validity
def options_stockmock_heatmap():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = run_stockmock_heatmap(
        underlying=str(body.get("underlying", "NIFTY")),
        start_date=str(body.get("start_date", "2026-06-01")),
        end_date=str(body.get("end_date", "2026-12-08")),
        exit_time=str(body.get("exit_time", "15:15")),
        legs=body.get("legs") or None,
        entry_times=body.get("entry_times") or None,
        sl_pcts=body.get("sl_pcts") or None,
        strike_round_to=float(body["strike_round_to"]) if body.get("strike_round_to") not in (None, "") else None,
        weekdays=body.get("weekdays") or None,
        expiry_only=bool(body.get("expiry_only", False)),
        ema_period=int(body["ema_period"]) if body.get("ema_period") not in (None, "") else None,
        ema_condition=str(body.get("ema_condition", "OFF")),
        move_sl_to_cost=bool(body.get("move_sl_to_cost", False)),
        reentry_mode=str(body.get("reentry_mode", "NONE")),
        max_reentries=int(body.get("max_reentries", 0) or 0),
        slippage_pct=float(body.get("slippage_pct", 0.5)),
        charges_per_leg_rs=float(body.get("charges_per_leg_rs", 40.0)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/options/stockmock/save", methods=["POST"])
@check_session_validity
def options_stockmock_save():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = save_stockmock_to_library(
        title=str(body.get("title", "StockMock Strategy")),
        backtest_result=body.get("backtest_result") or {},
        initial_capital_rs=float(body.get("initial_capital_rs", 500_000.0)),
        num_tests=int(body.get("num_tests", 1)),
    )
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/safety/status", methods=["GET"])
@check_session_validity
def safety_status():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    store = OrderIdempotencyStore()
    rms = AggregateRMS(global_daily_loss_limit_rs=0.0)
    return (
        jsonify(
            {
                "status": "success",
                "data": {
                    "idempotency_db_path": str(store.db_path),
                    "idempotency_intents_count": store.count_intents(),
                    "rms_schema": rms.status(),
                },
            }
        ),
        200,
    )


@ouroboros_bp.route("/ops/morning-readiness", methods=["GET"])
@check_session_validity
def ops_morning_readiness():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    res = check_morning_readiness(client=None, notify_telegram=False)
    return jsonify({"status": "success", "data": res}), 200


@ouroboros_bp.route("/ops/eod-digest", methods=["POST"])
@check_session_validity
def ops_eod_digest():
    auth_err = _require_user()
    if auth_err:
        return auth_err
    body = request.get_json(silent=True) or {}
    res = build_eod_leak_digest(
        trading_date=str(body.get("trading_date", "")),
        trades=body.get("trades") or [],
        skip_log_path=body.get("skip_log_path"),
        analyzer_net_pnl_rs=(
            float(body["analyzer_net_pnl_rs"]) if body.get("analyzer_net_pnl_rs") is not None else None
        ),
        notify_telegram=bool(body.get("notify_telegram", False)),
    )
    return jsonify({"status": "success", "data": res}), 200
