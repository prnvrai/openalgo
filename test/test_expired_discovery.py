"""Expired F&O discovery: endpoint shapes and service validation.

Endpoint paths are pinned to the official Fyers v3 docs verified 2026-12-16:
/data/history/fno/expired/expiry-dates and
/data/history/fno/expired/underlying-symbols.
"""

import pytest

import broker.fyers.api.data as fyers_data
import services.expired_discovery_service as svc


def test_expiry_dates_endpoint_shape(monkeypatch):
    calls = []
    reply = {
        "s": "ok",
        "data": {"expiry_dates": {"futures": ["2025-01-30"], "options": ["2025-01-30"]}},
    }

    def fake(endpoint, token):
        calls.append((endpoint, token))
        return reply

    monkeypatch.setattr(fyers_data, "get_api_response", fake)
    resp = fyers_data.BrokerData("tok").get_expiry_dates(
        "MCX:GOLDPETM", "2025-01-01", "2025-03-31"
    )

    assert resp["s"] == "ok"
    assert calls[0][1] == "tok"
    endpoint = calls[0][0]
    assert endpoint.startswith("/data/history/fno/expired/expiry-dates?")
    assert "symbol=MCX%3AGOLDPETM" in endpoint
    assert "range_from=2025-01-01" in endpoint
    assert "range_to=2025-03-31" in endpoint
    assert "date_format=1" in endpoint


def test_expired_contracts_endpoint_shape(monkeypatch):
    calls = []
    reply = {
        "s": "ok",
        "data": {"contracts": {"futures": ["MCX:GOLD25JANFUT"], "options": []}},
    }

    def fake(endpoint, token):
        calls.append(endpoint)
        return reply

    monkeypatch.setattr(fyers_data, "get_api_response", fake)
    resp = fyers_data.BrokerData("tok").get_expired_contracts("MCX:GOLDPETM", "2025-01-30")

    assert resp["s"] == "ok"
    endpoint = calls[0]
    assert endpoint.startswith("/data/history/fno/expired/underlying-symbols?")
    assert "symbol=MCX%3AGOLDPETM" in endpoint
    assert "expiry_date=2025-01-30" in endpoint


def test_service_rejects_over_366d_without_broker_call(monkeypatch):
    called = []
    monkeypatch.setattr(svc, "_handler", lambda key: (called.append(key), None)[1])
    ok, payload, code = svc.get_expiry_dates(
        "MCX:GOLDPETM", "2018-01-01", "2020-01-01", "key"
    )
    assert (ok, code) == (False, 400)
    assert "366" in payload["message"]
    assert called == []


def test_service_rejects_reversed_range(monkeypatch):
    called = []
    monkeypatch.setattr(svc, "_handler", lambda key: (called.append(key), None)[1])
    ok, payload, code = svc.get_expiry_dates(
        "MCX:GOLDPETM", "2025-03-31", "2025-01-01", "key"
    )
    assert (ok, code) == (False, 400)
    assert "before" in payload["message"]
    assert called == []


def test_service_no_data_maps_to_empty_containers(monkeypatch):
    class Handler:
        def get_expiry_dates(self, *args):
            return {"s": "no_data"}

    monkeypatch.setattr(svc, "_handler", lambda key: (Handler(), None))
    ok, payload, code = svc.get_expiry_dates(
        "MCX:GOLDPETM", "2025-01-01", "2025-01-10", "key"
    )
    assert ok and code == 200
    assert payload["data"]["expiry_dates"] == {"futures": [], "options": []}
