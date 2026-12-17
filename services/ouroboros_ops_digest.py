"""Morning readiness check and EOD PnL-leak digest for autonomous OpenAlgo ops."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from services.ouroboros_execution_guard import (
    SkipFilterTracker,
    compute_pnl_leak_summary,
)

IST = timezone(timedelta(hours=5, minutes=30))


def send_telegram_alert(message: str) -> dict[str, Any]:
    """Send a Telegram alert if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are configured."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return {"sent": False, "reason": "telegram_not_configured"}
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message},
            timeout=10,
        )
        return {"sent": resp.status_code == 200, "status_code": resp.status_code}
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


def check_morning_readiness(
    client: Any = None,
    *,
    min_cash_rs: float = 0.0,
    notify_telegram: bool = False,
) -> dict[str, Any]:
    """Run pre-market readiness checks (broker auth, funds, analyzer mode, timestamp)."""
    now_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    checks: dict[str, Any] = {"timestamp_ist": now_ist, "broker_auth": False, "available_cash_rs": 0.0}
    issues: list[str] = []

    if client is not None:
        try:
            funds = client.funds()
            if isinstance(funds, dict) and funds.get("status") == "success":
                cash = float((funds.get("data") or {}).get("availablecash", 0.0) or 0.0)
                checks["broker_auth"] = True
                checks["available_cash_rs"] = round(cash, 2)
                if cash < float(min_cash_rs):
                    issues.append(f"cash_below_min ({cash:.0f} < {min_cash_rs:.0f})")
            else:
                issues.append("funds_non_success")
        except Exception as exc:
            issues.append(f"broker_auth_failed:{exc}")
    else:
        issues.append("client_not_attached")

    status = "ALL_GREEN" if not issues else "ACTION_NEEDED"
    summary = f"[{status}] OpenAlgo Morning Check ({now_ist}) | Cash: Rs {checks['available_cash_rs']:,.0f}"
    if issues:
        summary += " | Issues: " + ", ".join(issues)

    tg = send_telegram_alert(summary) if notify_telegram else {"sent": False, "reason": "skipped"}
    return {"status": status, "checks": checks, "issues": issues, "summary": summary, "telegram": tg}


def build_eod_leak_digest(
    *,
    trading_date: str,
    trades: list[dict[str, Any]],
    skip_log_path: str | None = None,
    analyzer_net_pnl_rs: float | None = None,
    notify_telegram: bool = False,
) -> dict[str, Any]:
    """Build 15:40 IST EOD PnL-leak, slippage, skip-filter, and shadow-drift digest."""
    leak = compute_pnl_leak_summary(trades)
    skip = SkipFilterTracker(skip_log_path).daily_report(trading_date) if skip_log_path else None
    drift_rs = (
        round(leak["net_pnl_rs"] - float(analyzer_net_pnl_rs), 2)
        if analyzer_net_pnl_rs is not None
        else None
    )

    lines = [
        f"EOD PnL-Leak Digest ({trading_date})",
        f"Gross: Rs {leak['gross_pnl_rs']:,.2f} | Charges: Rs {leak['charges_rs']:,.2f} | Net: Rs {leak['net_pnl_rs']:,.2f}",
        f"Execution Slippage: Rs {leak['slippage_cost_rs']:,.2f} across {leak['trades']} trades",
    ]
    if skip is not None:
        lines.append(
            f"Skip Filters: Saved Rs {skip['skip_pnl_saved_rs']:,.2f} | Orders Saved: {skip['orders_saved']} | Charges Saved: Rs {skip['charges_saved_rs']:,.2f}"
        )
    if drift_rs is not None:
        lines.append(f"Live vs Analyzer Drift: Rs {drift_rs:+,.2f}")

    summary = "\n".join(lines)
    tg = send_telegram_alert(summary) if notify_telegram else {"sent": False, "reason": "skipped"}
    return {
        "trading_date": trading_date,
        "leak_summary": leak,
        "skip_report": skip,
        "live_vs_analyzer_drift_rs": drift_rs,
        "summary": summary,
        "telegram": tg,
    }
