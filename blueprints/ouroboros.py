"""Ouroboros Research Engine Blueprint (session-authenticated)."""
from __future__ import annotations

from flask import Blueprint, jsonify, request, session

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
