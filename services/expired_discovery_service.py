"""Expired F&O discovery service (Fyers).

Companion to services.expired_history_service. Instead of fetching candles,
this discovers which expired contracts exist: underlying -> expiry dates ->
exact contract symbols. Needed for segments absent from the Ouroboros lake
(e.g. MCX), where there is no local contract list to enumerate.

Endpoints and response shapes verified against the official Fyers v3 docs
on 2026-12-16. Expiry-date ranges are capped at 366 days (Fyers limit).
"""
from datetime import date
from typing import Any

from database.auth_db import get_auth_token_broker
from services.broker_busy import BrokerBusyError, broker_busy_result
from services.history_service import import_broker_module
from utils.logging import get_logger

logger = get_logger(__name__)

MAX_EXPIRY_RANGE_DAYS = 366


def _handler(api_key: str):
    auth_token, _feed_token, broker_name = get_auth_token_broker(
        api_key, include_feed_token=True
    )
    if auth_token is None:
        return None, (False, {"status": "error", "message": "Invalid openalgo apikey"}, 403)
    if broker_name != "fyers":
        return None, (
            False,
            {"status": "error", "message": "Expired-F&O discovery is supported only for Fyers"},
            400,
        )
    broker_module = import_broker_module(broker_name)
    if broker_module is None or not hasattr(broker_module, "BrokerData"):
        return None, (False, {"status": "error", "message": "Broker-specific module not found"}, 404)
    handler = broker_module.BrokerData(auth_token)
    if not hasattr(handler, "get_expiry_dates") or not hasattr(handler, "get_expired_contracts"):
        return None, (
            False,
            {"status": "error", "message": "Broker plugin lacks expired-F&O discovery"},
            404,
        )
    return handler, None


def _execute(handler, method_name: str, args: tuple, label: str):
    try:
        resp = getattr(handler, method_name)(*args)
    except BrokerBusyError as e:
        return broker_busy_result(e, label)
    except Exception as e:
        logger.exception(f"{label} failed: {e}")
        upstream = getattr(getattr(e, "response", None), "status_code", None)
        http_code = upstream if isinstance(upstream, int) and 400 <= upstream < 500 else 502
        return False, {"status": "error", "message": str(e), "code": upstream or http_code}, http_code

    if resp.get("s") == "ok":
        return True, {"status": "success", "data": resp.get("data", {})}, 200
    if resp.get("s") == "no_data":
        empty = (
            {"expiry_dates": {"futures": [], "options": []}}
            if method_name == "get_expiry_dates"
            else {"contracts": {"futures": [], "options": []}}
        )
        return True, {"status": "success", "data": empty}, 200
    return False, {
        "status": "error",
        "message": resp.get("message") or f"Fyers returned status {resp.get('s')!r}",
        "code": resp.get("code"),
    }, 502


def get_expiry_dates(
    symbol: str, range_from: str, range_to: str, api_key: str
) -> tuple[bool, dict[str, Any], int]:
    """Futures/options expiry dates for one underlying within a <=366d range."""
    span = (date.fromisoformat(range_to) - date.fromisoformat(range_from)).days
    if span < 0:
        return False, {"status": "error", "message": "range_to is before range_from"}, 400
    if span > MAX_EXPIRY_RANGE_DAYS:
        return False, {
            "status": "error",
            "message": f"Range exceeds Fyers limit of {MAX_EXPIRY_RANGE_DAYS} days",
        }, 400
    handler, err = _handler(api_key)
    if err:
        return err
    return _execute(
        handler,
        "get_expiry_dates",
        (symbol, range_from, range_to, 1),
        f"expiry-dates for {symbol}",
    )


def get_expired_contracts(
    symbol: str, expiry_date: str, api_key: str
) -> tuple[bool, dict[str, Any], int]:
    """Exact expired futures/option symbols for one underlying and expiry."""
    handler, err = _handler(api_key)
    if err:
        return err
    return _execute(
        handler,
        "get_expired_contracts",
        (symbol, expiry_date),
        f"expired-contracts for {symbol} {expiry_date}",
    )
