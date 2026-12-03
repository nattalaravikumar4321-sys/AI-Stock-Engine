"""Configured official free feeds: economic releases, company ICS and structured financial/event imports."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from io import StringIO
from urllib.parse import urlparse

import pandas as pd

from contracts import BASE, InputError, required_timestamp, safe_error, timestamp
from earnings_intelligence import EarningsStore
from event_intelligence import EventStore, normalize_event
from market_intelligence import parse_ics
from sources import public_session

OFFICIAL_RELEASES = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("ECB", "https://www.ecb.europa.eu/rss/press.html"),
    ("RBI", "https://www.rbi.org.in/Upload/Rss/PressReleases.xml"),
]


def official_releases(session=None, now=None):
    current = timestamp(now)
    client = session or public_session()
    rows = []
    failures = []
    for source, url in OFFICIAL_RELEASES:
        try:
            response = client.get(url, timeout=12)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.findall(".//item")[:40]:
                raw = item.findtext("pubDate")
                if not raw:
                    continue
                at = required_timestamp(raw)
                if 0 <= (current - at).total_seconds() <= 7 * 86400:
                    rows.append(
                        dict(
                            source=source,
                            headline=item.findtext("title"),
                            article_url=item.findtext("link"),
                            published_at_utc=at.tz_convert("UTC").isoformat(),
                            source_url=url,
                            verification_status="OFFICIAL_PUBLISHER_FEED — full release requires reading",
                            directional_score=0.0,
                        )
                    )
        except Exception as exc:
            failures.append({"source": source, "reason": safe_error(exc)})
    return sorted(rows, key=lambda r: r["published_at_utc"], reverse=True), {
        "status": "PARTIAL" if failures else "COMPLETE",
        "failures": failures,
        "coverage": "Official release headlines only; not an exhaustive upcoming-events calendar",
    }


def fetch_registered_sources(config=None, session=None, now=None):
    path = BASE / "data/additional_sources.json"
    settings = config if config is not None else json.loads(path.read_text()) if path.exists() else []
    client = session or public_session()
    health = []
    macro = []
    allowed = (
        "nseindia.com",
        "bseindia.com",
        "rbi.org.in",
        "rbi.gov.in",
        "federalreserve.gov",
        "ecb.europa.eu",
        "bls.gov",
        "mospi.gov.in",
    )
    for entry in settings:
        url = str(entry.get("url", ""))
        parsed = urlparse(url)
        host = parsed.hostname or ""
        company_host = entry.get("user_verified_company_host")
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or not any(
                host == d or host.endswith("." + d)
                for d in allowed + (tuple([company_host]) if company_host else ())
            )
        ):
            health.append(
                {
                    "source": url,
                    "status": "REJECTED",
                    "note": "Official HTTPS source/declared company IR host required; credential-bearing URLs prohibited",
                }
            )
            continue
        try:
            response = client.get(url, timeout=15)
            response.raise_for_status()
            if len(response.content) > 8_000_000:
                raise InputError("Source exceeds import size limit")
            kind = entry.get("kind")
            if kind in ("macro_ics", "company_ics"):
                rows = parse_ics(response.content, url, now)
                if kind == "macro_ics":
                    macro.extend(rows)
                else:
                    symbol = str(entry.get("symbol", "")).upper()
                    if not symbol:
                        raise InputError("Company calendar needs exact NSE symbol")
                    events = []
                    for r in rows:
                        event = normalize_event(
                            {**r, "symbol": symbol, "event_type": entry.get("event_type", "EARNINGS_CALL")},
                            url,
                            now,
                        )
                        if company_host:
                            event.update(
                                date_status="CONFIRMED",
                                source_verified=True,
                                source_verification="USER_VERIFIED_COMPANY_IR_HOST",
                            )
                        events.append(event)
                    EventStore().ingest(events)
            elif kind in ("events_csv", "financials_csv"):
                frame = pd.read_csv(StringIO(response.text))
                mapping = entry.get("column_mapping", {})
                frame = frame.rename(columns=mapping)
                if kind == "events_csv":
                    frame["source_url"] = url
                    EventStore().ingest([normalize_event(r, url, now) for r in frame.to_dict("records")])
                else:
                    frame["source_url"] = url
                    EarningsStore().import_actuals(frame, now)
            else:
                raise InputError("Unsupported registered source kind")
            health.append(
                {
                    "source": url,
                    "status": "FETCHED",
                    "retrieved_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
                }
            )
        except Exception as exc:
            health.append({"source": url, "status": "UNAVAILABLE", "reason": safe_error(exc)})
    return {"macro_events": macro, "health": health}


def validate_source_config(entries):
    if not isinstance(entries, list):
        raise InputError("Source registry must be a JSON array")
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("kind") not in (
            "macro_ics",
            "company_ics",
            "events_csv",
            "financials_csv",
        ):
            raise InputError("Unsupported public source configuration")
        url = urlparse(str(entry.get("url", "")))
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise InputError("Use a public HTTPS URL without credentials, query parameters or fragments")
        if entry["kind"] == "company_ics" and not entry.get("symbol"):
            raise InputError("Exact NSE company symbol required")
    return entries
