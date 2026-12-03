"""Read-only futures OI and option snapshot history with explicit baseline horizons."""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import timedelta
from pathlib import Path

import pandas as pd

from contracts import (
    BASE,
    IST,
    Calendar,
    InputError,
    completed_daily,
    required_timestamp,
    timestamp,
)


class OptionHistory:
    def __init__(self, path=None):
        self.path = Path(path or BASE / "data/option_snapshots.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS quotes(contract TEXT NOT NULL,at TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(contract,at))"
            )

    def observe(self, row, now=None):
        current = timestamp(now)
        raw = row.get("quote_timestamp")
        if raw is None:
            return {
                **row,
                "oi_change": None,
                "oi_change_pct": None,
                "oi_baseline_status": "TIMESTAMP_MISSING",
            }
        at = required_timestamp(raw)
        oi = row.get("oi")
        if (
            not 0 <= (current - at).total_seconds() <= 120
            or oi is None
            or not math.isfinite(float(oi))
            or float(oi) <= 0
        ):
            return {
                **row,
                "oi_change": None,
                "oi_change_pct": None,
                "oi_baseline_status": "CURRENT_QUOTE_INVALID",
            }
        contract = str(row["tradingsymbol"])
        previous = None
        with sqlite3.connect(self.path) as db:
            old = db.execute(
                "SELECT at,payload FROM quotes WHERE contract=? ORDER BY at DESC LIMIT 300", (contract,)
            ).fetchall()
            for old_at, payload in old:
                delta = (at - required_timestamp(old_at)).total_seconds()
                if 60 <= delta <= 4 * 86400:
                    previous = json.loads(payload)
                    break
            db.execute(
                "INSERT OR IGNORE INTO quotes VALUES(?,?,?)",
                (contract, at.tz_convert("UTC").isoformat(), json.dumps(row, default=str, allow_nan=False)),
            )
        result = {
            **row,
            "oi_change": None,
            "oi_change_pct": None,
            "oi_baseline_status": "NO_PRIOR_OBSERVATION",
        }
        if previous and previous.get("oi") and previous.get("lot_size") == row.get("lot_size"):
            result.update(
                oi_change=float(oi) - float(previous["oi"]),
                oi_change_pct=(float(oi) / float(previous["oi"]) - 1) * 100,
                oi_baseline_timestamp=previous["quote_timestamp"],
                oi_baseline_status="OBSERVED",
                oi_change_horizon="SINCE_PREVIOUS_CAPTURE — not necessarily daily exchange change",
            )
        return result

    def export(self, start=None, end=None):
        rows = []
        with sqlite3.connect(self.path) as db:
            for at, payload in db.execute("SELECT at,payload FROM quotes ORDER BY at"):
                if start and required_timestamp(at) < required_timestamp(start):
                    continue
                if end and required_timestamp(at) > required_timestamp(end):
                    continue
                q = json.loads(payload)
                q.update(timestamp=at, source="Authorized Zerodha quote capture")
                rows.append(q)
        return pd.DataFrame(rows)


def futures_context(kite, symbol, now=None, master=None, calendar=None):
    current = timestamp(now).tz_convert(IST)
    cal = calendar or Calendar.load()
    table = pd.DataFrame(master if master is not None else kite.instruments("NFO"))
    if not {"exchange", "name", "instrument_type", "expiry", "instrument_token"}.issubset(table):
        raise InputError("Futures instrument metadata unavailable")
    table["expiry_day"] = pd.to_datetime(table.expiry, errors="coerce").dt.date
    active = table[
        (table.exchange == "NFO")
        & (table.name.astype(str).str.upper() == symbol)
        & (table.instrument_type == "FUT")
        & (table.expiry_day >= current.date())
    ].sort_values("expiry_day")
    if active.empty:
        raise InputError("No current stock future for OI research")
    contract = active.iloc[0]
    bars = kite.historical_data(
        int(contract.instrument_token), current - timedelta(days=30), current, "day", oi=True
    )
    frame = completed_daily(bars, current, cal).sort_values("date")
    if len(frame) < 6 or "oi" not in frame:
        raise InputError("Six completed same-contract futures sessions with OI required")
    last = frame.tail(6).copy()
    oi = pd.to_numeric(last.oi, errors="coerce")
    close = pd.to_numeric(last.close, errors="coerce")
    if not oi.map(lambda v: math.isfinite(v) and v > 0).all():
        raise InputError("Futures OI missing/invalid")
    dates = [required_timestamp(v).tz_convert(IST).date() for v in last.date]
    if any(cal.previous_session(dates[i]) != dates[i - 1] for i in range(1, 6)):
        raise InputError("Missing futures OI session; rollover not spliced")
    price_change = (float(close.iloc[-1]) / float(close.iloc[0]) - 1) * 100
    oi_change = (float(oi.iloc[-1]) / float(oi.iloc[0]) - 1) * 100
    positioning = (
        "LONG_BUILDUP_PROXY"
        if price_change > 0 and oi_change > 0
        else "SHORT_BUILDUP_PROXY"
        if price_change < 0 and oi_change > 0
        else "SHORT_COVERING_PROXY"
        if price_change > 0 and oi_change < 0
        else "LONG_UNWINDING_PROXY"
        if price_change < 0 and oi_change < 0
        else "UNCHANGED_OR_MIXED"
    )
    return dict(
        symbol=symbol,
        contract=str(contract.get("tradingsymbol", "")),
        instrument_token=int(contract.instrument_token),
        expiry=str(contract.expiry_day),
        as_of=str(dates[-1]),
        price_change5_pct=price_change,
        oi_change5_pct=oi_change,
        oi_change5=float(oi.iloc[-1] - oi.iloc[0]),
        oi_latest=float(oi.iloc[-1]),
        positioning=positioning,
        source="Kite historical same-contract stock futures, oi=True",
        freshness="LATEST_COMPLETED_SESSION"
        if dates[-1]
        == cal.previous_session(current.date(), include=current.hour * 60 + current.minute >= 930)
        else "STALE",
        note="Price/OI positioning proxy only; participant identity and institutional buying are not established.",
    )


