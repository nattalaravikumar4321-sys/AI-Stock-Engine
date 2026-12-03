"""Whole-lot long-option affordability; configurable estimated charges, no orders."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import floor, isfinite

from contracts import InputError, required_timestamp


@dataclass(frozen=True)
class Costs:
    brokerage_per_order: float = 20.0
    exchange_rate: float = 0.0003503
    sebi_rate: float = 0.000001
    gst_rate: float = 0.18
    stamp_buy_rate: float = 0.00003
    # NSE option premium sale rate effective 1 April 2026. Saved ledgers retain
    # their recorded assumptions until an explicit, flat-account cost phase.
    stt_sell_rate: float = 0.0015
    slippage_bps: float = 10.0

    def __post_init__(self):
        if any(not isfinite(v) or v < 0 for v in asdict(self).values()) or self.slippage_bps >= 10000:
            raise InputError("Costs must be finite nonnegative assumptions")

    def fee(self, turnover, side):
        if not isfinite(turnover) or turnover < 0 or side not in ("BUY", "SELL"):
            raise InputError("Invalid turnover or side")
        exchange = turnover * (self.exchange_rate + self.sebi_rate)
        tax = turnover * (self.stamp_buy_rate if side == "BUY" else self.stt_sell_rate)
        return round(
            self.brokerage_per_order + exchange + (self.brokerage_per_order + exchange) * self.gst_rate + tax,
            2,
        )


def size_option(ask, lot_size, capital, risk_budget=None, premium_stop=None, costs=None, max_lots=None):
    costs = costs or Costs()
    values = [ask, lot_size, capital] + ([] if risk_budget is None else [risk_budget])
    if any(not isfinite(float(x)) or float(x) <= 0 for x in values) or int(lot_size) != lot_size:
        raise InputError("Positive finite price, whole lot size, capital and risk budget required")
    if max_lots is not None and (int(max_lots) != max_lots or max_lots < 1):
        raise InputError("max_lots must be a positive integer")
    fill = ask * (1 + costs.slippage_bps / 10000)
    per_lot = fill * int(lot_size)
    n = floor(capital / per_lot)
    if risk_budget is not None:
        n = min(n, floor(risk_budget / per_lot))
    if max_lots is not None:
        n = min(n, int(max_lots))
    while n > 0 and (
        n * per_lot + costs.fee(n * per_lot, "BUY") > capital
        or (risk_budget is not None and n * per_lot + costs.fee(n * per_lot, "BUY") > risk_budget)
    ):
        n -= 1
    fees = costs.fee(n * per_lot, "BUY") if n else 0
    risk = None
    if premium_stop is not None:
        if not 0 < premium_stop < ask:
            raise InputError("Premium stop must be below ask and positive")
        sell_fill = premium_stop * (1 - costs.slippage_bps / 10000)
        risk = round(
            (fill - sell_fill) * lot_size * n
            + fees
            + (costs.fee(sell_fill * lot_size * n, "SELL") if n else 0),
            2,
        )
    return dict(
        status="AFFORDABLE — RESEARCH ONLY" if n else "NOT AFFORDABLE / WAIT",
        lots=n,
        quantity=n * lot_size,
        estimated_fill=fill,
        entry_fees=fees,
        capital_required=round(n * per_lot + fees, 2),
        worst_case_full_premium_loss=round(n * per_lot + fees, 2),
        risk_at_stop=risk,
        minimum_lot_cost=round(per_lot + costs.fee(per_lot, "BUY"), 2),
        warning="Full premium plus entry fees is at risk. Stops can gap; charges are configurable estimates, not a verified broker tariff.",
    )


def validate_quote(q, now=None, calendar=None, max_age_seconds=120, max_spread_pct=3.0, require_session=True):
    from contracts import IST, Calendar, timestamp

    current = timestamp(now)
    cal = calendar or Calendar.load()
    reasons = []

    def finite_positive(key):
        try:
            val = float(q.get(key, 0))
            return val if isfinite(val) and val > 0 else 0.0
        except (ValueError, TypeError):
            return 0.0

    bid, ask = finite_positive("bid"), finite_positive("ask")
    lot = finite_positive("lot_size")
    if not lot or int(lot) != lot:
        reasons.append("Unknown or invalid lot size")
    if not bid or not ask or ask < bid:
        reasons.append("Missing or crossed bid/ask")
    elif (ask - bid) / ((ask + bid) / 2) * 100 > max_spread_pct:
        reasons.append("Spread exceeds configured limit")
    if min(finite_positive("bid_qty"), finite_positive("ask_qty")) < lot or not lot:
        reasons.append("Insufficient displayed quantity for one lot")
    if not finite_positive("volume") or not finite_positive("oi"):
        reasons.append("Missing volume or OI")
    try:
        raw_time = q.get("quote_timestamp")
        if raw_time is None:
            raise InputError("Missing timestamp")
        t = timestamp(raw_time)
        if not 0 <= (current - t).total_seconds() <= max_age_seconds:
            reasons.append("Stale or future quote")
    except (ValueError, TypeError):
        reasons.append("Unknown quote timestamp")
    try:
        from datetime import datetime, time

        expiry = required_timestamp(q["expiry"]).tz_convert(IST).date()
        expiry_time = timestamp(datetime.combine(expiry, time(15, 30)))
        if current >= expiry_time:
            reasons.append("Expired contract")
    except (KeyError, ValueError, TypeError):
        reasons.append("Unknown expiry")
    if require_session and not cal.session_open(current):
        reasons.append("Outside verified regular NSE session or calendar unavailable")
    return reasons


def validate_option_candidate(q, now=None, calendar=None):
    """Recheck option AND spot evidence at use time; cached fresh flags are not proof."""
    from contracts import timestamp

    reasons = validate_quote(q, now, calendar)
    if q.get("assessment") != "REVIEW":
        reasons.append("Option assessment failed liquidity or model sanity checks")
    raw = q.get("spot_timestamp")
    try:
        if raw is None or not 0 <= (timestamp(now) - timestamp(raw)).total_seconds() <= 120:
            reasons.append("Underlying spot timestamp missing, stale or in the future")
    except (ValueError, TypeError):
        reasons.append("Underlying spot timestamp invalid")
    return reasons
