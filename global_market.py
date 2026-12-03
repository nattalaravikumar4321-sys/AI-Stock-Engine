"""Free-source global market context using yfinance/Yahoo Finance.

Research/education only. Yahoo Finance data may be delayed, incomplete, throttled,
or unavailable. It is not an exchange-authorised real-time trading feed.
GIFT NIFTY is deliberately not fabricated or inferred in this release.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from contracts import safe_error, timestamp

GLOBAL_INSTRUMENTS = {
    "FTSE 100": {"ticker": "^FTSE", "group": "EUROPE_INDEX", "directional": False},
    "DAX": {"ticker": "^GDAXI", "group": "EUROPE_INDEX", "directional": False},
    "US Dollar Index": {"ticker": "DX-Y.NYB", "group": "MACRO", "directional": False},
    "S&P 500": {"ticker": "^GSPC", "group": "US_INDEX", "directional": True},
    "NASDAQ Composite": {"ticker": "^IXIC", "group": "US_INDEX", "directional": True},
    "Dow Jones": {"ticker": "^DJI", "group": "US_INDEX", "directional": True},
    "Nikkei 225": {"ticker": "^N225", "group": "ASIA_INDEX", "directional": True},
    "Hang Seng": {"ticker": "^HSI", "group": "ASIA_INDEX", "directional": True},
    "Shanghai Composite": {"ticker": "000001.SS", "group": "ASIA_INDEX", "directional": True},
    "USD/INR": {"ticker": "INR=X", "group": "MACRO", "directional": False},
    "Crude Oil WTI": {"ticker": "CL=F", "group": "MACRO", "directional": False},
    "US 10Y yield index": {"ticker": "^TNX", "group": "MACRO", "directional": False},
    "Gold": {"ticker": "GC=F", "group": "MACRO", "directional": False},
}


def _normalise_history(history: pd.DataFrame, name: str, ticker: str, group: str) -> dict:
    if history is None or history.empty or "Close" not in history.columns:
        raise ValueError("No daily Close history returned")
    close = pd.to_numeric(history["Close"], errors="coerce").dropna()
    close = close[close > 0]
    if len(close) < 2:
        raise ValueError("At least two valid daily closes are required")

    latest = float(close.iloc[-1])
    previous = float(close.iloc[-2])
    change_pct = (latest / previous - 1) * 100 if previous else None
    index = close.index[-1]
    if hasattr(index, "to_pydatetime"):
        observed = index.to_pydatetime()
    else:
        observed = pd.Timestamp(index).to_pydatetime()
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    observed_utc = observed.astimezone(timezone.utc)
    if observed_utc > datetime.now(timezone.utc):
        raise ValueError("Future global observation timestamp")

    return {
        "instrument": name,
        "ticker": ticker,
        "group": group,
        "latest_close": round(latest, 4),
        "previous_close": round(previous, 4),
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "observed_at_utc": observed_utc.isoformat(),
        "data_age_hours": round(
            max(0.0, (datetime.now(timezone.utc) - observed_utc).total_seconds() / 3600), 1
        ),
        "status": "OK",
        "freshness": "LAGGED_DAILY — not a live trading input",
        "source": "Yahoo via yfinance",
        "retrieved_at_utc": timestamp().tz_convert("UTC").isoformat(),
    }


def _sentiment(rows: list[dict]) -> dict:
    directional = [
        row
        for row in rows
        if row["group"] in {"US_INDEX", "ASIA_INDEX"}
        and row.get("change_pct") is not None
        and row.get("status") == "OK"
    ]
    if not directional:
        return {
            "label": "INSUFFICIENT_DATA",
            "score": None,
            "advancing": 0,
            "declining": 0,
            "used_indices": 0,
            "explanation": "Not enough global index data to calculate a sentiment reading.",
        }

    # Equal-weight breadth-style score, not a probability or return forecast.
    signs = [1 if row["change_pct"] > 0 else -1 if row["change_pct"] < 0 else 0 for row in directional]
    score = round(sum(signs) / len(signs) * 100, 1)
    advancing = sum(value > 0 for value in signs)
    declining = sum(value < 0 for value in signs)
    if score >= 33.3:
        label = "POSITIVE"
    elif score <= -33.3:
        label = "NEGATIVE"
    else:
        label = "MIXED"
    return {
        "label": label,
        "score": score,
        "advancing": advancing,
        "declining": declining,
        "used_indices": len(directional),
        "explanation": (
            "Equal-weight count of available US and Asian indices that rose or fell "
            "versus their latest prior close. This is a descriptive breadth score, "
            "not a probability or Indian-market opening prediction."
        ),
    }


def build_global_context(history_provider=None) -> tuple[pd.DataFrame, dict]:
    """Fetch latest daily observations. history_provider(ticker) may be injected in tests."""
    if history_provider is None:
        try:
            import yfinance as yf
        except ImportError as exc:
            raise RuntimeError(
                "The optional 'yfinance' package is missing. Install it with: python -m pip install yfinance"
            ) from exc

        def history_provider(ticker):
            return yf.Ticker(ticker).history(period="5d", interval="1d", auto_adjust=False, timeout=12)

    rows, failures = [], []
    for name, spec in GLOBAL_INSTRUMENTS.items():
        try:
            history = history_provider(spec["ticker"])
            row = _normalise_history(history, name, spec["ticker"], spec["group"])
            # More than 96 hours is flagged for review; weekends/holidays can cause this.
            if row["data_age_hours"] > 96:
                row["status"] = "POSSIBLY_STALE"
            rows.append(row)
        except Exception as exc:
            failures.append(
                {
                    "instrument": name,
                    "ticker": spec["ticker"],
                    "reason": safe_error(exc),
                }
            )

    frame = pd.DataFrame(rows)
    sentiment = _sentiment(rows)
    meta = {
        "provider": "Yahoo Finance public data via yfinance",
        "status": "COMPLETE" if len(rows) == len(GLOBAL_INSTRUMENTS) else "PARTIAL",
        "requested_instruments": len(GLOBAL_INSTRUMENTS),
        "returned_instruments": len(rows),
        "failures": failures,
        "global_sentiment": sentiment,
        "gift_nifty_status": "NOT_INCLUDED",
        "gift_nifty_note": (
            "No independently verified, stable free programmatic source is configured. "
            "GIFT NIFTY is omitted rather than estimated or fabricated."
        ),
        "data_note": (
            "Daily observations from Yahoo Finance via yfinance. May be delayed, "
            "throttled, incomplete or unavailable; check timestamps. Personal/research "
            "use only and subject to Yahoo Finance terms."
        ),
    }
    return frame, meta