def option_volatility(row, realized_vol):
    result = row.copy()
    iv = row.get("iv_pct")
    if (
        realized_vol is None
        or iv is None
        or not all(math.isfinite(float(v)) and float(v) > 0 for v in (iv, realized_vol))
    ):
        result.update(iv_realized_ratio=None, volatility_pricing="UNAVAILABLE")
        return result
    ratio = float(iv) / float(realized_vol)
    result.update(
        realized_vol20_pct=float(realized_vol),
        iv_realized_ratio=ratio,
        volatility_pricing="IV_RICH_REVIEW"
        if ratio > 2.0
        else "IV_BELOW_TRAILING_REALIZED"
        if ratio < 0.8
        else "WITHIN_HEURISTIC_RANGE",
        volatility_note="Trailing realized vs forward implied volatility is a heuristic comparison, not a forecast or proof an option is cheap.",
    )
    return result


def fetch_delivery_history(symbol, now=None, session=None):
    from sources import public_session

    current = timestamp(now).tz_convert(IST)
    url = "https://www.nseindia.com/api/historical/securityArchives"
    response = (session or public_session()).get(
        url,
        params={
            "from": (current - timedelta(days=20)).strftime("%d-%m-%Y"),
            "to": current.strftime("%d-%m-%Y"),
            "symbol": symbol,
            "dataType": "priceVolumeDeliverable",
            "series": '["EQ"]',
        },
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.nseindia.com/"},
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    records = payload.get("data", []) if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise InputError("Delivery history source schema unavailable")
    out = []
    for r in records:
        raw = r.get("CH_TIMESTAMP") or r.get("date")
        value = r.get("COP_DELIV_PERC", r.get("delivery_pct"))
        if raw is None or value is None:
            continue
        at = required_timestamp(raw).tz_convert(IST).date()
        percent = float(str(value).replace(",", ""))
        if at >= current.date() or not 0 <= percent <= 100:
            continue
        out.append(
            {
                "symbol": symbol,
                "session_date": str(at),
                "delivery_pct": percent,
                "source": url,
                "retrieved_at_utc": current.tz_convert("UTC").isoformat(),
            }
        )
    return sorted(out, key=lambda r: r["session_date"], reverse=True)[:5]


def option_event_reaction(history, symbol, published_at, now=None):
    """Compare actual same-contract observations around a release; never infer missing premiums/IV."""
    start = required_timestamp(published_at)
    end = timestamp(now)
    frame = history.export(end=end)
    if frame.empty or "underlying" not in frame:
        return {
            "status": "UNAVAILABLE",
            "reason": "No captured option quotes around this event",
            "contracts": [],
        }
    frame = frame[frame.underlying == symbol].copy()
    frame["at"] = frame.timestamp.map(required_timestamp)
    output = []
    for contract, rows in frame.groupby("tradingsymbol"):
        before = rows[(rows["at"] < start) & (rows["at"] >= start - pd.Timedelta(days=4))].sort_values("at")
        after = rows[(rows["at"] >= start) & (rows["at"] <= end)].sort_values("at")
        if before.empty or after.empty:
            continue
        a, b = before.iloc[-1], after.iloc[-1]
        if a.lot_size != b.lot_size or min(a.bid, a.ask, b.bid, b.ask) <= 0:
            continue
        old, new = (a.bid + a.ask) / 2, (b.bid + b.ask) / 2
        old_iv, new_iv = a.get("iv_pct"), b.get("iv_pct")
        output.append(
            {
                "contract": contract,
                "pre_quote_at": str(a["at"]),
                "post_quote_at": str(b["at"]),
                "mid_premium_change_pct": (new / old - 1) * 100,
                "iv_change_points": float(new_iv - old_iv) if pd.notna(old_iv) and pd.notna(new_iv) else None,
                "note": "Observed quote midpoints, not executed returns; longer capture gaps may include other influences",
            }
        )
    return {
        "status": "OBSERVED" if output else "UNAVAILABLE",
        "contracts": output,
        "reason": None if output else "Same-contract pre/post event observations unavailable",
    }
