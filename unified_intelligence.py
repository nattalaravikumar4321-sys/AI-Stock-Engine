"""Single deterministic research decision pipeline shared by UI and scheduled reports."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import pandas as pd

from contracts import IST, Calendar, InputError, Mode, required_timestamp, timestamp


@dataclass(frozen=True)
class Weights:
    trend: float = 30
    structure: float = 25
    participation: float = 15
    market: float = 15
    sector: float = 15

    def __post_init__(self):
        if (
            any(not math.isfinite(v) or v < 0 for v in asdict(self).values())
            or abs(sum(asdict(self).values()) - 100) > 0.001
        ):
            raise InputError("Weights must be finite, nonnegative and sum to 100")


def number(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def build_unified_shortlist(
    analyses, market=None, sectors=None, filings=None, intraday=None, limit=3, now=None, weights=None
):
    if not 1 <= limit <= 3:
        raise InputError("Shortlist supports 1–3 unique stocks")
    w = weights or Weights()
    now = timestamp(now)
    frame = pd.DataFrame(analyses)
    rows = []

    def fresh_context(context):
        if not context or context.get("freshness") != "FRESH":
            return False
        try:
            if context.get("timeframe") == "day":
                current = now.tz_convert(IST)
                expected = Calendar.load().previous_session(
                    current.date(), include=current.hour * 60 + current.minute >= 930
                )
                return (
                    context.get("session_date") == str(expected)
                    and 0 <= (now - required_timestamp(context["retrieved_at_utc"])).total_seconds() <= 900
                )
            return 0 <= (now - required_timestamp(context["timestamp_utc"])).total_seconds() <= 900
        except (KeyError, ValueError, TypeError):
            return False

    for r in frame.to_dict("records"):
        if r.get("symbol") is None or pd.isna(r.get("symbol")):
            continue
        symbol = str(r.get("symbol", "")).strip().upper()
        if not symbol or symbol in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"):
            continue
        bull, bear = number(r.get("bullish_score")), number(r.get("bearish_score"))
        direction = (
            "BULLISH"
            if bull is not None and bear is not None and bull > bear
            else "BEARISH"
            if bull is not None and bear is not None and bear > bull
            else "NEUTRAL"
        )
        bullish = direction == "BULLISH"
        reasons = []
        if not Calendar.load().session_open(now):
            reasons.append("Outside verified NSE regular session")
        parts = {}
        # Correlated EMA, VWAP, RSI and ADX are NOT independently added.
        parts["trend"] = (
            w.trend if r.get("trend") == ("UP" if bullish else "DOWN") and direction != "NEUTRAL" else 0
        )
        breakout = (r.get("breakout20", False) if bullish else r.get("breakdown20", False)) is True
        retest = (r.get("bullish_retest", False) if bullish else r.get("bearish_retest", False)) is True
        parts["structure"] = w.structure * (1 if breakout else 0.7 if retest else 0)
        if not breakout and not retest:
            reasons.append("No completed breakout or retest setup")
        vol = number(r.get("volume_ratio"))
        parts["participation"] = w.participation * min(max((vol - 1) / 0.5, 0), 1) if vol is not None else 0
        coverage = (
            (w.trend if r.get("trend") in ("UP", "DOWN", "MIXED") else 0)
            + (w.structure if "breakout20" in r or "bullish_retest" in r else 0)
            + (w.participation if vol is not None else 0)
        )
        for key, ctx, weight in [
            ("market", market, w.market),
            ("sector", (sectors or {}).get(symbol), w.sector),
        ]:
            if fresh_context(ctx):
                coverage += weight
                aligned = ctx.get("direction") == direction
                parts[key] = weight if aligned else 0
                if not aligned:
                    reasons.append(f"{key} direction conflicts or is neutral")
            else:
                parts[key] = 0
                reasons.append(f"{key} context missing/stale")
        score = round(sum(parts.values()), 2)
        close, atr, ema = number(r.get("close")), number(r.get("atr14")), number(r.get("ema20"))
        extended = bool(close and atr and ema and abs(close - ema) > 2 * atr)
        if extended:
            reasons.append("Extended beyond two ATR from EMA20 — avoid chasing")
        if direction == "NEUTRAL" or score < 60:
            reasons.append("Insufficient directional evidence")
        if r.get("freshness") != "FRESH":
            reasons.append("Daily candles stale, synthetic or freshness unavailable")
        if not r.get("calendar_verified", False):
            reasons.append("Official session calendar not verified")
        if r.get("mode") != Mode.LIVE_READ_ONLY:
            reasons.append("Not authenticated live research data")
        candle = r.get("candle_date")
        try:
            day = pd.Timestamp(candle).date()
            t = now.tz_convert(IST)
            expected = Calendar.load().previous_session(t.date(), include=t.hour * 60 + t.minute >= 930)
            if day != expected:
                reasons.append("Daily evidence not from latest completed session")
        except (ValueError, TypeError):
            reasons.append("Daily timestamp unavailable")
        event_rows = pd.DataFrame(filings)
        event_risk = "UNKNOWN — filings not refreshed"
        if filings is None:
            reasons.append("Filings not refreshed; event risk unknown")
        if filings is not None:
            event_risk = "No supplied filing flags; future events may be missing"
        if not event_rows.empty and "symbol" in event_rows:
            events = event_rows[event_rows.symbol == symbol]
            if not events.empty:
                event_risk = "Official filing present — review original; impact uncertain"
                reasons.append("Unreviewed event risk")
        confirm = (intraday or {}).get(symbol, {})
        if (
            not fresh_context(confirm)
            or confirm.get("direction") != direction
            or not confirm.get("complete", False)
            or not confirm.get("triggered", False)
        ):
            reasons.append("Fresh completed intraday trigger not confirmed")
        # Option liquidity and affordability are a separate mandatory screen.
        status = "WAIT" if reasons else "TRADE WATCH"
        if close is None or atr is None or atr <= 0:
            status = "DATA UNAVAILABLE"
            reasons.append("ATR or underlying price unavailable")
        trigger = number(r.get("high" if bullish else "low")) if direction != "NEUTRAL" else None
        stop = trigger - atr if bullish and trigger and atr else trigger + atr if trigger and atr else None
        target = (
            trigger + 2 * atr
            if bullish and trigger and atr
            else trigger - 2 * atr
            if trigger and atr
            else None
        )
        valid_levels = (
            trigger is not None and stop is not None and target is not None and min(trigger, stop, target) > 0
        )
        rows.append(
            {
                **r,
                "symbol": symbol,
                "direction": direction,
                "score": score,
                "quality": "A" if score >= 80 and coverage >= 90 else "B" if score >= 60 else "C",
                "option_bias": "CALL" if bullish else "PUT" if direction == "BEARISH" else "WAIT",
                "setup_type": "BREAKOUT" if breakout else "RETEST" if retest else "DEVELOPING",
                "as_of_utc": now.tz_convert("UTC").isoformat(),
                "score_breakdown": parts,
                "evidence_coverage_pct": coverage,
                "event_risk": event_risk,
                "extended": extended,
                "decision": status,
                "execution_status": status,
                "wait_reasons": " | ".join(reasons),
                "confirmation_trigger": trigger if valid_levels else None,
                "invalidation": stop if valid_levels else None,
                "target_zone_reference": target if valid_levels else None,
                "risk_reward": 2.0 if valid_levels else None,
                "level_method": "Conditional break of latest completed candle; 1 ATR invalidation / 2 ATR research reference. Not live entry or premium targets.",
                "limitations": "Relative heuristic score, never a probability. Option liquidity, full-premium affordability and live spot validation required.",
            }
        )
    ranked = pd.DataFrame(rows)
    if not ranked.empty:
        ranked = (
            ranked.sort_values(
                ["score", "evidence_coverage_pct", "symbol"], ascending=[False, False, True], kind="stable"
            )
            .drop_duplicates("symbol")
            .head(limit)
            .reset_index(drop=True)
        )
        ranked.insert(0, "rank", range(1, len(ranked) + 1))
    return ranked, dict(
        status="OK" if rows else "NO DATA",
        returned_count=len(ranked),
        weights=asdict(w),
        score_note="Heuristic evidence score, not a probability; missing factors reduce coverage.",
        selection_note="Research shortlist only; use option risk and intraday confirmation screens.",
    )
