"""Transparent intraday indicators for AI Stock Engine v0.8.1.

Read-only calculations on Zerodha 5-minute OHLCV candles. No order placement.
"""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from contracts import Calendar

IST = ZoneInfo("Asia/Kolkata")
REQUIRED = {"date", "open", "high", "low", "close", "volume"}
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
EXPECTED_SESSION_BARS = 75  # 09:15 through 15:25, inclusive, at 5-minute intervals


def _prepare_candles(candles: pd.DataFrame) -> pd.DataFrame:
    missing = REQUIRED - set(candles.columns)
    if missing:
        raise ValueError(f"Missing candle fields: {sorted(missing)}")
    df = candles.copy()
    dt = pd.to_datetime(df["date"], errors="coerce")
    if getattr(dt.dt, "tz", None) is None:
        dt = dt.dt.tz_localize(IST)
    else:
        dt = dt.dt.tz_convert(IST)
    df["date"] = dt
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=list(REQUIRED)).sort_values("date")
    df = df.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    if not np.isfinite(df[["open", "high", "low", "close", "volume"]].to_numpy()).all():
        raise ValueError("Non-finite intraday OHLCV")
    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be positive")
    if (df["volume"] < 0).any():
        raise ValueError("Volume cannot be negative")
    invalid = (df["high"] < df[["open", "close", "low"]].max(axis=1)) | (
        df["low"] > df[["open", "close", "high"]].min(axis=1)
    )
    if invalid.any():
        raise ValueError("Inconsistent OHLC candle")
    return df


