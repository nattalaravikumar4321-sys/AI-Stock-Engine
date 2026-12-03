"""Research-strategy governance and session-freshness rules.

These rules never place orders. They prevent stale research and failed historical
experiments from being presented as production-ready trading signals.
"""

from __future__ import annotations

from datetime import time

from contracts import IST, Calendar, timestamp


HISTORICAL_VALIDATION = {
    "status": "FAILED_PROFITABILITY_GATE",
    "scope": "Daily underlying-direction engineering proxy; not option P&L",
    "period": "2022-01-01 to 2026-11-27",
    "stocks": 10,
    "trades": 2232,
    "hit_rate_pct": 37.63,
    "profitable_accounts": 0,
    "walk_forward_profitable_folds": 0,
    "walk_forward_folds": 30,
    "real_money_allowed": False,
}

PAPER_STRATEGY_STATUS = "EXPERIMENTAL_PAPER_ONLY"


def active_shortlist_status(state, now=None, calendar=None):
    """Return whether a saved scan belongs to the currently active NSE session.

    Previous results remain in the saved state for audit, but are not current
    Top-Three candidates after the session closes or on non-trading days.
    """
    current = timestamp(now).tz_convert(IST)
    cal = calendar or Calendar.load()
    day = current.date()
    saved = str(state.get("scan_session") or "")
    result = {
        "active_shortlist": False,
        "scan_session": saved or None,
        "current_session": day.isoformat(),
    }
    if not cal.verified(day):
        return {**result, "shortlist_status": "CALENDAR_UNVERIFIED"}
    if not cal.trading_day(day):
        return {**result, "shortlist_status": "NON_TRADING_DAY"}
    if current.time() >= time(15, 30):
        return {**result, "shortlist_status": "SESSION_CLOSED"}
    if saved != day.isoformat():
        return {**result, "shortlist_status": "AWAITING_TODAYS_SCAN"}
    return {**result, "active_shortlist": True, "shortlist_status": "CURRENT_SESSION"}


def paper_risk_budget(virtual_capital, fraction=0.01):
    capital = float(virtual_capital)
    share = float(fraction)
    if capital <= 0 or not 0 < share <= 0.02:
        raise ValueError("Paper risk budget requires positive capital and a fraction up to 2%")
    return capital * share

