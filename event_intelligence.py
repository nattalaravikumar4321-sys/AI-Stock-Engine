"""Dated corporate event calendar with provenance, revisions and point-in-time availability."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from contracts import BASE, IST, InputError, required_timestamp, safe_error, timestamp
from sources import public_session

EVENT_TYPES = (
    "QUARTERLY_RESULTS",
    "ANNUAL_RESULTS",
    "BOARD_MEETING",
    "EARNINGS_CALL",
    "GUIDANCE",
    "INVESTOR_PRESENTATION",
    "DIVIDEND",
    "SPLIT",
    "BONUS",
    "MERGER_ACQUISITION",
    "CONTRACT",
    "REGULATORY_APPROVAL",
    "SHAREHOLDING",
    "POLICY",
    "MATERIAL_ANNOUNCEMENT",
)
DEFAULT_DB = BASE / "data/events.sqlite3"
OFFICIAL_HOSTS = ("nseindia.com", "bseindia.com")


def official_url(value):
    p = urlparse(str(value))
    host = p.hostname or ""
    return p.scheme == "https" and any(host == d or host.endswith("." + d) for d in OFFICIAL_HOSTS)


def event_type(subject):
    text = str(subject).lower()
    rules = [
        ("ANNUAL_RESULTS", ("annual financial", "annual results")),
        ("QUARTERLY_RESULTS", ("financial result", "quarterly", "results")),
        ("EARNINGS_CALL", ("earnings call", "conference call")),
        ("GUIDANCE", ("guidance",)),
        ("INVESTOR_PRESENTATION", ("investor presentation", "analyst meet", "investor meet")),
        ("DIVIDEND", ("dividend",)),
        ("SPLIT", ("split", "sub-division")),
        ("BONUS", ("bonus",)),
        ("MERGER_ACQUISITION", ("merger", "acquisition", "amalgamation")),
        ("CONTRACT", ("contract", "order win", "purchase order")),
        ("REGULATORY_APPROVAL", ("approval", "license")),
        ("SHAREHOLDING", ("promoter", "shareholding", "pledge", "substantial acquisition")),
        ("POLICY", ("policy", "regulation")),
    ]
    return next(
        (name for name, words in rules if any(word in text for word in words)),
        "BOARD_MEETING" if "board" in text else "MATERIAL_ANNOUNCEMENT",
    )


def normalize_event(row, source, now=None, scheduled_field=None):
    current = timestamp(now)
    symbol = str(row.get("symbol") or row.get("sm_symbol") or "").strip().upper()
    if not symbol:
        raise InputError("Event issuer symbol is required")
    subject = str(row.get("subject") or row.get("bm_purpose") or row.get("purpose") or row.get("desc") or "")
    kind = str(row.get("event_type") or event_type(subject))
    if kind not in EVENT_TYPES:
        raise InputError("Unknown event type")
    raw = row.get(scheduled_field) if scheduled_field else row.get("event_date")
    if raw is not None and pd.isna(raw):
        raw = None

    def parse_date(value):
        if isinstance(value, str) and re.match(r"^\d{2}[-/]\d{2}[-/]\d{4}(?:$| )", value):
            value = pd.to_datetime(value, dayfirst=True, errors="raise")
        return required_timestamp(value)

    scheduled = (
        parse_date(raw).tz_convert(IST).date().isoformat() if raw is not None and str(raw).strip() else None
    )
    pub = (
        row.get("published_at")
        or row.get("broadcastDateTime")
        or row.get("broadCastDate")
        or row.get("an_dt")
    )
    if pub is not None and pd.isna(pub):
        pub = None
    published = parse_date(pub).tz_convert("UTC").isoformat() if pub else None
    if published and required_timestamp(published) > current:
        raise InputError("Future event announcement timestamp")
    # Historical imports must explicitly provide documented availability; live captures cannot backdate first-seen time.
    available = (
        required_timestamp(row["available_at"])
        if row.get("historical_point_in_time_verified") is True and row.get("available_at")
        else current
    )
    url = str(row.get("source_url") or row.get("attchmntFile") or row.get("attachment") or source)
    verified = official_url(source) and official_url(url)
    tentative = bool(row.get("tentative", False)) or str(row.get("status", "")).upper() == "TENTATIVE"
    status = "TENTATIVE" if tentative else "CONFIRMED" if scheduled and verified else "UNCONFIRMED"
    identity = "|".join([symbol, kind, scheduled or "UNDATED", subject, url])
    return dict(
        event_id=sha256(identity.encode()).hexdigest(),
        symbol=symbol,
        company=str(row.get("company") or row.get("companyName") or row.get("bm_company") or ""),
        event_type=kind,
        subject=subject,
        event_date=scheduled,
        event_time=str(row.get("event_time") or "") or None,
        date_status=status,
        published_at_utc=published,
        available_at_utc=available.tz_convert("UTC").isoformat(),
        retrieved_at_utc=current.tz_convert("UTC").isoformat(),
        source=source,
        source_url=url,
        source_verified=verified,
        review_status="UNREVIEWED",
        impact_direction=None,
        risk_note="Scheduled earnings/events can increase gap/IV risk; direction unknown. Date-only records do not imply a known release time.",
    )


class EventStore:
    def __init__(self, path=None):
        self.path = Path(path or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS event_versions(seq INTEGER PRIMARY KEY,event_id TEXT NOT NULL,available_at TEXT NOT NULL,payload TEXT NOT NULL,UNIQUE(event_id,available_at))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS event_reviews(seq INTEGER PRIMARY KEY,event_id TEXT NOT NULL,at TEXT NOT NULL,disposition TEXT NOT NULL,note TEXT NOT NULL)"
            )

    def ingest(self, events):
        with sqlite3.connect(self.path) as db:
            for event in events:
                db.execute(
                    "INSERT OR IGNORE INTO event_versions(event_id,available_at,payload) VALUES(?,?,?)",
                    (event["event_id"], event["available_at_utc"], json.dumps(event, allow_nan=False)),
                )
        return len(events)

    def review(self, event_id, disposition, note, now=None):
        if disposition not in ("ACKNOWLEDGED", "BLOCK", "CLEARED_ROUTINE") or not str(note).strip():
            raise InputError("Review disposition and evidence note required")
        with sqlite3.connect(self.path) as db:
            if not db.execute("SELECT 1 FROM event_versions WHERE event_id=?", (event_id,)).fetchone():
                raise InputError("Unknown event")
            db.execute(
                "INSERT INTO event_reviews(event_id,at,disposition,note) VALUES(?,?,?,?)",
                (event_id, timestamp(now).tz_convert("UTC").isoformat(), disposition, note),
            )

    def as_of(self, now=None, symbols=None):
        current = timestamp(now).tz_convert("UTC")
        latest = {}
        with sqlite3.connect(self.path) as db:
            for ident, available, payload in db.execute(
                "SELECT event_id,available_at,payload FROM event_versions ORDER BY seq"
            ):
                if required_timestamp(available) <= current:
                    latest[ident] = json.loads(payload)
            for ident, at, disposition, note in db.execute(
                "SELECT event_id,at,disposition,note FROM event_reviews ORDER BY seq"
            ):
                if ident in latest and required_timestamp(at) <= current:
                    latest[ident].update(review_status=disposition, review_note=note, reviewed_at=at)
        wanted = set(symbols or [])
        return [r for r in latest.values() if not wanted or r["symbol"] in wanted]

    def calendar(self, now=None, symbols=None):
        today = timestamp(now).tz_convert(IST).date()
        events = self.as_of(now, symbols)
        result = {name: [] for name in ("today", "tomorrow", "next7", "next30", "undated")}
        for row in events:
            if not row.get("event_date"):
                result["undated"].append(row)
                continue
            day = required_timestamp(row["event_date"]).date()
            gap = (day - today).days
            if gap == 0:
                result["today"].append(row)
            if gap == 1:
                result["tomorrow"].append(row)
            if 0 <= gap <= 7:
                result["next7"].append(row)
            if 0 <= gap <= 30:
                result["next30"].append(row)
        return {
            k: sorted(v, key=lambda r: (r.get("event_date") or "9999", r["symbol"], r["event_type"]))
            for k, v in result.items()
        }


def fetch_corporate_events(symbols=None, now=None, session=None, store=None):
    current = timestamp(now).tz_convert(IST)
    start = current.strftime("%d-%m-%Y")
    end = (current + timedelta(days=30)).strftime("%d-%m-%Y")
    session = session or public_session()
    store = store or EventStore()
    events = []
    failures = []
    endpoints = [
        ("https://www.nseindia.com/api/corporate-board-meetings", "bm_date"),
        ("https://www.nseindia.com/api/corporates-corporateActions", "exDate"),
    ]
    wanted = set(symbols or [])
    for url, field in endpoints:
        try:
            response = session.get(
                url,
                params={"index": "equities", "from_date": start, "to_date": end},
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.nseindia.com/"},
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
            rows = payload if isinstance(payload, list) else payload.get("data", [])
            if not isinstance(rows, list):
                raise InputError("Official event schema changed")
            for row in rows:
                if wanted and str(row.get("symbol", "")).strip().upper() not in wanted:
                    continue
                try:
                    events.append(normalize_event(row, url, current, field))
                except (ValueError, TypeError):
                    failures.append(
                        {"source": url, "reason": "Invalid event row; date not inferred from publication"}
                    )
        except Exception as exc:
            failures.append({"source": url, "reason": safe_error(exc)})
    store.ingest(events)
    return store.calendar(current, symbols), dict(
        status="COMPLETE" if not failures else "PARTIAL" if events else "UNAVAILABLE",
        retrieved_at_utc=current.tz_convert("UTC").isoformat(),
        source="NSE board meetings/corporate actions",
        failures=failures,
        coverage_note="Official board/action schedules only. IR calls, policy and unscheduled events require their own sourced records; no claim of exhaustive future-event knowledge.",
    )


def import_events(data, store=None, now=None):
    frame = pd.DataFrame(data)
    if not {"symbol", "event_type", "event_date", "source_url"}.issubset(frame):
        raise InputError("Event import needs symbol,event_type,event_date,source_url")
    rows = [normalize_event(r, r["source_url"], now) for r in frame.to_dict("records")]
    (store or EventStore()).ingest(rows)
    return rows