def analyze_intraday(
    candles: pd.DataFrame,
    symbol: str = "UNKNOWN",
    now=None,
    interval_minutes: int = 5,
    relative_sessions: int = 10,
    candle_source: str = "Zerodha Kite historical_data (5minute)",
) -> dict:
    """Analyse latest session, excluding incomplete candles and reporting data quality.

    Candle timestamps are assumed to mark interval start. Relative volume compares
    the latest completed candle with the same clock-time slot in prior sessions.
    """
    if interval_minutes != 5:
        raise ValueError("v0.8 currently expects 5-minute candles")
    missing = REQUIRED - set(candles.columns)
    if missing:
        raise ValueError(f"Missing candle fields: {sorted(missing)}")

    raw_count = len(candles)
    raw_dates = pd.to_datetime(candles["date"], errors="coerce")
    raw_duplicate_count = int(raw_dates.duplicated(keep="last").sum())
    numeric = candles.copy()
    for col in ["open", "high", "low", "close", "volume"]:
        numeric[col] = pd.to_numeric(numeric[col], errors="coerce")
    invalid_row_count = int((numeric[list(REQUIRED)].isna().any(axis=1) | raw_dates.isna()).sum())

    df = _prepare_candles(candles)
    if df.empty:
        raise ValueError("No valid intraday candles supplied")

    now = pd.Timestamp(now or datetime.now(IST))
    if now.tzinfo is None:
        now = now.tz_localize(IST)
    else:
        now = now.tz_convert(IST)

    # Kite candle timestamps mark interval start; use only bars whose full
    # five-minute interval has elapsed.
    df = df[df["date"] + pd.Timedelta(minutes=interval_minutes) <= now].copy()
    df = df[(df["date"].dt.time >= SESSION_OPEN) & (df["date"].dt.time < SESSION_CLOSE)]
    if df.empty:
        raise ValueError("No completed regular-session candles available")

    df = df[df["date"].dt.date.map(Calendar.load().trading_day)]
    if df.empty:
        raise ValueError("No regular trading-day candles")
    df["session"] = df["date"].dt.date
    sessions = sorted(df["session"].unique())
    session = sessions[-1]
    today = df[df["session"] == session].copy().reset_index(drop=True)
    if len(today) < 4:
        raise ValueError("At least four completed 5-minute candles are required")

    latest = today.iloc[-1]
    latest_time = latest["date"]
    slot = latest_time.strftime("%H:%M")

    # Validate the exact first three expected opening-range bars, not merely
    # any three bars that happen to be present.
    expected_orb = {
        pd.Timestamp(f"{session} 09:15", tz=IST),
        pd.Timestamp(f"{session} 09:20", tz=IST),
        pd.Timestamp(f"{session} 09:25", tz=IST),
    }
    actual_orb = set(today["date"])
    missing_orb = sorted(ts.strftime("%H:%M") for ts in expected_orb - actual_orb)
    orb_ready = not missing_orb
    opening = today[today["date"].isin(expected_orb)]
    orb_high = float(opening["high"].max()) if orb_ready else None
    orb_low = float(opening["low"].min()) if orb_ready else None

    # During market hours, assess gaps only up to the latest completed candle.
    # After 15:30 IST, assess the entire regular session (09:15..15:25).
    observed_slots = set(today["date"])
    expected_to_latest = pd.date_range(
        start=pd.Timestamp(f"{session} 09:15", tz=IST),
        end=latest_time,
        freq="5min",
    )
    missing_to_latest = [ts for ts in expected_to_latest if ts not in observed_slots]
    session_expected_count = len(expected_to_latest)
    session_missing_count = len(missing_to_latest)
    session_closed = session < now.date() or now.time() >= SESSION_CLOSE
    full_session_slots = pd.date_range(
        start=pd.Timestamp(f"{session} 09:15", tz=IST),
        periods=EXPECTED_SESSION_BARS,
        freq="5min",
    )
    missing_full_session = [ts for ts in full_session_slots if ts not in observed_slots]
    if session_closed:
        session_status = "SESSION_COMPLETE" if not missing_full_session else "SESSION_PARTIAL"
        quality_missing_slots = missing_full_session
    else:
        session_status = "SESSION_IN_PROGRESS"
        quality_missing_slots = missing_to_latest

    typical = (today["high"] + today["low"] + today["close"]) / 3.0
    cum_vol = today["volume"].cumsum()
    vwap_series = (typical * today["volume"]).cumsum() / cum_vol.replace(0, pd.NA)
    vwap = float(vwap_series.iloc[-1]) if pd.notna(vwap_series.iloc[-1]) else None

    prior = df[(df["session"] < session) & (df["date"].dt.strftime("%H:%M") == slot)]
    prior = prior.groupby("session", as_index=False)["volume"].last().tail(relative_sessions)
    avg_slot_volume = float(prior["volume"].mean()) if len(prior) >= 3 else None
    relative_volume = (
        float(latest["volume"]) / avg_slot_volume if avg_slot_volume and avg_slot_volume > 0 else None
    )

    close = float(latest["close"])
    ema9 = float(today["close"].ewm(span=9, adjust=False).mean().iloc[-1])
    ema20 = float(today["close"].ewm(span=20, adjust=False).mean().iloc[-1])
    ema_ready = len(today) >= 20
    ema_bull = bool(ema_ready and close > ema9 > ema20)
    ema_bear = bool(ema_ready and close < ema9 < ema20)
    above_vwap = close > vwap if vwap is not None else False
    below_vwap = close < vwap if vwap is not None else False
    orb_breakout = bool(orb_ready and close > orb_high)
    orb_breakdown = bool(orb_ready and close < orb_low)

    retest_up = retest_down = False
    if orb_ready and len(today) >= 2:
        recent = today.tail(3)
        retest_up = bool((recent["low"] <= orb_high * 1.0015).any() and close > orb_high)
        retest_down = bool((recent["high"] >= orb_low * 0.9985).any() and close < orb_low)

    vol_confirm = relative_volume is not None and relative_volume >= 1.5
    bull_score = sum([ema_bull, above_vwap, orb_breakout, vol_confirm, retest_up])
    bear_score = sum([ema_bear, below_vwap, orb_breakdown, vol_confirm, retest_down])
    if bull_score >= 3 and orb_breakout:
        signal = "BULLISH WATCH"
    elif bear_score >= 3 and orb_breakdown:
        signal = "BEARISH WATCH"
    else:
        signal = "WATCH"

    age_minutes = max(
        0.0, (now - (latest_time + pd.Timedelta(minutes=interval_minutes))).total_seconds() / 60
    )
    data_quality = "GAPS_DETECTED" if quality_missing_slots else "OK"
    if raw_duplicate_count:
        data_quality = "DUPLICATES_REMOVED" if data_quality == "OK" else "GAPS_AND_DUPLICATES"
    if invalid_row_count:
        data_quality = "INVALID_ROWS_DROPPED" if data_quality == "OK" else data_quality + "_AND_INVALID_ROWS"

    # Keep the experimental setup visible in the same saved intraday record.
    # The evaluator is deliberately not used by automatic paper admission yet.
    from first_hour_strategy import evaluate_first_hour_pullback

    first_hour_setup = evaluate_first_hour_pullback(df, symbol=symbol, now=now)

    return {
        "symbol": symbol,
        "candle_source": candle_source,
        "session_date": str(session),
        "last_candle_time": latest_time.isoformat(),
        "latest_candle_age_minutes": round(age_minutes, 1),
        "is_latest_session_today": session == now.date(),
        "raw_candles_received": int(raw_count),
        "valid_candles_used": int(len(df)),
        "invalid_rows_dropped": invalid_row_count,
        "duplicate_timestamps_removed": raw_duplicate_count,
        "session_candles_observed": int(len(today)),
        "session_candles_expected_to_latest": int(session_expected_count),
        "session_missing_candles": int(session_missing_count),
        "session_status": session_status,
        "session_candles_expected_full": EXPECTED_SESSION_BARS,
        "session_candles_observed_full": int(len(observed_slots.intersection(set(full_session_slots)))),
        "session_missing_full_count": int(len(missing_full_session)) if session_closed else None,
        "session_missing_full_slots": ", ".join(ts.strftime("%H:%M") for ts in missing_full_session)
        if session_closed
        else "",
        "data_quality": data_quality,
        "opening_range_ready": bool(orb_ready),
        "opening_range_missing_slots": ", ".join(missing_orb) if missing_orb else "",
        "close": round(close, 2),
        "vwap": round(vwap, 2) if vwap is not None else None,
        "above_vwap": above_vwap,
        "below_vwap": below_vwap,
        "ema9": round(ema9, 2),
        "ema20": round(ema20, 2),
        "ema_momentum": "BULLISH"
        if ema_bull
        else "BEARISH"
        if ema_bear
        else "MIXED"
        if ema_ready
        else "WARMING_UP",
        "ema_ready": ema_ready,
        "orb_high": round(orb_high, 2) if orb_high is not None else None,
        "orb_low": round(orb_low, 2) if orb_low is not None else None,
        "orb_ready": bool(orb_ready),
        "orb_breakout": orb_breakout,
        "orb_breakdown": orb_breakdown,
        "retest_up": retest_up,
        "retest_down": retest_down,
        "relative_volume": round(relative_volume, 2) if relative_volume is not None else None,
        "relative_volume_observations": int(len(prior)),
        "relative_volume_basis": f"same 5-minute slot; {len(prior)} prior sessions"
        if relative_volume is not None
        else "insufficient same-slot history",
        "bullish_score": int(bull_score),
        "bearish_score": int(bear_score),
        "signal": signal,
        "signal_note": "Confluence count, not a probability or trade recommendation; manual validation required.",
        "completed_candles": int(len(today)),
        "first_hour_pullback": first_hour_setup,
    }


