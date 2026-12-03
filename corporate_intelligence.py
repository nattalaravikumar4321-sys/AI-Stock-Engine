"""Read-only NSE corporate filing retrieval and transparent catalyst tagging."""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse

import pandas as pd

from contracts import timestamp
from sources import public_session

NSE_URL = "https://www.nseindia.com/api/corporate-announcements"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
}

POSITIVE = (
    "order win",
    "contract awarded",
    "approval",
    "capacity expansion",
    "acquisition",
    "profit rises",
    "record revenue",
)
NEGATIVE = (
    "default",
    "fraud",
    "resignation of auditor",
    "insolvency",
    "bankruptcy",
    "regulatory action",
    "penalty",
    "plant shutdown",
    "fire incident",
)
MATERIAL = (
    "financial results",
    "outcome of board meeting",
    "acquisition",
    "merger",
    "order",
    "contract",
    "fund raising",
    "rating",
    "resignation",
    "regulatory",
)


def classify_subject(subject):
    text = str(subject or "").lower()
    if any(term in text for term in NEGATIVE):
        return "NEGATIVE", "Keyword flag; inspect filing"
    if any(term in text for term in POSITIVE):
        return "POSITIVE", "Keyword flag; inspect filing"
    if any(term in text for term in MATERIAL):
        return "MATERIAL_REVIEW", "Potentially material; direction not inferred"
    return "NEUTRAL_REVIEW", "No directional conclusion"


def _normalise_rows(payload):
    rows = (
        payload
        if isinstance(payload, list)
        else payload.get("data", payload.get("rows", []))
        if isinstance(payload, dict)
        else []
    )
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        symbol = r.get("symbol") or r.get("sm_symbol") or r.get("companySymbol") or ""
        subject = r.get("subject") or r.get("desc") or r.get("announcementTitle") or ""
        company = r.get("companyName") or r.get("sm_name") or r.get("company") or ""
        date = r.get("an_dt") or r.get("broadcastDateTime") or r.get("date") or r.get("disseminationDate")
        url = r.get("attchmntFile") or r.get("attachment") or r.get("url") or ""
        if not subject or not symbol:
            continue
        tag, rationale = classify_subject(subject)
        try:
            published = timestamp(date).tz_convert("UTC").isoformat() if date else None
        except (ValueError, TypeError):
            published = None
        host = urlparse(str(url)).hostname or ""
        document_verified = urlparse(str(url)).scheme == "https" and (
            host == "nseindia.com" or host.endswith(".nseindia.com")
        )
        out.append(
            {
                "symbol": str(symbol).upper(),
                "company": str(company),
                "subject": str(subject),
                "published_at": str(date or ""),
                "published_at_utc": published,
                "review_status": "UNREVIEWED",
                "document_url_verified": document_verified,
                "directional_score": 0.0,
                "materiality": "UNKNOWN — original filing requires human review",
                "category": tag,
                "classification_note": rationale,
                "source": "NSE corporate filings",
                "source_url": str(
                    url or "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
                ),
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        )
    return pd.DataFrame(out)


def fetch_corporate_announcements(symbols=None, session=None, timeout=15):
    session = session or public_session()
    response = session.get(NSE_URL, params={"index": "equities"}, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    frame = _normalise_rows(response.json())
    if symbols and not frame.empty:
        wanted = {str(x).strip().upper() for x in symbols}
        frame = frame[frame["symbol"].isin(wanted)]
    if not frame.empty:
        frame = frame.drop_duplicates(["symbol", "subject", "published_at"]).reset_index(drop=True)
    return frame, {
        "status": "LIVE",
        "source": "NSE official corporate filings",
        "source_url": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
        "note": "Keyword tags are triage labels only. Read the linked filing; no sentiment or price impact is guaranteed.",
    }
