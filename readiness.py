"""Independent, read-only endpoint checks; safe to run offline or after local login."""

from datetime import datetime, timedelta

import pandas as pd

from contracts import IST, UTC, Calendar, safe_error
from engine import get_kite


def check_readiness(kite=None, live=False):
    rows = []
    now = datetime.now(UTC).isoformat()

    def record(name, status, note):
        rows.append(dict(check=name, status=status, note=note, checked_at_utc=now))

    cal = Calendar.load()
    record(
        "Official regular-session calendar",
        "PASS" if cal.verified(datetime.now(IST).date()) else "BLOCKED",
        cal.source,
    )
    if not live:
        record(
            "Live broker verification",
            "BLOCKED",
            "Not run. Select LIVE_READ_ONLY and run checks after local login.",
        )
        return pd.DataFrame(rows)
    try:
        kite = kite or get_kite()
    except Exception as exc:
        record("Local credentials", "BLOCKED", safe_error(exc))
        for name in (
            "Profile",
            "Index LTP",
            "F&O stock options master",
            "Historical candles",
            "Quote endpoint",
        ):
            record(name, "BLOCKED", "Local login required; no request made")
        return pd.DataFrame(rows)

    def attempt(name, fn, validator):
        try:
            value = fn()
            if not validator(value):
                raise ValueError("Empty or invalid response")
            record(
                name,
                "PASS",
                "Read-only request returned validated structure; freshness is checked separately.",
            )
            return value
        except Exception as exc:
            record(name, "FAIL", safe_error(exc))
            return None

    attempt("Profile", kite.profile, lambda x: isinstance(x, dict) and bool(x))
    attempt(
        "Index LTP",
        lambda: kite.ltp(["NSE:NIFTY 50"]),
        lambda x: float(x.get("NSE:NIFTY 50", {}).get("last_price", 0)) > 0,
    )
    master = attempt(
        "F&O stock options master",
        lambda: kite.instruments("NFO"),
        lambda x: any(r.get("instrument_type") in ("CE", "PE") for r in x),
    )
    eq = attempt(
        "NSE equity master",
        lambda: kite.instruments("NSE"),
        lambda x: any(r.get("instrument_type") == "EQ" for r in x),
    )
    token = next(
        (r.get("instrument_token") for r in (eq or []) if r.get("tradingsymbol") == "RELIANCE"), None
    )
    if token:
        attempt(
            "Historical candles",
            lambda: kite.historical_data(
                int(token), datetime.now(IST) - timedelta(days=100), datetime.now(IST), "day"
            ),
            lambda x: len(x) > 0 and all("date" in r and "close" in r for r in x),
        )
    else:
        record("Historical candles", "BLOCKED", "No verified cash instrument token")
    attempt(
        "Quote endpoint",
        lambda: kite.quote(["NSE:RELIANCE"]),
        lambda x: float(x.get("NSE:RELIANCE", {}).get("last_price", 0)) > 0,
    )
    active = next(
        (
            r
            for r in (master or [])
            if r.get("name") == "RELIANCE"
            and r.get("instrument_type") in ("CE", "PE")
            and pd.Timestamp(r.get("expiry")).date() >= datetime.now(IST).date()
        ),
        None,
    )
    if active:
        key = "NFO:" + active["tradingsymbol"]
        attempt(
            "Option quote endpoint",
            lambda: kite.quote([key]),
            lambda x: key in x and float(x[key].get("last_price", 0)) > 0,
        )
    else:
        record("Option quote endpoint", "BLOCKED", "No active stock option contract to probe")
    return pd.DataFrame(rows)
