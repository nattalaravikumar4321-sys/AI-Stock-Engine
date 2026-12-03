"""Point-in-time five-completed-session stock research. No institutional identity inference."""

from __future__ import annotations

import numpy as np
import pandas as pd

from contracts import IST, Calendar, InputError, completed_daily, required_timestamp


def _streak(values):
    result = 0
    for value in reversed(list(values)):
        if not value:
            break
        result += 1
    return result


def weekly_features(candles, now=None, calendar=None):
    cal = calendar or Calendar.load()
    data = completed_daily(candles, now, cal).copy()
    if not {"date", "open", "high", "low", "close", "volume"}.issubset(data) or len(data) < 6:
        raise InputError("Five-session analysis needs six dated completed OHLCV bars")
    data["date"] = data.date.map(required_timestamp).map(lambda t: t.tz_convert(IST))
    for col in ("open", "high", "low", "close", "volume"):
        data[col] = pd.to_numeric(data[col], errors="raise")
    data = data.sort_values("date").drop_duplicates("date", keep="last")
    if not np.isfinite(data[["open", "high", "low", "close", "volume"]].to_numpy()).all():
        raise InputError("Non-finite weekly OHLCV")
    if (data[["open", "high", "low", "close"]] <= 0).any().any() or (data.volume < 0).any():
        raise InputError("Invalid weekly OHLCV")
    if (data.high < data[["open", "close", "low"]].max(axis=1)).any() or (
        data.low > data[["open", "close", "high"]].min(axis=1)
    ).any():
        raise InputError("Inconsistent weekly OHLCV")
    six = data.tail(6).copy()
    five = six.tail(5).copy()
    dates = list(six.date.dt.date)
    expected = [dates[-1]]
    for _ in range(5):
        expected.append(cal.previous_session(expected[-1]))
    continuous = dates == list(reversed(expected))
    before = float(six.close.iloc[0])
    close = float(five.close.iloc[-1])
    returns = five.close.pct_change().dropna()
    r5 = (close / before - 1) * 100
    prior_volume = data.volume.iloc[:-5].tail(20)
    baseline = float(prior_volume.mean()) if len(prior_volume) >= 5 and prior_volume.mean() > 0 else None
    rv5 = float(five.volume.mean()) / baseline if baseline else None
    relative_daily = five.volume / baseline if baseline else pd.Series([np.nan] * 5, index=five.index)
    gaps = (five.open.to_numpy() / six.close.iloc[:-1].to_numpy() - 1) * 100
    range5 = float(five.high.max() - five.low.min())
    range20 = float(data.high.tail(20).max() - data.low.tail(20).min())
    compression = range5 / range20 if range20 > 0 else None
    vol_slope = float(np.polyfit(range(5), five.volume.to_numpy(), 1)[0])
    spread = (five.high - five.low).replace(0, np.nan)
    clv = ((2 * five.close - five.high - five.low) / spread).fillna(0)
    mf = float((clv * five.volume).sum() / five.volume.sum()) if five.volume.sum() > 0 else None
    participation = (
        "UNAVAILABLE"
        if mf is None
        else "POTENTIAL_ACCUMULATION_PROXY"
        if r5 > 0 and mf > 0.2 and int((relative_daily >= 1).sum()) >= 3
        else "POTENTIAL_DISTRIBUTION_PROXY"
        if r5 < 0 and mf < -0.2 and int((relative_daily >= 1).sum()) >= 3
        else "MIXED_PARTICIPATION"
    )
    prior_high = float(six.high.iloc[:-1].max())
    prior_low = float(six.low.iloc[:-1].min())
    log_returns = np.log(data.close / data.close.shift()).dropna().tail(20)
    realized = float(log_returns.std(ddof=1) * np.sqrt(252) * 100) if len(log_returns) == 20 else None
    record = dict(
        weekly_ready=continuous,
        weekly_calendar_verified=all(cal.verified(d) for d in expected),
        weekly_as_of=str(dates[-1]),
        weekly_session_dates=[str(d) for d in dates[-5:]],
        return5_pct=round(r5, 4),
        return5_prior_pct=(float(data.close.iloc[-6]) / float(data.close.iloc[-11]) - 1) * 100
        if len(data) >= 11
        else None,
        highest5=float(five.high.max()),
        lowest5=float(five.low.min()),
        bullish_sessions5=int((five.close > five.open).sum()),
        bearish_sessions5=int((five.close < five.open).sum()),
        bullish_streak=_streak(five.close > five.open),
        bearish_streak=_streak(five.close < five.open),
        higher_highs5=int((five.high.diff() > 0).sum()),
        higher_lows5=int((five.low.diff() > 0).sum()),
        lower_highs5=int((five.high.diff() < 0).sum()),
        lower_lows5=int((five.low.diff() < 0).sum()),
        hh_hl_formation=bool((five.high.diff().dropna() > 0).all() and (five.low.diff().dropna() > 0).all()),
        lh_ll_formation=bool((five.high.diff().dropna() < 0).all() and (five.low.diff().dropna() < 0).all()),
        gap_up_sessions5=int((gaps > 0.25).sum()),
        gap_down_sessions5=int((gaps < -0.25).sum()),
        gap_changes5_pct=[round(float(v), 4) for v in gaps],
        avg_volume5=float(five.volume.mean()),
        relative_volume5=rv5,
        volume_spike_sessions5=int((relative_daily >= 1.5).sum()),
        volume_slope5=vol_slope,
        participation_proxy=participation,
        participation_note="OHLCV proxy only; not verified institutional buying/selling",
        price_volume_divergence="RISING_PRICE_FADING_VOLUME"
        if r5 > 0 and vol_slope < 0
        else "FALLING_PRICE_FADING_VOLUME"
        if r5 < 0 and vol_slope < 0
        else "NONE_DETECTED",
        compression5_vs20=compression,
        consolidating=bool(compression is not None and compression <= 0.45),
        breakout5=close > prior_high,
        breakdown5=close < prior_low,
        prior_high5=prior_high,
        prior_low5=prior_low,
        distance_to_support5_pct=(close / prior_low - 1) * 100,
        distance_to_resistance5_pct=(prior_high / close - 1) * 100,
        reversal_candidate="BULLISH_REVERSAL_PROXY"
        if float(five.close.iloc[2]) < float(five.close.iloc[0]) and (returns.tail(2) > 0).all()
        else "BEARISH_REVERSAL_PROXY"
        if float(five.close.iloc[2]) > float(five.close.iloc[0]) and (returns.tail(2) < 0).all()
        else None,
        realized_vol20_pct=realized,
        weekly_status="OK" if continuous else "MISSING_EXPECTED_SESSION",
        weekly_ohlcv=[
            dict(
                date=str(r.date.date()),
                open=float(r.open),
                high=float(r.high),
                low=float(r.low),
                close=float(r.close),
                volume=float(r.volume),
            )
            for r in five.itertuples()
        ],
    )
    if "delivery_pct" in five:
        v = pd.to_numeric(five.delivery_pct, errors="coerce")
        record["delivery_pct5_mean"] = (
            float(v.mean()) if v.notna().all() and v.between(0, 100).all() else None
        )
    else:
        record["delivery_pct5_mean"] = None
    return record


