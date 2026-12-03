"""Seven-factor stock research pipeline shared by live UI, reports and local alerts."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import pandas as pd

from contracts import IST, Calendar, InputError, required_timestamp, timestamp
from risk import validate_option_candidate
from timeframe_intelligence import frame_is_fresh


@dataclass(frozen=True)
class ResearchWeights:
    momentum_relative: float = 20
    technical_structure: float = 15
    volume_participation: float = 15
    derivatives: float = 15
    corporate_events: float = 15
    market_sector: float = 10
    execution_quality: float = 10

    def __post_init__(self):
        if (
            any(not math.isfinite(v) or v < 0 for v in asdict(self).values())
            or abs(sum(asdict(self).values()) - 100) > 1e-8
        ):
            raise InputError("Seven research weights must be finite, nonnegative and total 100")


def num(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def clip(v):
    return min(1.0, max(0.0, v))


def select_option(rows, direction, now=None, calendar=None):
    kind = "CE" if direction == "BULLISH" else "PE" if direction == "BEARISH" else None
    candidates = []
    for q in rows or []:
        if q.get("option_type") != kind:
            continue
        reasons = validate_option_candidate(q, now, calendar)
        if q.get("volatility_pricing") == "IV_RICH_REVIEW":
            reasons.append(
                "IV materially above trailing realized volatility; option buying rejected by configured heuristic"
            )
        if not reasons:
            candidates.append(q)
    return (
        sorted(
            candidates,
            key=lambda q: (
                (abs((num(q.get("delta")) or 0.5)) - 0.55) ** 2 + (num(q.get("spread_pct")) or 0) / 100
            ),
        )[0]
        if candidates
        else None
    )


def rank_opportunities(state, now=None, calendar=None, weights=None, limit=3):
    now = timestamp(now)
    cal = calendar or Calendar.load()
    w = weights or ResearchWeights()
    rows = []
    for r in state.get("analyses", []):
        symbol = r["symbol"]
        if str(symbol).replace(" ", "").upper() in {
            "NIFTY",
            "NIFTY50",
            "BANKNIFTY",
            "NIFTYBANK",
            "FINNIFTY",
            "MIDCPNIFTY",
            "NIFTYNXT50",
            "SENSEX",
            "BANKEX",
        }:
            continue
        daily = "BULLISH" if r.get("trend") == "UP" else "BEARISH" if r.get("trend") == "DOWN" else "NEUTRAL"
        direction = daily
        sign = 1 if direction == "BULLISH" else -1
        factors = {k: None for k in asdict(w)}
        reasons = []
        warnings = []
        r5 = num(r.get("return5_pct"))
        rsn = num(r.get("relative5_nifty_pct"))
        rss = num(r.get("relative5_sector_pct"))
        if r.get("weekly_ready") and None not in (r5, rsn, rss):
            factors["momentum_relative"] = (
                0.4 * clip(sign * r5 / 5) + 0.3 * clip(sign * rsn / 3) + 0.3 * clip(sign * rss / 3)
            )
        else:
            reasons.append("Five-session stock/benchmark/sector evidence incomplete")
        breakout = r.get("breakout5") if sign > 0 else r.get("breakdown5")
        retest = r.get("bullish_retest") if sign > 0 else r.get("bearish_retest")
        if num(r.get("ema20")) is not None and num(r.get("ema50")) is not None:
            factors["technical_structure"] = (0.4 if daily != "NEUTRAL" else 0) + (
                0.6 if breakout else 0.4 if retest else 0
            )
        if not breakout and not retest and not r.get("consolidating"):
            reasons.append("No breakout, retest or early compression structure")
        relative = num(r.get("relative_volume5"))
        if relative is not None:
            factors["volume_participation"] = clip((relative - 0.8) / 0.8)
        else:
            reasons.append("Five-session participation baseline missing")
        future = state.get("futures", {}).get(symbol)
        option = select_option(state.get("options", {}).get(symbol, []), direction, now, cal)
        if (
            future
            and future.get("freshness") == "LATEST_COMPLETED_SESSION"
            and future.get("as_of", r.get("candle_date")) == r.get("candle_date")
            and option
        ):
            alignment = future.get("positioning") in (
                ("LONG_BUILDUP_PROXY", "SHORT_COVERING_PROXY")
                if sign > 0
                else ("SHORT_BUILDUP_PROXY", "LONG_UNWINDING_PROXY")
            )
            history = option.get("oi_baseline_status") == "OBSERVED"
            factors["derivatives"] = 0.7 * int(alignment) + 0.3 * int(history)
            if not history:
                reasons.append(
                    "Option OI change needs an earlier captured quote; first snapshot cannot establish change"
                )
        else:
            reasons.append("Same-contract futures OI or valid directional option evidence missing")
        if option:
            factors["execution_quality"] = (
                1.0
                if num(option.get("spread_pct")) is not None and float(option["spread_pct"]) <= 1.5
                else 0.7
            )
        else:
            reasons.append("No fresh, liquid CE/PE meeting option-buying gates")
        calendar_events = state.get("event_calendar", {})
        events = calendar_events.get("next30", [])
        for event in events + calendar_events.get("undated", []):
            if event.get("symbol") == symbol and event.get("review_status") == "BLOCK":
                reasons.append("Recorded corporate-event review blocks this stock")
        event_health = state.get("event_health", {})
        event_current = False
        try:
            event_current = (
                event_health.get("status") == "COMPLETE"
                and 0 <= (now - required_timestamp(event_health["retrieved_at_utc"])).total_seconds() <= 1800
            )
        except (KeyError, ValueError, TypeError):
            pass
        if event_current:
            factors["corporate_events"] = 0.0  # Known absence of a catalyst does not add favorable points.
            for event in events:
                if event.get("symbol") != symbol:
                    continue
                delta = (required_timestamp(event["event_date"]).date() - now.tz_convert(IST).date()).days
                if 0 <= delta <= 1 and event.get("event_type") in (
                    "QUARTERLY_RESULTS",
                    "ANNUAL_RESULTS",
                    "MERGER_ACQUISITION",
                    "SPLIT",
                    "BONUS",
                ):
                    released = state.get("earnings_signals", {}).get(symbol, {})
                    if not (
                        released.get("source_verified") is True
                        and released.get("price_confirmed") is True
                        and released.get("published_at")
                        and required_timestamp(released["published_at"]) <= now
                    ):
                        reasons.append("Near-term earnings/material corporate event: gap/IV/settlement risk")
                warnings.append(
                    str(event["event_type"])
                    + " "
                    + str(event["event_date"])
                    + " "
                    + str(event["date_status"])
                )
            evidence = state.get("earnings_signals", {}).get(symbol)
            if (
                evidence
                and evidence.get("source_verified") is True
                and evidence.get("price_confirmed") is True
                and evidence.get("direction") == direction
            ):
                try:
                    if required_timestamp(evidence["available_at"]) <= now:
                        factors["corporate_events"] = 1.0
                except (KeyError, ValueError, TypeError):
                    pass
        else:
            reasons.append("Official event schedule coverage missing/stale; future event risk unknown")
        market = state.get("market")
        sector = state.get("sectors", {}).get(symbol)

        def fresh(context):
            try:
                return (
                    context.get("freshness") == "FRESH"
                    and 0 <= (now - required_timestamp(context["retrieved_at_utc"])).total_seconds() <= 1800
                    and context.get("session_date") == r.get("candle_date")
                )
            except (AttributeError, KeyError, ValueError, TypeError):
                return False

        if fresh(market) and fresh(sector):
            factors["market_sector"] = (
                int(market["direction"] == direction) + int(sector["direction"] == direction)
            ) / 2
            if market["direction"] != direction or sector["direction"] != direction:
                reasons.append("Market/sector direction does not confirm the stock thesis")
        else:
            reasons.append("Market/sector confirmation incomplete")
        timeframes = state.get("timeframes", {}).get(symbol, {})
        timeframe_fresh = timeframes.get("all_four_aligned") is True
        for minutes in (5, 15, 60):
            frame = timeframes.get("frames", {}).get(str(minutes), {})
            if not frame_is_fresh(frame, minutes, now, cal):
                timeframe_fresh = False
        if not timeframe_fresh:
            reasons.append("Daily/60m/15m/5m completed-bar directions not all confirmed or are stale")
        confirm = state.get("intraday", {}).get(symbol, {})
        if (
            confirm.get("direction") != direction
            or not confirm.get("triggered")
            or not confirm.get("complete")
        ):
            reasons.append("Stock trigger not confirmed on complete intraday evidence")
        try:
            if not 0 <= (now - required_timestamp(confirm["timestamp_utc"])).total_seconds() <= 600:
                reasons.append("Intraday trigger stale")
        except (KeyError, ValueError, TypeError):
            reasons.append("Intraday timestamp missing")
        close, atr, ema = num(r.get("close")), num(r.get("atr14")), num(r.get("ema20"))
        if close and atr and ema and abs(close - ema) > 2 * atr:
            reasons.append("Extended beyond two ATR; do not chase")
        if state.get("regime", {}).get("regime") == "HIGH_VOLATILITY":
            reasons.append("High-volatility market regime: manual review required")
        if not cal.session_open(now):
            reasons.append("Outside verified NSE regular session")
        expected = cal.previous_session(
            now.tz_convert(IST).date(),
            include=now.tz_convert(IST).hour * 60 + now.tz_convert(IST).minute >= 930,
        )
        if (
            r.get("mode") != "LIVE_READ_ONLY"
            or r.get("freshness") != "FRESH"
            or r.get("candle_date") != str(expected)
            or not r.get("calendar_verified")
        ):
            reasons.append("Daily source synthetic/stale or calendar not verified")
        if direction == "NEUTRAL":
            reasons.append("No directional daily thesis")
        breakdown = {k: round(asdict(w)[k] * (v if v is not None else 0), 3) for k, v in factors.items()}
        score = sum(breakdown.values())
        coverage = sum(asdict(w)[k] for k, v in factors.items() if v is not None)
        if score < 60:
            reasons.append("Research score below hypothesis threshold")
        if coverage < 100:
            reasons.append("Required factor coverage incomplete")
        trigger = num(r.get("high" if sign > 0 else "low"))
        valid = trigger is not None and atr is not None and atr > 0
        stop = trigger - sign * atr if valid else None
        target = trigger + sign * 2 * atr if valid else None
        if valid and min(trigger, stop, target) <= 0:
            valid = False
        if not valid:
            reasons.append("Conditional levels unavailable")
        live_price = num((option or {}).get("underlying_spot")) or num(
            timeframes.get("frames", {}).get("5", {}).get("close")
        )
        remaining_rr = None
        if live_price and valid:
            if abs(live_price - (ema or live_price)) > 2 * atr:
                reasons.append("Live underlying move extended beyond two ATR; no chasing")
            denominator = sign * (live_price - stop)
            remaining_rr = sign * (target - live_price) / denominator if denominator > 0 else None
            if remaining_rr is None or remaining_rr < 1.5:
                reasons.append("Insufficient remaining underlying reward/risk after observed move")
        decision = "TRADE WATCH" if not reasons else "DATA UNAVAILABLE" if not close or not atr else "WAIT"
        rows.append(
            {
                **r,
                "direction": direction,
                "option_bias": "CALL"
                if sign > 0 and direction != "NEUTRAL"
                else "PUT"
                if direction == "BEARISH"
                else "WAIT",
                "score": round(score, 2),
                "score_breakdown": breakdown,
                "factor_values": factors,
                "evidence_coverage_pct": coverage,
                "quality": "A" if score >= 80 and coverage == 100 else "B" if score >= 60 else "C",
                "decision": decision,
                "execution_status": decision,
                "as_of_utc": now.tz_convert("UTC").isoformat(),
                "wait_reasons": " | ".join(dict.fromkeys(reasons)),
                "event_risk": " | ".join(warnings)
                or ("No supplied scheduled material flags" if event_current else "UNKNOWN"),
                "confirmation_trigger": trigger if valid else None,
                "invalidation": stop if valid else None,
                "target_zone_reference": target if valid else None,
                "risk_reward": remaining_rr if remaining_rr is not None else 2.0 if valid else None,
                "live_underlying_reference": live_price,
                "setup_type": "BREAKOUT"
                if breakout
                else "RETEST"
                if retest
                else "COMPRESSION_WATCH"
                if r.get("consolidating")
                else "DEVELOPING",
                "option_evidence": option,
                "alert_eligible": decision == "TRADE WATCH",
                "capital_mode": "USER_MANAGES_CAPITAL_AND_ORDERS",
                "quantity_recommended": None,
                "model_evidence": state.get("model_evidence", {}).get(symbol, {"status": "NOT_TRAINED"}),
                "limitations": "Seven-factor research hypothesis, not a calibrated profit probability. No automatic order or sizing. Option premiums may diverge from spot direction.",
            }
        )
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame["_priority"] = frame.decision.map({"TRADE WATCH": 0, "WAIT": 1, "DATA UNAVAILABLE": 2})
        frame = (
            frame.sort_values(["_priority", "score", "symbol"], ascending=[True, False, True], kind="stable")
            .drop_duplicates("symbol")
            .drop(columns="_priority")
        )
        if limit is not None:
            frame = frame.head(limit)
        frame = frame.reset_index(drop=True)
        frame.insert(0, "rank", range(1, len(frame) + 1))
    return frame, dict(
        returned_count=len(frame),
        weights=asdict(w),
        score_note="Seven-factor heuristic research hypothesis; no probability claim.",
        selection_note="Up to three distinct qualified stocks; WAIT whenever any critical source/trigger/option gate fails. Capital and actual trading remain the user’s decision.",
    )
