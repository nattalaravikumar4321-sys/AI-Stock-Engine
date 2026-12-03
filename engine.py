"""Dynamic NSE research scanner with advanced daily technical indicators.

Read-only: this module never places orders. Scores are screening labels, not probabilities.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from dotenv import load_dotenv

from contracts import IST, UTC, Calendar, ReadOnlyKite, completed_daily, safe_error, timestamp
from version import VERSION
from weekly_intelligence import weekly_features

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
INSTRUMENT_CACHE = DATA_DIR / "nse_equity_instruments.csv"


class ResearchMarketData(ReadOnlyKite):
    """Bound multi-instrument quote URLs while retaining the broker call safeguards."""

    def quote(self, *instruments):
        fetch = super().__getattr__("quote")
        keys = instruments[0] if len(instruments) == 1 and isinstance(instruments[0], (list, tuple)) else instruments
        keys = list(dict.fromkeys(keys))
        quotes = {}
        for start in range(0, len(keys), 100):
            quotes.update(fetch(keys[start:start + 100]) or {})
        return quotes


def get_kite():
    from kiteconnect import KiteConnect

    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("KITE_API_KEY")
    token_path = BASE_DIR / ".access_token"
    if not api_key:
        raise RuntimeError("KITE_API_KEY is missing from local .env.")
    if not token_path.exists() or not token_path.read_text(encoding="utf-8").strip():
        raise RuntimeError("Local .access_token is missing or empty. Run login.py first.")
    kite = KiteConnect(api_key=api_key, timeout=12)
    kite.set_access_token(token_path.read_text(encoding="utf-8").strip())
    return ResearchMarketData(kite)


def _normalise_instruments(raw) -> pd.DataFrame:
    df = pd.DataFrame(raw)
    required = {"instrument_token", "tradingsymbol", "name", "instrument_type", "segment", "exchange"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Kite instrument master missing fields: {sorted(missing)}")
    eq = df[
        (df["exchange"].astype(str) == "NSE")
        & (df["segment"].astype(str) == "NSE")
        & (df["instrument_type"].astype(str) == "EQ")
    ].copy()
    eq["tradingsymbol"] = eq["tradingsymbol"].astype(str).str.strip()
    eq["name"] = eq["name"].fillna("").astype(str).str.strip()
    eq["instrument_token"] = pd.to_numeric(eq["instrument_token"], errors="coerce")
    eq = eq[(eq["tradingsymbol"] != "") & (eq["name"] != "") & eq["instrument_token"].notna()]
    eq = eq.drop_duplicates(subset=["exchange", "tradingsymbol"])
    eq["instrument_token"] = eq["instrument_token"].astype("int64")
    return eq.sort_values("tradingsymbol").reset_index(drop=True)


def load_nse_equity_universe(kite, refresh=False):
    if INSTRUMENT_CACHE.exists() and not refresh:
        modified = datetime.fromtimestamp(INSTRUMENT_CACHE.stat().st_mtime, IST).date()
        if modified == datetime.now(IST).date():
            cached = _normalise_instruments(pd.read_csv(INSTRUMENT_CACHE))
            if not cached.empty:
                return cached, "daily local cache"
    universe = _normalise_instruments(kite.instruments("NSE"))
    if universe.empty:
        raise RuntimeError("No NSE ordinary equity instruments found in Kite master.")
    temporary = INSTRUMENT_CACHE.with_suffix(".tmp")
    universe.to_csv(temporary, index=False)
    temporary.replace(INSTRUMENT_CACHE)
    INSTRUMENT_CACHE.with_suffix(".json").write_text(
        json.dumps(
            dict(
                source="Kite NSE instrument master",
                retrieved_at_utc=datetime.now(UTC).isoformat(),
                session_date=str(datetime.now(IST).date()),
                count=len(universe),
            )
        ),
        encoding="utf-8",
    )
    return universe, "fresh Kite NSE instrument master"


def load_nse_fno_equity_universe(kite, refresh=False):
    """Return NSE cash equities that have an active stock F&O contract.

    The cash-equity master is matched against the underlying `name` field in
    Zerodha's NFO instrument master. Index derivatives are excluded because
    they do not match an NSE EQ tradingsymbol.
    """
    equities, eq_source = load_nse_equity_universe(kite, refresh=refresh)
    derivatives = pd.DataFrame(kite.instruments("NFO"))
    required = {"name", "instrument_type", "expiry", "exchange"}
    missing = required - set(derivatives.columns)
    if missing:
        raise ValueError(f"Kite NFO instrument master missing fields: {sorted(missing)}")

    derivatives["name"] = derivatives["name"].fillna("").astype(str).str.strip().str.upper()
    derivatives["instrument_type"] = derivatives["instrument_type"].fillna("").astype(str)
    derivatives["expiry"] = pd.to_datetime(derivatives["expiry"], errors="coerce").dt.date
    today = datetime.now(IST).date()
    active = derivatives[
        (derivatives["exchange"].astype(str) == "NFO")
        & derivatives["instrument_type"].isin(["CE", "PE"])
        & (derivatives["expiry"].notna())
        & (derivatives["expiry"] >= today)
        & (derivatives["name"] != "")
    ]
    active_names = set(active["name"].unique())
    result = equities[equities["tradingsymbol"].str.upper().isin(active_names)].copy()
    result = result.sort_values("tradingsymbol").reset_index(drop=True)
    result.attrs["excluded_count"] = len(equities) - len(result)
    if result.empty:
        raise RuntimeError("No NSE EQ shares matched active NFO stock derivatives.")
    return result, f"{eq_source} + active NFO stock-underlying intersection"


def load_historical(kite, instrument_token, calendar_days=420, retries=3):
    end = datetime.now(IST)
    start = end - timedelta(days=calendar_days)
    for attempt in range(retries + 1):
        try:
            rows = kite.historical_data(int(instrument_token), start, end, "day")
            if not rows:
                raise ValueError("No daily candles returned")
            frame = completed_daily(rows, end)
            if frame.empty:
                raise ValueError("No completed daily candles")
            return frame
        except Exception as exc:
            message = str(exc).lower()
            status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            retryable = status in (429, 500, 502, 503, 504) or any(
                x in message
                for x in ("too many requests", "rate limit", "timeout", "temporarily unavailable")
            )
            if not retryable or attempt >= retries:
                raise
            time.sleep(min(2**attempt, 8))


def sample_candles(symbol, days=260, end="2026-11-12"):
    rng = np.random.default_rng(sum(ord(ch) for ch in symbol))
    dates = pd.bdate_range(end=pd.Timestamp(end).normalize(), periods=days)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.016, days)))
    open_ = close * (1 + rng.normal(0, 0.003, days))
    high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.01, days))
    low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.01, days))
    volume = rng.integers(100_000, 1_000_000, days)
    return pd.DataFrame(
        {"date": dates, "open": open_, "high": high, "low": low, "close": close, "volume": volume}
    )


def _rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    result = 100 - (100 / (1 + rs))
    result = result.mask((loss == 0) & (gain > 0), 100)
    result = result.mask((gain == 0) & (loss > 0), 0)
    return result.mask((gain == 0) & (loss == 0), 50)


def _technical_indicators(candles):
    df = candles.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["date", "open", "high", "low", "close", "volume"])
    df = df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    if len(df) < 55:
        raise ValueError(f"Only {len(df)} valid candles; minimum required is 55")
    if not np.isfinite(df[["open", "high", "low", "close", "volume"]].to_numpy()).all():
        raise ValueError("Non-finite OHLCV")
    if df["volume"].tail(20).sum() <= 0 or df["volume"].iloc[-1] <= 0:
        raise ValueError("Zero-volume history or latest candle")
    if (df[["open", "high", "low", "close"]] <= 0).any().any() or (df["volume"] < 0).any():
        raise ValueError("Invalid OHLCV values")
    if (
        (df["high"] < df[["open", "close", "low"]].max(axis=1))
        | (df["low"] > df[["open", "close", "high"]].min(axis=1))
    ).any():
        raise ValueError("Inconsistent OHLC candle")

    close, high, low, volume = df["close"], df["high"], df["low"], df["volume"]
    df["ema20"] = close.ewm(span=20, adjust=False).mean()
    df["ema50"] = close.ewm(span=50, adjust=False).mean()
    df["rsi14"] = _rsi(close, 14)

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    df["atr14"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    atr_safe = df["atr14"].replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_safe
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_safe
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    df["adx14"] = dx.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    df["plus_di"] = plus_di
    df["minus_di"] = minus_di

    df["avg_volume20"] = volume.shift(1).rolling(20).mean()
    df["volume_ratio"] = volume / df["avg_volume20"].replace(0, np.nan)
    df["prior_high20"] = high.shift(1).rolling(20).max()
    df["prior_low20"] = low.shift(1).rolling(20).min()
    df["return20_pct"] = close.pct_change(20) * 100
    df["return60_pct"] = close.pct_change(60) * 100

    # Daily-candle rolling VWAP proxy; this is NOT intraday session VWAP.
    typical = (high + low + close) / 3
    pv20 = (typical * volume).rolling(20).sum()
    vol20 = volume.rolling(20).sum()
    df["rolling_vwap20"] = pv20 / vol20.replace(0, np.nan)

    # Breakout/retest flags use only completed daily candles.
    df["breakout20"] = close > df["prior_high20"]
    df["breakdown20"] = close < df["prior_low20"]
    df["near_ema20"] = ((close - df["ema20"]).abs() / df["ema20"]) <= 0.015
    df["bullish_retest"] = (low <= df["ema20"] * 1.01) & (close > df["ema20"]) & (close > df["open"])
    df["bearish_retest"] = (high >= df["ema20"] * 0.99) & (close < df["ema20"]) & (close < df["open"])
    return df


def analyze(symbol, candles):
    df = _technical_indicators(candles)
    last = df.iloc[-1]
    bullish_trend = bool(last.close > last.ema20 > last.ema50)
    bearish_trend = bool(last.close < last.ema20 < last.ema50)
    volume_ok = bool(pd.notna(last.volume_ratio) and last.volume_ratio >= 1.5)
    adx_strong = bool(pd.notna(last.adx14) and last.adx14 >= 20)
    above_vwap = bool(pd.notna(last.rolling_vwap20) and last.close > last.rolling_vwap20)
    below_vwap = bool(pd.notna(last.rolling_vwap20) and last.close < last.rolling_vwap20)
    rsi_bull = bool(pd.notna(last.rsi14) and 50 <= last.rsi14 <= 68)
    rsi_bear = bool(pd.notna(last.rsi14) and 32 <= last.rsi14 <= 50)
    breakout = bool(last.breakout20)
    breakdown = bool(last.breakdown20)
    bull_retest = bool(last.bullish_retest)
    bear_retest = bool(last.bearish_retest)

    bull_score = (
        2 * int(bullish_trend)
        + 2 * int(breakout)
        + int(volume_ok)
        + int(adx_strong and last.plus_di > last.minus_di)
        + int(above_vwap)
        + int(rsi_bull)
        + int(bull_retest)
    )
    bear_score = (
        2 * int(bearish_trend)
        + 2 * int(breakdown)
        + int(volume_ok)
        + int(adx_strong and last.minus_di > last.plus_di)
        + int(below_vwap)
        + int(rsi_bear)
        + int(bear_retest)
    )
    direction = (
        "BULLISH"
        if bull_score >= 5 and bull_score > bear_score
        else "BEARISH"
        if bear_score >= 5 and bear_score > bull_score
        else "WATCH"
        if max(bull_score, bear_score) >= 3
        else "WAIT"
    )
    atr_pct = (last.atr14 / last.close * 100) if pd.notna(last.atr14) and last.close else np.nan
    bull_evidence = []
    bear_evidence = []
    if bullish_trend:
        bull_evidence.append("Close > EMA20 > EMA50")
    if bearish_trend:
        bear_evidence.append("Close < EMA20 < EMA50")
    if breakout:
        bull_evidence.append("20-session closing breakout")
    if breakdown:
        bear_evidence.append("20-session closing breakdown")
    if volume_ok:
        bull_evidence.append("Volume >= 1.5x 20-session average")
        bear_evidence.append("Volume >= 1.5x 20-session average")
    if adx_strong and last.plus_di > last.minus_di:
        bull_evidence.append("ADX trend strength with +DI leading")
    if adx_strong and last.minus_di > last.plus_di:
        bear_evidence.append("ADX trend strength with -DI leading")
    if above_vwap:
        bull_evidence.append("Above 20-session rolling VWAP proxy")
    if below_vwap:
        bear_evidence.append("Below 20-session rolling VWAP proxy")
    if rsi_bull:
        bull_evidence.append("RSI in bullish momentum band")
    if rsi_bear:
        bear_evidence.append("RSI in bearish momentum band")
    if bull_retest:
        bull_evidence.append("Bullish EMA20 retest")
    if bear_retest:
        bear_evidence.append("Bearish EMA20 retest")

    return {
        **weekly_features(candles),
        "symbol": symbol,
        "candle_date": str(last.date.date()),
        "close": round(float(last.close), 2),
        "prior_high20": float(last.prior_high20),
        "prior_low20": float(last.prior_low20),
        "high": float(last.high),
        "low": float(last.low),
        "timestamp_ist": timestamp(last.date).tz_convert(IST).isoformat(),
        "ema20": round(float(last.ema20), 2),
        "ema50": round(float(last.ema50), 2),
        "rsi14": round(float(last.rsi14), 2) if pd.notna(last.rsi14) else np.nan,
        "adx14": round(float(last.adx14), 2) if pd.notna(last.adx14) else np.nan,
        "atr14": round(float(last.atr14), 2) if pd.notna(last.atr14) else np.nan,
        "atr_pct": round(float(atr_pct), 2) if pd.notna(atr_pct) else np.nan,
        "volume_ratio": round(float(last.volume_ratio), 2) if pd.notna(last.volume_ratio) else np.nan,
        "rolling_vwap20": round(float(last.rolling_vwap20), 2) if pd.notna(last.rolling_vwap20) else np.nan,
        "return20_pct": round(float(last.return20_pct), 2) if pd.notna(last.return20_pct) else np.nan,
        "return60_pct": round(float(last.return60_pct), 2) if pd.notna(last.return60_pct) else np.nan,
        "bullish_score": int(bull_score),
        "bearish_score": int(bear_score),
        "direction": direction,
        "breakout20": breakout,
        "breakdown20": breakdown,
        "bullish_retest": bull_retest,
        "bearish_retest": bear_retest,
        "trend": "UP" if bullish_trend else "DOWN" if bearish_trend else "MIXED",
        "bullish_evidence": " | ".join(bull_evidence) or "No strong bullish confirmation",
        "bearish_evidence": " | ".join(bear_evidence) or "No strong bearish confirmation",
        "score_note": "Rule-based screening score; not a probability",
    }


def scan(
    mode="sample",
    max_symbols=5,
    scan_all=False,
    refresh_universe=False,
    request_pause=0.40,
    selected_symbols=None,
    progress_callback: Callable | None = None,
    fno_only=False,
    checkpoint_path=None,
    resume=False,
):
    if not scan_all and not 1 <= int(max_symbols) <= 2500:
        raise ValueError("max_symbols must be between 1 and 2500")
    if request_pause < 0.34:
        raise ValueError("request_pause must be at least 0.34 seconds for historical API rate protection")
    results, failures = [], []
    metadata = {"mode": mode, "universe_count": 0, "selected_count": 0, "universe_source": "not applicable"}

    if mode == "sample":
        symbols = ["SAMPLE_A", "SAMPLE_B", "SAMPLE_C", "SAMPLE_D"][:max_symbols]
        for i, symbol in enumerate(symbols, 1):
            demo = analyze(symbol, sample_candles(symbol))
            demo.update(
                mode="OFFLINE_DEMO",
                source="Synthetic fixture",
                freshness="SYNTHETIC",
                calendar_verified=False,
            )
            results.append(demo)
            if progress_callback:
                progress_callback(i, len(symbols), symbol, len(results), len(failures))
        metadata.update(universe_count=len(symbols), selected_count=len(symbols))
    elif mode == "zerodha":
        kite = get_kite()
        if not kite.profile():
            raise RuntimeError("Authenticated profile unavailable")
        if fno_only:
            universe, source = load_nse_fno_equity_universe(kite, refresh=refresh_universe)
        else:
            universe, source = load_nse_equity_universe(kite, refresh=refresh_universe)
        metadata.update(
            universe_count=len(universe),
            universe_source=source,
            universe_type="NSE F&O underlying stocks" if fno_only else "NSE EQ shares",
        )
        if selected_symbols:
            requested = list(
                dict.fromkeys(str(s).strip().upper() for s in selected_symbols if str(s).strip())
            )
            selected = universe[universe["tradingsymbol"].isin(requested)].copy()
            for missing in sorted(set(requested) - set(selected["tradingsymbol"])):
                failures.append(
                    {
                        "symbol": missing,
                        "error_type": "UnknownSymbol",
                        "reason": "Not found in current NSE EQ instrument master",
                    }
                )
        else:
            selected = universe if scan_all else universe.head(int(max_symbols))
        metadata["universe_snapshot"] = (
            universe[["tradingsymbol", "instrument_token", "name"]].to_dict("records")
            if "name" in universe
            else universe[["tradingsymbol", "instrument_token"]].to_dict("records")
        )
        metadata["universe_retrieved_at_utc"] = datetime.now(UTC).isoformat()
        metadata["eligible_count"] = len(universe)
        metadata["excluded_count"] = universe.attrs.get("excluded_count", 0)
        metadata["selected_count"] = len(selected)
        total = len(selected)
        checkpoint = Path(checkpoint_path) if checkpoint_path else None
        signature = dict(
            session=str(datetime.now(IST).date()),
            symbols=selected["tradingsymbol"].tolist(),
            fno_only=fno_only,
            engine_version=VERSION,
            tokens=selected["instrument_token"].astype(int).tolist(),
            completed_session=str(
                Calendar.load().previous_session(
                    datetime.now(IST).date(),
                    include=datetime.now(IST).hour * 60 + datetime.now(IST).minute >= 930,
                )
            ),
        )
        if resume and checkpoint and checkpoint.exists():
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            if saved["signature"] != signature:
                raise ValueError("Checkpoint belongs to another session/universe; start a fresh scan")
            results = saved["results"]
        completed = {r["symbol"] for r in results}
        for position, (_, row) in enumerate(selected.iterrows(), 1):
            symbol = str(row["tradingsymbol"])
            if symbol in completed:
                if progress_callback:
                    progress_callback(position, total, symbol, len(results), len(failures))
                continue
            try:
                candles = load_historical(kite, row["instrument_token"])
                row_result = analyze(symbol, candles)
                cal = Calendar.load()
                now = datetime.now(IST)
                expected = cal.previous_session(
                    now.date(), include=now.time() >= datetime.strptime("15:30", "%H:%M").time()
                )
                row_result.update(
                    source="Zerodha historical daily",
                    instrument_token=int(row["instrument_token"]),
                    company=row.get("name", ""),
                    mode="LIVE_READ_ONLY",
                    retrieved_at_utc=datetime.now(UTC).isoformat(),
                    freshness="FRESH" if row_result["candle_date"] == str(expected) else "STALE",
                    calendar_verified=cal.verified(expected),
                )
                results.append(row_result)
            except Exception as exc:
                failures.append(
                    {"symbol": symbol, "error_type": type(exc).__name__, "reason": safe_error(exc)}
                )
            if checkpoint:
                checkpoint.parent.mkdir(parents=True, exist_ok=True)
                temporary = checkpoint.with_suffix(".tmp")
                temporary.write_text(
                    json.dumps(dict(signature=signature, results=results, failures=failures), default=str),
                    encoding="utf-8",
                )
                temporary.replace(checkpoint)
            if progress_callback:
                progress_callback(position, total, symbol, len(results), len(failures))
            if request_pause and position < total:
                time.sleep(request_pause)
    else:
        raise ValueError("mode must be 'sample' or 'zerodha'")

    frame = pd.DataFrame(results)
    if not frame.empty:
        # Rank by the strongest side's score; this is an ordering aid, not a probability.
        frame["_top_score"] = frame[["bullish_score", "bearish_score"]].max(axis=1)
        frame = (
            frame.sort_values(
                ["_top_score", "bullish_score", "bearish_score", "symbol"],
                ascending=[False, False, False, True],
                kind="stable",
            )
            .drop(columns=["_top_score"])
            .reset_index(drop=True)
        )
    metadata.update(
        scanned=len(results),
        failed=len(failures),
        stale=int((frame.get("freshness", pd.Series(dtype=str)) == "STALE").sum()),
        as_of_utc=datetime.now(UTC).isoformat(),
    )
    return frame, failures, metadata
