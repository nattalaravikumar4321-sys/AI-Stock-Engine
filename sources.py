"""Bounded GET retries for public sources; no credentials or synthetic fallbacks."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from contracts import IST, Calendar, InputError, timestamp


def public_session():
    s = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        respect_retry_after_header=False,
    )
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def fetch_official_calendar(session=None, year=None):
    year = year or timestamp().tz_convert(IST).year
    url = "https://www.nseindia.com/api/holiday-master?type=trading"
    response = (session or public_session()).get(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://www.nseindia.com/resources/exchange-communication-holidays",
        },
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("CM"), list) or not payload["CM"]:
        raise InputError(
            "Official cash-market holiday report unavailable or schema changed. Import the official calendar JSON instead."
        )
    dates = []
    for r in payload["CM"]:
        raw = r.get("tradingDate")
        if raw is None:
            raise InputError("Official calendar row has no tradingDate")
        day = timestamp(raw).date()
        if day.year != year:
            raise InputError("Official response does not cover requested year; import that year explicitly")
        dates.append(str(day))
    # The source is the official year holiday-master report; special sessions are excluded.
    data = dict(
        start=f"{year}-01-01",
        end=f"{year}-12-31",
        holidays=sorted(set(dates)),
        source="https://www.nseindia.com/resources/exchange-communication-holidays",
        retrieved_at_utc=timestamp().tz_convert("UTC").isoformat(),
        source_endpoint=url,
        note="Official CM holiday-master report for year; regular sessions only, no Muhurat/special sessions.",
    )
    Calendar.from_dict(data)
    return data