def attach_relative_strength(rows, market_rows, sector_rows, membership=None):
    benchmark = next((r for r in market_rows if r.get("index") == "NIFTY 50"), None)
    sector_map = {r["sector"]: r for r in sector_rows}
    mapping = membership or {}
    out = []
    for original in rows:
        r = original.copy()
        label = mapping.get(r["symbol"])
        sector = sector_map.get(label)
        r.update(sector=label or "UNKNOWN", relative5_nifty_pct=None, relative5_sector_pct=None)
        for context, key in [(benchmark, "relative5_nifty_pct"), (sector, "relative5_sector_pct")]:
            if (
                context
                and r.get("return5_pct") is not None
                and context.get("return_5d_pct") is not None
                and str(context.get("latest_date", ""))[:10] == r.get("weekly_as_of")
            ):
                r[key] = float(r["return5_pct"]) - float(context["return_5d_pct"])
        prior = r.get("return5_prior_pct")
        r["relative5_nifty_prior_pct"] = None
        r["relative_strength_acceleration_pct"] = None
        if (
            prior is not None
            and benchmark
            and benchmark.get("return_5d_prior_pct") is not None
            and r["relative5_nifty_pct"] is not None
        ):
            r["relative5_nifty_prior_pct"] = float(prior) - float(benchmark["return_5d_prior_pct"])
            r["relative_strength_acceleration_pct"] = (
                r["relative5_nifty_pct"] - r["relative5_nifty_prior_pct"]
            )
        r["relative_strength_status"] = (
            "ALIGNED_DATES"
            if r["relative5_nifty_pct"] is not None and r["relative5_sector_pct"] is not None
            else "MISSING_OR_MISALIGNED_BENCHMARK"
        )
        out.append(r)
    return out


def momentum_watchlists(rows):
    frame = pd.DataFrame(rows)
    if frame.empty:
        return {"bullish": [], "bearish": [], "emerging": []}
    valid = frame[frame.get("weekly_ready", pd.Series(False, index=frame.index)).eq(True)].copy()
    if valid.empty:
        return {"bullish": [], "bearish": [], "emerging": []}
    valid["_rs"] = pd.to_numeric(valid.get("relative5_nifty_pct"), errors="coerce")
    valid["_r"] = pd.to_numeric(valid["return5_pct"], errors="coerce")
    bull = valid[valid["_r"] > 0].sort_values(["_rs", "_r"], ascending=False, na_position="last")
    bear = valid[valid["_r"] < 0].sort_values(["_rs", "_r"], ascending=True, na_position="last")
    acceleration = pd.to_numeric(
        valid.get("relative_strength_acceleration_pct", pd.Series(index=valid.index, dtype=float)),
        errors="coerce",
    )
    early_volume = pd.to_numeric(valid["relative_volume5"], errors="coerce").ge(1.5) & valid["_r"].abs().le(2)
    emerging = valid[
        valid.get("consolidating", pd.Series(False, index=valid.index)).eq(True)
        | valid.get("reversal_candidate", pd.Series(index=valid.index, dtype=str)).notna()
        | (acceleration.ge(0.5) & early_volume)
    ].sort_values("relative_volume5", ascending=False, na_position="last")
    return {
        k: json_records(v.drop(columns=["_rs", "_r"]))
        for k, v in [("bullish", bull), ("bearish", bear), ("emerging", emerging)]
    }


def json_records(frame):
    import json

    return json.loads(frame.to_json(orient="records"))