def analyze_intraday15(candles, symbol="UNKNOWN", now=None):
    """Independent completed 15-minute bars aggregated from exact 5-minute slots.

    A missing component invalidates the entire 15-minute bar; no interpolation.
    EMA warmup is explicit. Relative volume uses matching prior-session slots.
    """
    from contracts import timestamp

    current = timestamp(now).tz_convert(IST)
    data = _prepare_candles(pd.DataFrame(candles))
    data = data[
        (data.date + pd.Timedelta(minutes=5) <= current)
        & (data.date.dt.time >= SESSION_OPEN)
        & (data.date.dt.time < SESSION_CLOSE)
    ]
    data = data[data.date.dt.date.map(Calendar.load().trading_day)]
    bars = []
    for session, group in data.groupby(data.date.dt.date):
        origin = pd.Timestamp(f"{session} 09:15", tz=IST)
        groups = group.groupby(((group.date - origin).dt.total_seconds() // 900).astype(int))
        for slot, part in groups:
            start = origin + pd.Timedelta(minutes=int(slot) * 15)
            if start + pd.Timedelta(minutes=15) > current:
                continue
            expected = set(pd.date_range(start, periods=3, freq="5min"))
            if set(part.date) != expected:
                continue
            bars.append(
                dict(
                    date=start,
                    session=session,
                    open=float(part.open.iloc[0]),
                    high=float(part.high.max()),
                    low=float(part.low.min()),
                    close=float(part.close.iloc[-1]),
                    volume=float(part.volume.sum()),
                )
            )
    frame = pd.DataFrame(bars)
    if frame.empty:
        raise ValueError("No complete fifteen-minute regular-session bars")
    day = frame.session.max()
    latest_day = frame[frame.session == day].copy()
    last = latest_day.iloc[-1]
    ema9 = float(latest_day.close.ewm(span=9, adjust=False).mean().iloc[-1])
    ema20 = float(latest_day.close.ewm(span=20, adjust=False).mean().iloc[-1])
    ready = len(latest_day) >= 20
    direction = (
        "BULLISH"
        if ready and last.close > ema9 > ema20
        else "BEARISH"
        if ready and last.close < ema9 < ema20
        else "NEUTRAL"
    )
    expected = pd.date_range(pd.Timestamp(f"{day} 09:15", tz=IST), last.date, freq="15min")
    missing = len(set(expected) - set(latest_day.date))
    prior = frame[
        (frame.session < day) & (frame.date.dt.strftime("%H:%M") == last.date.strftime("%H:%M"))
    ].tail(10)
    relative = (
        float(last.volume / prior.volume.mean()) if len(prior) >= 3 and prior.volume.mean() > 0 else None
    )
    return dict(
        symbol=symbol,
        timeframe="15minute",
        source="Completed exact 3×5minute OHLCV aggregation",
        timestamp_utc=(last.date + pd.Timedelta(minutes=15)).tz_convert("UTC").isoformat(),
        session_date=str(day),
        observed_bars=len(latest_day),
        missing_bars_to_latest=missing,
        ema9=ema9,
        ema20=ema20,
        ema_ready=ready,
        direction=direction,
        relative_volume=relative,
        close=float(last.close),
        freshness="FRESH"
        if 0 <= (current - (last.date + pd.Timedelta(minutes=15))).total_seconds() <= 900
        and day == current.date()
        else "STALE",
        limitation="Higher timeframe context; unready EMAs or missing slots cannot confirm direction.",
    )
