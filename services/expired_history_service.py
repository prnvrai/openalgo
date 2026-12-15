"""Expired F&O historical data service (Fyers).

Unlike services.history_service (active contracts via the generic
/data/history endpoint, OHLCV+OI only), this path calls the broker's
expired-contracts candles endpoint, which additionally returns OI and
(option) Greeks per candle. The raw Fyers response (`columns` + `candles`)
is passed through so callers map values by column name.

Pacing note: this service deliberately does NOT use history_service's
~3 req/s slot limiter. The Fyers plugin's process-wide rate limiter already
paces every /data/ call by the trader's plan (Standard/Prime), and bulk
downloaders pace themselves client-side; stacking another 3 req/s ceiling
here would silently cap Prime downloads at a third of their budget.
"""

from typing import Any

from database.auth_db import get_auth_token_broker
from services.broker_busy import BrokerBusyError, broker_busy_result
from services.history_service import import_broker_module
from utils.logging import get_logger

logger = get_logger(__name__)


def get_expired_history(
    broker_symbol: str,
    resolution: str,
    start_date: str,
    end_date: str,
    include_oi: bool,
    include_greeks: bool,
    api_key: str,
) -> tuple[bool, dict[str, Any], int]:
    """Fetch one expired contract's candles via the logged-in Fyers session.

    Returns (success, payload, http_status). On success the payload `data`
    carries the raw Fyers layout: columns, candles, symbol, resolution,
    schema_version, greeks_at and fyers_status ("ok" or "no_data").
    """
    auth_token, _feed_token, broker_name = get_auth_token_broker(
        api_key, include_feed_token=True
    )
    if auth_token is None:
        return False, {"status": "error", "message": "Invalid openalgo apikey"}, 403
    if broker_name != "fyers":
        return (
            False,
            {"status": "error", "message": "Expired-history is currently supported only for Fyers"},
            400,
        )

    broker_module = import_broker_module(broker_name)
    if broker_module is None or not hasattr(broker_module, "BrokerData"):
        return False, {"status": "error", "message": "Broker-specific module not found"}, 404
    handler = broker_module.BrokerData(auth_token)
    if not hasattr(handler, "get_expired_history"):
        return False, {"status": "error", "message": "Broker plugin lacks get_expired_history"}, 404

    try:
        resp = handler.get_expired_history(
            broker_symbol, resolution, start_date, end_date, include_oi, include_greeks
        )
    except BrokerBusyError as e:
        return broker_busy_result(e, f"Expired history request for {broker_symbol}")
    except Exception as e:
        logger.exception(f"Error in expired_history for {broker_symbol}: {e}")
        # Preserve upstream 4xx (e.g. Fyers 422 validation) so clients can
        # treat deterministic validation failures differently from outages.
        upstream = getattr(getattr(e, "response", None), "status_code", None)
        http_code = upstream if isinstance(upstream, int) and 400 <= upstream < 500 else 502
        return False, {"status": "error", "message": str(e), "code": upstream or http_code}, http_code

    fyers_status = resp.get("s")
    if fyers_status in ("ok", "no_data"):
        return True, {
            "status": "success",
            "data": {
                "columns": resp.get("columns", []),
                "candles": resp.get("candles", []),
                "symbol": resp.get("symbol", broker_symbol),
                "resolution": resp.get("resolution", resolution),
                "schema_version": resp.get("schema_version"),
                "greeks_at": resp.get("greeks_at"),
                "fyers_status": fyers_status,
            },
        }, 200
    message = resp.get("message") or f"Fyers returned status {fyers_status!r}"
    # The Fyers plugin flattens HTTP errors into {"s": "error", "message":
    # "HTTP error: ... 422 Unprocessable Entity ..."}. Preserve that upstream
    # 4xx as a deterministic 422 so bulk clients can skip the contract instead
    # of retrying an unserviceable symbol forever.
    upstream_422 = "422" in str(message) and "Unprocessable" in str(message)
    return False, {
        "status": "error",
        "message": message,
        "code": 422 if upstream_422 else resp.get("code"),
    }, 422 if upstream_422 else 502
