"""Daily NSE FII/FPI and DII cash-market activity.

NSE's daily FII/FPI values are provisional. This module intentionally keeps
cash-market activity separate from derivatives and never attributes aggregate
flows to individual stocks.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from contracts import IST, Calendar
from sources import public_session

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "data"
CACHE_FILE = CACHE_DIR / "institutional_flows.csv"
NSE_URL = "https://www.nseindia.com/api/fiidiiTradeReact"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://www.nseindia.com/reports/fii-dii",
}


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _pick(row, *keys):
    lowered = {str(k).lower().replace("_", "").replace(" ", ""): v for k, v in row.items()}
    for key in keys:
        val = lowered.get(key.lower().replace("_", "").replace(" ", ""))
        if val is not None:
            return val
    return None


def parse_nse_rows(payload, fetched_at=None):
    if isinstance(payload, dict):
        rows = payload.get("data", payload.get("records", payload.get("rows", [])))
    else:
        rows = payload
    if not isinstance(rows, list):
        raise ValueError("Unexpected NSE FII/DII response structure")
    output = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        category = str(_pick(row, "category", "investorType", "clientType") or "").upper()
        if not any(x in category for x in ("FII", "FPI", "DII")):
            continue
        date = _pick(row, "date", "tradeDate", "businessDate")
        buy = _num(_pick(row, "buyValue", "buy", "purchaseValue", "buy_cr"))
        sell = _num(_pick(row, "sellValue", "sell", "saleValue", "sell_cr"))
        net = _num(_pick(row, "netValue", "net", "net_cr"))
        if net is None and buy is not None and sell is not None:
            net = buy - sell
        if date is None or net is None:
            continue
        label = "FII/FPI" if ("FII" in category or "FPI" in category) else "DII"
        try:
            dt = (
                pd.Timestamp(date)
                if str(date)[:4].isdigit() and "-" in str(date)
                else pd.to_datetime(date, dayfirst=True)
            )
            if pd.isna(dt) or dt.date().weekday() >= 5 or dt.date() > datetime.now(IST).date():
                continue
        except (ValueError, TypeError):
            continue
        output.append(
            {
                "date": dt.date().isoformat(),
                "category": label,
                "buy_cr": buy,
                "sell_cr": sell,
                "net_cr": net,
                "source": "NSE official FII/DII report",
                "provisional": True,
                "fetched_at_utc": fetched_at or datetime.now(timezone.utc).isoformat(),
            }
        )
    if not output:
        raise ValueError("No valid FII/FPI or DII rows found in NSE response")
    return pd.DataFrame(output).drop_duplicates(["date", "category"], keep="last")


def fetch_institutional_flows(session=None, timeout=15, cache_file=CACHE_FILE):
    session = session or public_session()
    response = session.get(NSE_URL, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    fresh = parse_nse_rows(response.json())
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = Path(cache_file)
    if path.exists():
        old = pd.read_csv(path)
        combined = pd.concat([old, fresh], ignore_index=True)
    else:
        combined = fresh
    combined = combined.drop_duplicates(["date", "category"], keep="last")
    combined["date"] = pd.to_datetime(combined["date"], errors="coerce")
    combined = combined.dropna(subset=["date"]).sort_values("date")
    path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(path, index=False)
    summary, details = summarise_flows(combined)
    return summary, {
        **details,
        "status": "LIVE",
        "source": "NSE official FII/DII report",
        "provisional": True,
        "source_url": "https://www.nseindia.com/reports/fii-dii",
        "note": "NSE daily figures are provisional and subject to custodial confirmation. Cash-market aggregate only; not stock-specific.",
    }


def summarise_flows(frame, calendar=None):
    calendar = calendar or Calendar.load()
    data = pd.DataFrame(frame).copy()
    if data.empty:
        return pd.DataFrame(), {"status": "NO_DATA", "note": "No cached institutional-flow history."}
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data["net_cr"] = pd.to_numeric(data["net_cr"], errors="coerce")
    data = data.dropna(subset=["date", "net_cr"]).sort_values("date")
    data = data[
        data["date"].dt.date.map(calendar.trading_day) & (data["date"].dt.date <= datetime.now(IST).date())
    ]
    rows = []
    for category, group in data.groupby("category"):
        group = group.drop_duplicates("date", keep="last").sort_values("date")
        latest = group.iloc[-1]

        def total(window):
            expected = []
            d = latest["date"].date()
            for _ in range(window):
                expected.append(d)
                d = calendar.previous_session(d)
            actual = set(group["date"].dt.date)
            if not all(calendar.verified(d) for d in expected) or not set(expected).issubset(actual):
                return None
            return round(float(group[group["date"].dt.date.isin(expected)]["net_cr"].sum()), 2)

        rows.append(
            {
                "category": category,
                "latest_date": latest["date"].date().isoformat(),
                "source": "NSE official aggregate cash-market rows",
                "freshness": "AS_OF_REPORTED_DATE — check latest_date",
                "retrieved_at_utc": str(latest.get("fetched_at_utc", "IMPORTED_HISTORY")),
                "latest_net_cr": round(float(latest["net_cr"]), 2),
                "net_5_sessions_cr": total(5),
                "net_20_sessions_cr": total(20),
                "sessions_available": int(len(group)),
                "provisional": True,
                "calendar_verified": calendar.verified(latest["date"].date()),
            }
        )
    return pd.DataFrame(rows), {
        "status": "OK",
        "note": "5/20 totals require all expected sessions and an imported official calendar. Missing history is never backfilled.",
    }


def import_official_csv(file, cache_file=CACHE_FILE):
    data = parse_nse_rows(pd.read_csv(file).to_dict("records"))
    path = Path(cache_file)
    if path.exists():
        data = pd.concat([pd.read_csv(path), data], ignore_index=True)
    data = data.drop_duplicates(["date", "category"], keep="last").sort_values("date")
    path.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(path, index=False)
    return summarise_flows(data)
