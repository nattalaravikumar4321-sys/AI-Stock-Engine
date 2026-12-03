"""Point-in-time first-hour pivot/VWAP pullback research strategy.

This module produces experimental research signals from completed five-minute
underlying candles.  It never selects an option, places an order, or fabricates
historical option prices.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import time

import pandas as pd

from contracts import IST, InputError, timestamp
from intraday_analysis import _prepare_candles


@dataclass(frozen=True)
class FirstHourConfig:
    first_hour_end: time = time(10, 15)
    entry_cutoff: time = time(11, 30)
    pullback_lookback: int = 4
    pullback_min_fraction: float = 0.382
    pullback_max_fraction: float = 0.618
    pivot_tolerance_fraction: float = 0.002
    exhaustion_atr_multiple: float = 2.5
    minimum_reward_risk: float = 1.0

    def __post_init__(self):
        if not (
            self.first_hour_end < self.entry_cutoff
            and self.pullback_lookback >= 2
            and 0 < self.pullback_min_fraction <= self.pullback_max_fraction < 1
            and 0 <= self.pivot_tolerance_fraction <= 0.02
            and self.exhaustion_atr_multiple > 1
            and self.minimum_reward_risk > 0
        ):
            raise InputError("Invalid first-hour strategy configuration")


def floor_pivots(high: float, low: float, close: float) -> dict:
    values = [float(high), float(low), float(close)]
    if not all(math.isfinite(v) and v > 0 for v in values) or high < low:
        raise InputError("Invalid previous-session OHLC for floor pivots")
    high, low, close = values
    pivot = sum(values) / 3
    return {
        "pivot": pivot,
        "r1": 2 * pivot - low,
        "s1": 2 * pivot - high,
        "r2": pivot + (high - low),
        "s2": pivot - (high - low),
        "r3": high + 2 * (pivot - low),
        "s3": low - 2 * (high - pivot),
    }


def _result(symbol, session, status, reasons, cfg, **extra):
    config = asdict(cfg)
    config["first_hour_end"] = cfg.first_hour_end.strftime("%H:%M")
    config["entry_cutoff"] = cfg.entry_cutoff.strftime("%H:%M")
    return {
        "strategy_id": "FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1",
        "strategy_status": "EXPERIMENTAL_PAPER_ONLY",
        "symbol": symbol,
        "session_date": str(session),
        "status": status,
        "triggered": status == "SIGNAL",
        "reasons": reasons,
        "config": config,
        **extra,
    }


def evaluate_first_hour_pullback(candles, symbol="UNKNOWN", now=None, config=None):
    """Evaluate the latest completed candle without accessing future bars."""
    cfg = config or FirstHourConfig()
    current = timestamp(now).tz_convert(IST)
    frame = _prepare_candles(pd.DataFrame(candles))
    frame = frame[frame.date + pd.Timedelta(minutes=5) <= current].copy()
    frame = frame[(frame.date.dt.time >= time(9, 15)) & (frame.date.dt.time < time(15, 30))]
    if frame.empty:
        raise InputError("No completed regular-session candles")
    frame["session"] = frame.date.dt.date
    sessions = sorted(frame.session.unique())
    session = sessions[-1]
    if len(sessions) < 2:
        return _result(symbol, session, "WAIT_DATA", ["Previous session OHLC unavailable"], cfg)

    today = frame[frame.session == session].reset_index(drop=True)
    previous = frame[frame.session == sessions[-2]]
    pivots = floor_pivots(previous.high.max(), previous.low.min(), previous.close.iloc[-1])
    latest = today.iloc[-1]
    latest_clock = latest.date.time()
    common = {
        "available_at": (latest.date + pd.Timedelta(minutes=5)).tz_convert("UTC").isoformat(),
        "latest_candle_time": latest.date.isoformat(),
        "pivots": {k: round(v, 4) for k, v in pivots.items()},
    }
    if latest_clock < cfg.first_hour_end:
        return _result(symbol, session, "WAIT_FIRST_HOUR", ["First hour is not complete"], cfg, **common)
    if latest_clock > cfg.entry_cutoff:
        return _result(symbol, session, "MISSED_WINDOW", ["Entry cutoff has passed"], cfg, **common)

    expected = set(pd.date_range(f"{session} 09:15", periods=12, freq="5min", tz=IST))
    first_hour = today[today.date.isin(expected)]
    missing = sorted(ts.strftime("%H:%M") for ts in expected - set(first_hour.date))
    if missing:
        return _result(
            symbol, session, "WAIT_DATA", ["Missing first-hour candles: " + ", ".join(missing)], cfg, **common
        )

    typical = (today.high + today.low + today.close) / 3
    cumulative_volume = today.volume.cumsum()
    vwap_series = (typical * today.volume).cumsum() / cumulative_volume.replace(0, pd.NA)
    if pd.isna(vwap_series.iloc[-1]):
        return _result(symbol, session, "WAIT_DATA", ["Session VWAP unavailable"], cfg, **common)
    vwap = float(vwap_series.iloc[-1])
    hour_high, hour_low = float(first_hour.high.max()), float(first_hour.low.min())
    hour_range = hour_high - hour_low
    if hour_range <= 0:
        return _result(symbol, session, "NO_SETUP", ["First-hour range is invalid"], cfg, **common)

    hour_close = float(first_hour.close.iloc[-1])
    bullish = hour_high > pivots["r1"] and hour_close > pivots["pivot"]
    bearish = hour_low < pivots["s1"] and hour_close < pivots["pivot"]
    if bullish == bearish:
        return _result(
            symbol, session, "NO_SETUP", ["First-hour direction is not uniquely confirmed by pivots"], cfg,
            first_hour_high=hour_high, first_hour_low=hour_low, vwap=round(vwap, 4), **common
        )

    side = 1 if bullish else -1
    direction = "BULLISH" if bullish else "BEARISH"
    crossed = [pivots[k] for k in (("pivot", "r1", "r2", "r3") if bullish else ("pivot", "s1", "s2", "s3"))]
    crossed = [p for p in crossed if (hour_high >= p if bullish else hour_low <= p)]
    anchor = max(crossed) if bullish else min(crossed)
    targets = [pivots[k] for k in (("r1", "r2", "r3") if bullish else ("s1", "s2", "s3"))]
    targets = sorted((p for p in targets if side * (p - anchor) > 0), reverse=not bullish)
    if not targets:
        return _result(symbol, session, "NO_SETUP", ["No next pivot target is available"], cfg, **common)
    target = targets[0]

    after_hour = today[today.date.dt.time >= cfg.first_hour_end]
    recent = after_hour.tail(cfg.pullback_lookback)
    if len(recent) < 2:
        return _result(symbol, session, "WAIT_PULLBACK", ["Waiting for completed pullback candles"], cfg, **common)
    retrace = (hour_high - float(recent.low.min())) / hour_range if bullish else (float(recent.high.max()) - hour_low) / hour_range
    zone_ok = cfg.pullback_min_fraction <= retrace <= cfg.pullback_max_fraction
    near_anchor = (
        float(recent.low.min()) <= anchor * (1 + cfg.pivot_tolerance_fraction)
        if bullish else float(recent.high.max()) >= anchor * (1 - cfg.pivot_tolerance_fraction)
    )
    latest_open, latest_close = float(latest.open), float(latest.close)
    prior = recent.iloc[-2]
    confirmation = (
        latest_close > latest_open and latest_close > float(prior.high)
        if bullish else latest_close < latest_open and latest_close < float(prior.low)
    )
    vwap_ok = latest_close > vwap if bullish else latest_close < vwap

    true_range = pd.concat(
        [
            today.high - today.low,
            (today.high - today.close.shift()).abs(),
            (today.low - today.close.shift()).abs(),
        ], axis=1
    ).max(axis=1)
    atr = float(true_range.iloc[:-1].tail(14).mean()) if len(true_range) > 1 else 0
    exhausted = atr <= 0 or float(true_range.iloc[-1]) > cfg.exhaustion_atr_multiple * atr
    stop = float(recent.low.min()) if bullish else float(recent.high.max())
    risk = side * (latest_close - stop)
    reward = side * (target - latest_close)
    reward_risk = reward / risk if risk > 0 else 0

    reasons = []
    if not zone_ok:
        reasons.append("Pullback is outside the configured 38.2%-61.8% impulse zone")
    if not near_anchor:
        reasons.append("Pullback has not retested the crossed pivot")
    if not confirmation:
        reasons.append("Latest completed candle has not confirmed continuation")
    if not vwap_ok:
        reasons.append("Price is on the wrong side of session VWAP")
    if exhausted:
        reasons.append("Latest candle is an exhaustion-risk candle")
    if reward_risk < cfg.minimum_reward_risk:
        reasons.append("Next-pivot reward/risk is below the configured minimum")
    status = "SIGNAL" if not reasons else "WAIT_CONFIRMATION"
    return _result(
        symbol, session, status, reasons, cfg, direction=direction, entry=round(latest_close, 4),
        stop=round(stop, 4), target=round(target, 4), reward_risk=round(reward_risk, 3),
        vwap=round(vwap, 4), pivot_anchor=round(anchor, 4), pullback_fraction=round(retrace, 4),
        first_hour_high=round(hour_high, 4), first_hour_low=round(hour_low, 4), **common
    )
