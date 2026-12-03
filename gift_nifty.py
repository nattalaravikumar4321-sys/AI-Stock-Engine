"""Best-effort GIFT NIFTY reader from a public third-party webpage.
Unofficial, may be delayed/blocked; never use as a sole trade trigger.
"""

from __future__ import annotations

import re
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from sources import public_session

SOURCE_URL = "https://giftcitynifty.com/"
IST = ZoneInfo("Asia/Kolkata")


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        value = " ".join(data.split())
        if value:
            self.parts.append(value)

    @property
    def text(self):
        return " ".join(self.parts)


def parse_gift_nifty_page(html: str, now: datetime | None = None) -> dict:
    parser = _TextExtractor()
    parser.feed(html)
    text = parser.text
    match = re.search(
        r"Gift Nifty is trading at\s*([\d,]+(?:\.\d+)?)\s*,\s*"
        r"(up|down)\s*([\d,]+(?:\.\d+)?)\s*"
        r"\(([-+]?\d+(?:\.\d+)?)%\)\s*as of\s*"
        r"([A-Za-z]{3}\s+\d{1,2}),\s*(\d{1,2}:\d{2})\s*IST on\s*"
        r"(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})",
        text,
        flags=re.I,
    )
    if not match:
        raise ValueError("Could not locate GIFT NIFTY price and timestamp on source page")
    price = float(match.group(1).replace(",", ""))
    direction = match.group(2).lower()
    absolute_change = float(match.group(3).replace(",", ""))
    pct = float(match.group(4))
    observed = datetime.strptime(f"{match.group(7)} {match.group(6)}", "%d %b %Y %H:%M").replace(tzinfo=IST)
    previous_match = re.search(r"Prev Close\s*([\d,]+(?:\.\d+)?)", text, re.I)
    previous = float(previous_match.group(1).replace(",", "")) if previous_match else None
    current = now or datetime.now(IST)
    if current.tzinfo is None:
        current = current.replace(tzinfo=IST)
    age = (current.astimezone(IST) - observed).total_seconds() / 60
    if age < 0:
        raise ValueError("Future source timestamp rejected")
    freshness = "FRESH" if age <= 3 else "DELAYED" if age <= 15 else "STALE"
    return {
        "instrument": "GIFT NIFTY",
        "source": "GiftCityNifty public page; methodology attributes feed to Moneycontrol",
        "source_url": SOURCE_URL,
        "price": round(price, 2),
        "change": round(absolute_change if direction == "up" else -absolute_change, 2),
        "change_pct": round(pct if direction == "up" else -abs(pct), 2),
        "previous_close": round(previous, 2) if previous is not None else None,
        "session_date": observed.date().isoformat(),
        "observed_at_ist": observed.isoformat(),
        "data_age_minutes": round(age, 1),
        "freshness": freshness,
        "status": "STALE" if freshness == "STALE" else "OK",
        "note": "Unofficial public webpage data; may be delayed or unavailable. GIFT NIFTY is a futures contract, not NIFTY 50 spot.",
    }


def fetch_gift_nifty(timeout: int = 12, session=None, now: datetime | None = None) -> dict:
    client = session or public_session()
    response = client.get(
        SOURCE_URL,
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0 (compatible; MarketResearchDashboard/1.0)"},
    )
    response.raise_for_status()
    result = parse_gift_nifty_page(response.text, now=now)
    result["http_status"] = int(response.status_code)
    return result
