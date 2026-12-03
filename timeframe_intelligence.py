"""Completed 5/15/60-minute OHLCV, past-only EMA/RSI/MACD/ATR and four-frame thesis."""

from __future__ import annotations

from datetime import time

import numpy as np
import pandas as pd

from contracts import IST, Calendar, InputError, required_timestamp, timestamp


def aggregate_bars(candles, minutes, now=None, calendar=None):
    if minutes not in (5, 15, 60):
        raise InputError("Supported intraday frames: 5/15/60 minutes")
    cal = calendar or Calendar.load()
    current = timestamp(now).tz_convert(IST)
    frame = pd.DataFrame(candles).copy()
    if not {"date", "open", "high", "low", "close", "volume"}.issubset(frame):
        raise InputError("Missing OHLCV")
    frame["date"] = frame.date.map(required_timestamp).map(lambda t: t.tz_convert(IST))
    if frame.date.duplicated().any():
        raise InputError("Duplicate timestamps in timeframe input")
    frame = frame.sort_values("date")
    for c in ("open", "high", "low", "close", "volume"):
        frame[c] = pd.to_numeric(frame[c], errors="raise")
    if not np.isfinite(frame[["open", "high", "low", "close", "volume"]].to_numpy()).all():
        raise InputError("Non-finite intraday OHLCV")
    if (
        (frame[["open", "high", "low", "close"]] <= 0).any().any()
        or (frame.volume < 0).any()
        or (frame.high < frame[["open", "low", "close"]].max(axis=1)).any()
        or (frame.low > frame[["open", "high", "close"]].min(axis=1)).any()
    ):
        raise InputError("Invalid intraday OHLCV")
    frame = frame[
        (frame.date + pd.Timedelta(minutes=5) <= current)
        & frame.date.dt.date.map(cal.trading_day)
        & (frame.date.dt.time >= time(9, 15))
        & (frame.date.dt.time < time(15, 30))
    ]
    result = []
    for day, group in frame.groupby(frame.date.dt.date):
        origin = pd.Timestamp(f"{day} 09:15", tz=IST)
        for slot, part in group.groupby(
            ((group.date - origin).dt.total_seconds() // (minutes * 60)).astype(int)
        ):
            start = origin + pd.Timedelta(minutes=int(slot) * minutes)
            end = start + pd.Timedelta(minutes=minutes)
            expected = set(pd.date_range(start, periods=minutes // 5, freq="5min"))
            if end > current or end.time() > time(15, 30) or set(part.date) != expected:
                continue
            result.append(
                dict(
                    date=start,
                    available_at=end,
                    open=float(part.open.iloc[0]),
                    high=float(part.high.max()),
                    low=float(part.low.min()),
                    close=float(part.close.iloc[-1]),
                    volume=float(part.volume.sum()),
                )
            )
    return pd.DataFrame(result)


def expected_bar_end(minutes, now=None, calendar=None):
    cal = calendar or Calendar.load()
    current = timestamp(now).tz_convert(IST)
    day = current.date()
    for _ in range(370):
        if cal.trading_day(day):
            origin = pd.Timestamp(f"{day} 09:15", tz=IST)
            close = pd.Timestamp(f"{day} 15:30", tz=IST)
            ends = [
                origin + pd.Timedelta(minutes=minutes * n)
                for n in range(1, 76)
                if origin + pd.Timedelta(minutes=minutes * n) <= close
                and origin + pd.Timedelta(minutes=minutes * n) <= current
            ]
            if ends:
                return ends[-1]
        day = cal.previous_session(day)
    raise InputError("No expected completed interval")


def frame_is_fresh(row, minutes, now=None, calendar=None):
    cal = calendar or Calendar.load()
    try:
        return cal.session_open(now) and required_timestamp(row["timestamp_utc"]) == expected_bar_end(
            minutes, now, cal
        )
    except (ValueError, KeyError, TypeError):
        return False


def technical_frame(bars, minutes, now=None, calendar=None):
    frame = pd.DataFrame(bars).copy()
    if len(frame) < 60:
        raise InputError("Timeframe requires 60 completed bars for indicator warmup")
    close = frame.close
    last = frame.iloc[-1]
    cal = calendar or Calendar.load()
    current = timestamp(now).tz_convert(IST)
    e9 = close.ewm(span=9, adjust=False).mean()
    e20 = close.ewm(span=20, adjust=False).mean()
    e50 = close.ewm(span=50, adjust=False).mean()
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    signal = macd.ewm(span=9, adjust=False).mean()
    change = close.diff()
    gain = change.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-change.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    rsi = rsi.mask((loss == 0) & (gain > 0), 100).mask((gain == 0) & (loss == 0), 50)
    tr = pd.concat(
        [frame.high - frame.low, (frame.high - close.shift()).abs(), (frame.low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = float(tr.ewm(alpha=1 / 14, adjust=False).mean().iloc[-1])
    session = frame[frame.date.dt.date == last.date.date()]
    pv = ((session.high + session.low + session.close) / 3 * session.volume).sum()
    vwap = float(pv / session.volume.sum()) if session.volume.sum() > 0 else None
    direction = (
        "BULLISH"
        if last.close > e20.iloc[-1] > e50.iloc[-1]
        else "BEARISH"
        if last.close < e20.iloc[-1] < e50.iloc[-1]
        else "NEUTRAL"
    )
    fresh = cal.session_open(current) and last.available_at == expected_bar_end(minutes, current, cal)
    return dict(
        timeframe=f"{minutes}minute",
        direction=direction,
        close=float(last.close),
        ema9=float(e9.iloc[-1]),
        ema20=float(e20.iloc[-1]),
        ema50=float(e50.iloc[-1]),
        macd=float(macd.iloc[-1]),
        macd_signal=float(signal.iloc[-1]),
        macd_hist=float((macd - signal).iloc[-1]),
        rsi14=float(rsi.iloc[-1]),
        atr14=atr,
        vwap=vwap,
        vwap_method="aggregated-bar session proxy",
        volume=float(last.volume),
        timestamp_utc=last.available_at.tz_convert("UTC").isoformat(),
        freshness="FRESH" if fresh else "STALE",
        completed_bars=len(frame),
        warmup_ready=True,
    )


def multi_timeframe(candles, daily_direction, now=None, calendar=None):
    results = {}
    missing = []
    for minutes in (5, 15, 60):
        try:
            results[str(minutes)] = technical_frame(
                aggregate_bars(candles, minutes, now, calendar), minutes, now, calendar
            )
        except (ValueError, TypeError) as exc:
            missing.append(str(minutes))
            results[str(minutes)] = {
                "timeframe": f"{minutes}minute",
                "freshness": "UNAVAILABLE",
                "direction": "NEUTRAL",
                "missing_reason": str(exc),
            }
    aligned = (
        not missing
        and daily_direction in ("BULLISH", "BEARISH")
        and all(
            r.get("direction") == daily_direction and r.get("freshness") == "FRESH" for r in results.values()
        )
    )
    return dict(
        frames=results,
        daily_direction=daily_direction,
        all_four_aligned=aligned,
        missing_frames=missing,
        note="Daily plus completed 60m/15m/5m; no current or future candle is used.",
    )
