"""Read-only daily market context for NSE/BSE indices using Zerodha Kite.

This module reports observable index price trends and a separate volatility
classification for India VIX. It does not infer news, FII/DII flows, breadth,
or trade probabilities.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from contracts import IST, completed_daily, safe_error, timestamp

INDEX_SPECS = {
    "FINNIFTY": {"exchange": "NSE", "aliases": ("NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES", "FINNIFTY")},
    "NIFTY 50": {
        "exchange": "NSE",
        "aliases": ("NIFTY 50", "NIFTY"),
    },
    "NIFTY BANK": {
        "exchange": "NSE",
        "aliases": ("NIFTY BANK", "BANKNIFTY"),
    },
    "SENSEX": {
        "exchange": "BSE",
        "aliases": ("SENSEX", "BSE SENSEX"),
    },
    "INDIA VIX": {
        "exchange": "NSE",
        "aliases": ("INDIA VIX", "INDIAVIX"),
    },
}


def _resolve_index_instruments(raw, exchange: str = "NSE") -> dict[str, dict]:
    """Resolve known index instruments from one exchange's instrument master."""
    frame = pd.DataFrame(raw)
    required = {"instrument_token", "tradingsymbol", "instrument_type", "segment", "exchange"}
    if frame.empty or not required.issubset(frame.columns):
        return {}

    exchange = str(exchange).strip().upper()
    frame["tradingsymbol"] = frame["tradingsymbol"].fillna("").astype(str).str.strip().str.upper()
    frame["segment"] = frame["segment"].fillna("").astype(str).str.upper()
    frame["exchange"] = frame["exchange"].fillna("").astype(str).str.upper()
    frame["instrument_type"] = frame["instrument_type"].fillna("").astype(str).str.upper()

    result = {}
    for canonical, spec in INDEX_SPECS.items():
        if spec["exchange"] != exchange:
            continue
        aliases = {alias.upper() for alias in spec["aliases"]}
        matches = frame[
            frame["exchange"].eq(exchange)
            & frame["tradingsymbol"].isin(aliases)
            & (frame["instrument_type"].eq("INDEX") | frame["segment"].isin({"INDICES", exchange}))
        ]
        if matches.empty:
            continue

        row = matches.iloc[0]
        try:
            token = int(row["instrument_token"])
        except (TypeError, ValueError, OverflowError):
            continue
        if token > 0:
            result[canonical] = {
                "instrument_token": token,
                "tradingsymbol": str(row["tradingsymbol"]),
                "exchange": exchange,
            }
    return result


def _summarise_candles(candles, name: str) -> dict:
    frame = pd.DataFrame(candles).copy()
    if frame.empty or not {"date", "close"}.issubset(frame.columns):
        raise ValueError("Index history is missing date/close candles")

    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame = (
        frame.dropna(subset=["date", "close"])
        .loc[lambda data: data["close"] > 0]
        .sort_values("date")
        .drop_duplicates("date", keep="last")
    )
    if len(frame) < 2:
        raise ValueError("At least two valid index closes are required")

    close = frame["close"].astype(float)
    latest = float(close.iloc[-1])
    previous = float(close.iloc[-2])
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])

    def pct(period):
        if len(close) <= period:
            return None
        base = float(close.iloc[-period - 1])
        return round((latest / base - 1) * 100, 2) if base else None

    change_1d = round((latest / previous - 1) * 100, 2) if previous else None

    if name == "INDIA VIX":
        # VIX is volatility, not a directional equity-market index.
        if change_1d is None:
            volatility_regime = "UNKNOWN"
        elif change_1d > 0.5:
            volatility_regime = "RISING_VOLATILITY"
        elif change_1d < -0.5:
            volatility_regime = "FALLING_VOLATILITY"
        else:
            volatility_regime = "STABLE_VOLATILITY"
        regime = "VOLATILITY_INDEX"
    else:
        volatility_regime = None
        if latest > ema20 > ema50:
            regime = "BULLISH_TREND"
        elif latest < ema20 < ema50:
            regime = "BEARISH_TREND"
        else:
            regime = "MIXED_OR_RANGE"

    return {
        "index": name,
        "latest_date": frame["date"].iloc[-1].isoformat(),
        "close": round(latest, 2),
        "change_1d_pct": change_1d,
        "return_5d_prior_pct": round((float(close.iloc[-6]) / float(close.iloc[-11]) - 1) * 100, 4)
        if len(close) >= 11
        else None,
        "return_5d_pct": pct(5),
        "return_20d_pct": pct(20),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "regime": regime,
        "volatility_regime": volatility_regime,
        "observations": int(len(frame)),
    }


def build_market_context(kite, calendar_days: int = 120) -> tuple[pd.DataFrame, dict]:
    """Fetch NIFTY 50, BANK NIFTY, SENSEX and India VIX daily context.

    NSE indices are resolved from kite.instruments("NSE"); SENSEX is resolved
    separately from kite.instruments("BSE"). Missing data is reported explicitly.
    """
    if calendar_days < 60:
        raise ValueError("calendar_days must be at least 60")

    instruments = {}
    failures = []
    for exchange in ("NSE", "BSE"):
        try:
            instruments.update(_resolve_index_instruments(kite.instruments(exchange), exchange))
        except Exception as exc:
            failures.append(
                {
                    "index": f"{exchange} instrument master",
                    "reason": safe_error(exc),
                }
            )

    end = datetime.now(IST)
    start = end - timedelta(days=calendar_days)
    rows = []

    for name, spec in INDEX_SPECS.items():
        instrument = instruments.get(name)
        if not instrument:
            failures.append(
                {
                    "index": name,
                    "reason": f"Index instrument not found in {spec['exchange']} master",
                }
            )
            continue
        try:
            candles = kite.historical_data(instrument["instrument_token"], start, end, "day")
            summary = _summarise_candles(completed_daily(candles, end), name)
            summary["tradingsymbol"] = instrument["tradingsymbol"]
            summary["exchange"] = instrument["exchange"]
            rows.append(summary)
        except Exception as exc:
            failures.append(
                {
                    "index": name,
                    "reason": safe_error(exc),
                }
            )

    frame = pd.DataFrame(rows)
    meta = {
        "requested_indices": len(INDEX_SPECS),
        "returned_indices": len(frame),
        "failures": failures,
        "status": "COMPLETE" if len(frame) == len(INDEX_SPECS) else "PARTIAL",
        "scope_note": (
            "NSE/BSE index technical context only; excludes global cues, news, FII/DII and sector breadth."
        ),
    }
    meta.update(
        source="Zerodha daily historical",
        retrieved_at_utc=timestamp().tz_convert("UTC").isoformat(),
        freshness="CHECK latest_date — completed daily observations",
    )
    return frame, meta
