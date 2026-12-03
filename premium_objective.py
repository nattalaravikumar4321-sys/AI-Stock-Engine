"""Read-only long-premium research arithmetic; no selection or exit-rule changes."""

from __future__ import annotations

from math import isfinite

from contracts import InputError
from risk import Costs, validate_option_candidate


def premium_scenario(entry, target_points=10.0, stop=None, lot_size=1, costs=None):
    """One hypothetical lot, buying at entry and selling at an observed target bid.

    The target is measured from the quoted entry ask, before adverse slippage.
    Neither target attainability nor a win probability can be inferred here.
    """
    try:
        entry, points, lot = float(entry), float(target_points), float(lot_size)
        stop = None if stop is None else float(stop)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InputError("Finite positive premium, target points and whole lot size required") from exc
    if (
        not all(isfinite(x) and x > 0 for x in (entry, points, lot))
        or int(lot) != lot
        or not isfinite(entry + points)
        or (stop is not None and (not isfinite(stop) or not 0 < stop < entry))
    ):
        raise InputError("Positive premium/points/whole lot required; stop must be below entry")
    charges = costs or Costs()
    qty = int(lot)
    target = entry + points
    slip = charges.slippage_bps / 10000
    buy = entry * (1 + slip)
    target_sell = target * (1 - slip)
    entry_fee = charges.fee(buy * qty, "BUY")
    target_fees = entry_fee + charges.fee(target_sell * qty, "SELL")
    gain = (target_sell - buy) * qty - target_fees
    loss = reward_risk = breakeven = None
    if stop is not None:
        stop_sell = stop * (1 - slip)
        loss = (buy - stop_sell) * qty + entry_fee + charges.fee(stop_sell * qty, "SELL")
        if gain > 0:
            reward_risk = gain / loss
            breakeven = 100 * loss / (gain + loss)
    reasons = []
    if stop is None:
        reasons.append("No premium stop specified; stop-based risk cannot be assessed")
    if gain <= 0:
        reasons.append("Requested target does not cover estimated round-trip costs")
    return dict(
        status="RESEARCH SCENARIO" if not reasons else "INCOMPLETE / UNFAVOURABLE SCENARIO",
        reasons=reasons,
        entry_ask_reference=entry,
        target_bid_reference=target,
        target_points=points,
        required_premium_move_pct=100 * points / entry,
        hypothetical_quantity=qty,
        gross_target_pnl=points * qty,
        estimated_entry_fill=buy,
        estimated_target_exit_fill=target_sell,
        estimated_target_round_trip_fees=target_fees,
        estimated_net_target_pnl=gain,
        premium_stop_reference=stop,
        estimated_stop_loss=loss,
        estimated_net_reward_risk=reward_risk,
        conditional_break_even_win_rate_pct=breakeven,
        full_premium_and_entry_fee_at_risk=buy * qty + entry_fee,
        assumption="One hypothetical lot; ask entry, bid exit, adverse slippage and editable fees. Quantity is not a sizing recommendation.",
        limitation="Break-even rate assumes only these win/loss outcomes; it is not a predicted win rate. Targets may never trade; stops can gap. Theta and IV changes are not forecast.",
    )


def quoted_premium_scenario(quote, target_points=10.0, stop=None, costs=None, now=None, calendar=None):
    """Do not promote an expired/stale/illiquid quote into a current scenario."""
    reasons = validate_option_candidate(quote, now=now, calendar=calendar)
    if reasons:
        return dict(status="WAIT", reasons=reasons, scenario=None)
    if quote.get("option_type") not in ("CE", "PE") or not quote.get("tradingsymbol"):
        return dict(status="WAIT", reasons=["Contract identity unavailable"], scenario=None)
    return dict(
        status="QUOTE CHECKS PASSED — RESEARCH ONLY",
        contract=quote["tradingsymbol"],
        option_type=quote["option_type"],
        expiry=quote["expiry"],
        quote_timestamp=quote["quote_timestamp"],
        reasons=[],
        scenario=premium_scenario(quote["ask"], target_points, stop, quote["lot_size"], costs),
        limitation="Quote checks do not establish stock setup eligibility or target attainability. Existing alert gates still apply.",
    )
