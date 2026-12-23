"""Lightweight multi-account signal broadcaster for OpenAlgo instances.

Runs alongside standalone AlgoMirror (never merge AlgoMirror's core into OpenAlgo):
- Dispatches a single order intent to multiple OpenAlgo instance URLs in parallel
- Applies per-account integer lot multipliers
- Enforces T3.1 idempotency (OrderIdempotencyStore) so retries never double-order
- Enforces T3.3 aggregate RMS / kill switch (AggregateRMS)
- Defaults to dry_run=True so testing never places a live order
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable

import requests

from services.ouroboros_safety import (
    AggregateRMS,
    OrderIdempotencyStore,
    make_intent_key,
)


def default_algomirror_url() -> str:
    return os.getenv("ALGOMIRROR_URL", "http://localhost:8000").strip()


@dataclass(frozen=True)
class AccountTarget:
    """One OpenAlgo broker instance participating in fan-out."""

    name: str
    base_url: str
    api_key: str
    multiplier: int = 1
    enabled: bool = True


def _default_post_order(target: AccountTarget, payload: dict[str, Any]) -> dict[str, Any]:
    url = target.base_url.rstrip("/") + "/api/v1/placeorder"
    resp = requests.post(url, json=payload, timeout=10)
    try:
        data = resp.json()
    except Exception:
        data = {"status": "error", "http_status": resp.status_code, "raw": resp.text[:200]}
    return {"http_status": resp.status_code, "body": data}


def broadcast_order_intent(
    targets: list[AccountTarget],
    *,
    strategy: str,
    symbol: str,
    exchange: str,
    action: str,
    base_qty: int,
    trading_date: str,
    price_type: str = "LIMIT",
    product: str = "MIS",
    price: float = 0.0,
    tag: str = "",
    dry_run: bool = True,
    idempotency_store: OrderIdempotencyStore | None = None,
    rms: AggregateRMS | None = None,
    sender_fn: Callable[[AccountTarget, dict[str, Any]], dict[str, Any]] | None = None,
    max_workers: int = 5,
) -> dict[str, Any]:
    """Fan out one order intent across enabled OpenAlgo instances safely."""
    side = str(action).strip().upper()
    if side not in ("BUY", "SELL") or int(base_qty) <= 0:
        return {"ok": False, "reason": "invalid_order_params", "results": []}

    active = [t for t in targets if t.enabled and int(t.multiplier) > 0]
    if not active:
        return {"ok": False, "reason": "no_enabled_targets", "results": []}

    send = sender_fn or _default_post_order

    def _dispatch_one(target: AccountTarget) -> dict[str, Any]:
        qty = int(base_qty) * int(target.multiplier)
        key = make_intent_key(
            strategy=f"{strategy}:{target.name}",
            symbol=symbol,
            exchange=exchange,
            action=side,
            qty=qty,
            trading_date=trading_date,
            tag=tag,
        )

        if rms is not None:
            allowed, rms_reason = rms.check_order(
                account=target.name,
                symbol=symbol,
                action=side,
                qty=qty,
            )
            if not allowed:
                return {
                    "account": target.name,
                    "ok": False,
                    "status": "blocked_rms",
                    "reason": rms_reason,
                    "qty": qty,
                    "intent_key": key,
                }

        if idempotency_store is not None:
            claimed, existing = idempotency_store.claim_intent(
                key,
                {"account": target.name, "symbol": symbol, "action": side, "qty": qty, "dry_run": dry_run},
            )
            if not claimed:
                return {
                    "account": target.name,
                    "ok": False,
                    "status": "blocked_duplicate",
                    "reason": f"duplicate_intent:{existing.get('status')}",
                    "qty": qty,
                    "intent_key": key,
                }

        payload = {
            "apikey": target.api_key,
            "strategy": strategy,
            "symbol": symbol,
            "exchange": exchange,
            "action": side,
            "quantity": str(qty),
            "pricetype": price_type,
            "product": product,
            "price": str(price),
        }

        if dry_run:
            if idempotency_store is not None:
                idempotency_store.record_result(key, "dry_run_ok", detail="simulated_only")
            return {
                "account": target.name,
                "ok": True,
                "status": "dry_run_ok",
                "qty": qty,
                "intent_key": key,
                "payload_preview": {k: v for k, v in payload.items() if k != "apikey"},
            }

        try:
            res = send(target, payload)
            body = res.get("body") if isinstance(res, dict) else {}
            ok = isinstance(body, dict) and body.get("status") == "success"
            order_id = str(body.get("orderid") or (body.get("data") or {}).get("orderid") or "") or None
            if idempotency_store is not None:
                idempotency_store.record_result(
                    key,
                    "sent" if ok else "failed",
                    order_id=order_id,
                    detail=str(body.get("message", ""))[:180] if isinstance(body, dict) else "",
                )
            if ok and rms is not None:
                rms.record_fill(symbol, side, qty)
            return {
                "account": target.name,
                "ok": ok,
                "status": "sent" if ok else "failed",
                "order_id": order_id,
                "qty": qty,
                "intent_key": key,
            }
        except Exception as exc:
            if idempotency_store is not None:
                idempotency_store.record_result(key, "error", detail=f"{type(exc).__name__}:{exc}"[:180])
            return {
                "account": target.name,
                "ok": False,
                "status": "error",
                "reason": f"{type(exc).__name__}: {exc}",
                "qty": qty,
                "intent_key": key,
            }

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(active))) as pool:
        futs = [pool.submit(_dispatch_one, t) for t in active]
        for fut in as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda r: r["account"])
    ok_count = sum(1 for r in results if r["ok"])
    return {
        "ok": ok_count == len(active),
        "dry_run": dry_run,
        "total_targets": len(active),
        "succeeded": ok_count,
        "failed": len(active) - ok_count,
        "results": results,
    }


def check_algomirror_health(url: str | None = None, *, timeout_sec: float = 2.0) -> dict[str, Any]:
    """Best-effort reachability check for the standalone AlgoMirror companion app."""
    target = (url or default_algomirror_url()).rstrip("/")
    try:
        resp = requests.get(target, timeout=timeout_sec)
        return {"url": target, "reachable": resp.status_code < 500, "http_status": resp.status_code}
    except Exception as exc:
        return {"url": target, "reachable": False, "error": type(exc).__name__}
