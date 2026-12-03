"""NSE sector-index relative-strength scanner using Zerodha daily candles.

Uses the user's existing Kite Connect session and NSE index instrument master.
Scores are descriptive relative-performance ranks, not probabilities or signals.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from contracts import IST, completed_daily, safe_error, timestamp

SECTOR_SPECS = {
    "Auto": ("NIFTY AUTO", ("NIFTY AUTO",)),
    "Bank": ("NIFTY BANK", ("NIFTY BANK", "BANKNIFTY")),
    "Financial Services": ("NIFTY FIN SERVICE", ("NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES")),
    "FMCG": ("NIFTY FMCG", ("NIFTY FMCG",)),
    "IT": ("NIFTY IT", ("NIFTY IT",)),
    "Media": ("NIFTY MEDIA", ("NIFTY MEDIA",)),
    "Metal": ("NIFTY METAL", ("NIFTY METAL",)),
    "Pharma": ("NIFTY PHARMA", ("NIFTY PHARMA",)),
    "PSU Bank": ("NIFTY PSU BANK", ("NIFTY PSU BANK",)),
    "Realty": ("NIFTY REALTY", ("NIFTY REALTY",)),
    "Energy": ("NIFTY ENERGY", ("NIFTY ENERGY",)),
    "Infrastructure": ("NIFTY INFRA", ("NIFTY INFRA",)),
    "NIFTY 50": ("NIFTY 50", ("NIFTY 50", "NIFTY")),
}


def resolve_sector_instruments(raw) -> dict:
    frame = pd.DataFrame(raw)
    required = {"instrument_token", "tradingsymbol", "exchange", "segment", "instrument_type"}
    if frame.empty or not required.issubset(frame.columns):
        return {}
    frame["exchange"] = frame["exchange"].fillna("").astype(str).str.upper()
    frame["tradingsymbol"] = frame["tradingsymbol"].fillna("").astype(str).str.strip().str.upper()
    frame["segment"] = frame["segment"].fillna("").astype(str).str.upper()
    frame["instrument_type"] = frame["instrument_type"].fillna("").astype(str).str.upper()

    result = {}
    for label, (_, aliases) in SECTOR_SPECS.items():
        matches = frame[
            frame["exchange"].eq("NSE")
            & frame["tradingsymbol"].isin({a.upper() for a in aliases})
            & (frame["instrument_type"].eq("INDEX") | frame["segment"].isin({"INDICES", "NSE"}))
        ]
        if matches.empty:
            continue
        row = matches.iloc[0]
        try:
            token = int(row["instrument_token"])
        except (TypeError, ValueError, OverflowError):
            continue
        if token > 0:
            result[label] = {
                "instrument_token": token,
                "tradingsymbol": row["tradingsymbol"],
                "exchange": "NSE",
            }
    return result


def summarise_sector_history(candles, sector: str) -> dict:
    frame = pd.DataFrame(candles)
    if frame.empty or not {"date", "close"}.issubset(frame.columns):
        raise ValueError("Daily history must contain date and close")
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame = frame.dropna(subset=["date", "close"]).query("close > 0").sort_values("date")
    frame = frame.drop_duplicates("date", keep="last")
    if len(frame) < 2:
        raise ValueError("At least two valid daily closes are required")
    close = frame["close"].astype(float)

    def ret(period):
        if len(close) <= period:
            return None
        base = float(close.iloc[-period - 1])
        return round((float(close.iloc[-1]) / base - 1) * 100, 2) if base else None

    latest = float(close.iloc[-1])
    prev = float(close.iloc[-2])
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    trend = "BULLISH" if latest > ema20 > ema50 else "BEARISH" if latest < ema20 < ema50 else "MIXED"
    return {
        "sector": sector,
        "latest_date": frame["date"].iloc[-1].isoformat(),
        "close": round(latest, 2),
        "change_1d_pct": round((latest / prev - 1) * 100, 2) if prev else None,
        "return_5d_prior_pct": round((float(close.iloc[-6]) / float(close.iloc[-11]) - 1) * 100, 4)
        if len(close) >= 11
        else None,
        "return_5d_pct": ret(5),
        "return_20d_pct": ret(20),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "trend": trend,
        "observations": len(frame),
    }


def rank_sector_strength(sector_rows: list[dict]) -> pd.DataFrame:
    """Rank sectors by 5d/20d excess return versus NIFTY 50; no probability semantics."""
    benchmark = next((r for r in sector_rows if r["sector"] == "NIFTY 50"), None)
    rows = []
    for row in sector_rows:
        if row["sector"] == "NIFTY 50":
            continue
        item = dict(row)
        if benchmark and item.get("return_5d_pct") is not None and benchmark.get("return_5d_pct") is not None:
            item["relative_5d_pct"] = round(item["return_5d_pct"] - benchmark["return_5d_pct"], 2)
        else:
            item["relative_5d_pct"] = None
        if (
            benchmark
            and item.get("return_20d_pct") is not None
            and benchmark.get("return_20d_pct") is not None
        ):
            item["relative_20d_pct"] = round(item["return_20d_pct"] - benchmark["return_20d_pct"], 2)
        else:
            item["relative_20d_pct"] = None
        valid = [v for v in (item["relative_5d_pct"], item["relative_20d_pct"]) if v is not None]
        item["relative_strength_score"] = round(sum(valid) / len(valid), 2) if valid else None
        rows.append(item)
    result = pd.DataFrame(rows)
    if not result.empty:
        result = result.sort_values(
            ["relative_strength_score", "relative_5d_pct"],
            ascending=[False, False],
            na_position="last",
        ).reset_index(drop=True)
        result.insert(0, "rank", range(1, len(result) + 1))
        result["relative_bias"] = result["relative_strength_score"].apply(
            lambda x: (
                "LEADING"
                if pd.notna(x) and x > 0.25
                else "LAGGING"
                if pd.notna(x) and x < -0.25
                else "IN_LINE"
            )
        )
    return result


def build_sector_context(kite, calendar_days: int = 120) -> tuple[pd.DataFrame, dict]:
    if calendar_days < 60:
        raise ValueError("calendar_days must be at least 60")
    instruments = resolve_sector_instruments(kite.instruments("NSE"))
    start = datetime.now(IST) - timedelta(days=calendar_days)
    end = datetime.now(IST)
    rows, failures = [], []
    for label in SECTOR_SPECS:
        instrument = instruments.get(label)
        if not instrument:
            failures.append({"sector": label, "reason": "Index not found in NSE instrument master"})
            continue
        try:
            candles = kite.historical_data(instrument["instrument_token"], start, end, "day")
            row = summarise_sector_history(completed_daily(candles, end), label)
            row["tradingsymbol"] = instrument["tradingsymbol"]
            rows.append(row)
        except Exception as exc:
            failures.append({"sector": label, "reason": safe_error(exc)})
    benchmark = next((r for r in rows if r["sector"] == "NIFTY 50"), None)
    sector_rows = [r for r in rows if r["sector"] != "NIFTY 50"]
    ranked = rank_sector_strength(rows)
    meta = {
        "requested_series": len(SECTOR_SPECS),
        "returned_series": len(rows),
        "returned_sectors": len(sector_rows),
        "benchmark_available": benchmark is not None,
        "failures": failures,
        "status": "COMPLETE" if len(rows) == len(SECTOR_SPECS) else "PARTIAL",
        "methodology": (
            "Descriptive relative strength: average of available 5-session and 20-session "
            "sector returns minus NIFTY 50 returns. Positive means outperforming the "
            "benchmark over the measured windows; it is not a probability or trade signal."
        ),
    }
    meta.update(
        source="Zerodha daily historical",
        retrieved_at_utc=timestamp().tz_convert("UTC").isoformat(),
        freshness="CHECK latest_date — completed daily observations",
    )
    return ranked, meta
