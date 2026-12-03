"""Free-source memberships, breadth and explainable provisional market regime."""

from __future__ import annotations

import re
from io import StringIO
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from contracts import BASE, IST, InputError, required_timestamp, safe_error, timestamp
from sources import public_session


def fetch_memberships(session=None, path=None, now=None):
    p = Path(path or BASE / "data/sector_membership.csv")
    current = timestamp(now).tz_convert(IST)
    if p.exists():
        old = pd.read_csv(p)
        if (
            "retrieved_at_utc" in old
            and not old.empty
            and required_timestamp(old.retrieved_at_utc.iloc[0]).tz_convert(IST).date() == current.date()
        ):
            return old, {
                "status": "CACHED",
                "note": "Official index constituent association; overlaps use disclosed priority",
            }
    client = session or public_session()
    out = []
    failures = []
    priority = [
        "PSU Bank",
        "Bank",
        "IT",
        "Pharma",
        "Auto",
        "FMCG",
        "Metal",
        "Media",
        "Realty",
        "Energy",
        "Infrastructure",
        "Financial Services",
    ]
    filenames = dict(
        zip(
            priority,
            [
                "psubank",
                "bank",
                "it",
                "pharma",
                "auto",
                "fmcg",
                "metal",
                "media",
                "realty",
                "energy",
                "infra",
                "finance",
            ],
        )
    )
    for label in priority:
        loaded = False
        for origin in (
            "https://archives.nseindia.com/content/indices/",
            "https://www.niftyindices.com/IndexConstituent/",
        ):
            url = origin + "ind_nifty" + filenames[label] + "list.csv"
            try:
                response = client.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
                response.raise_for_status()
                data = pd.read_csv(StringIO(response.text))
                data.columns = data.columns.str.strip()
                if not {"Symbol", "Series"}.issubset(data) or data.empty:
                    raise InputError("Official constituent CSV schema unavailable")
                symbols = (
                    data.loc[data.Series.astype(str).str.strip().eq("EQ"), "Symbol"]
                    .astype(str)
                    .str.strip()
                    .str.upper()
                )
                if (
                    symbols.empty
                    or not symbols.map(
                        lambda value: bool(re.fullmatch(r"[A-Z0-9][A-Z0-9&_.-]{0,29}", value))
                    ).all()
                ):
                    raise InputError("Official constituent CSV contains invalid equity symbols")
                out.extend(
                    dict(
                        symbol=symbol,
                        sector=label,
                        source=url,
                        retrieved_at_utc=current.tz_convert("UTC").isoformat(),
                        mapping_method="Official sector-index membership; deterministic specific-index priority, not inferred industry classification",
                    )
                    for symbol in symbols
                )
                loaded = True
                break
            except Exception:
                continue
        if not loaded:
            failures.append(
                {"sector": label, "reason": "Both official constituent CSV sources unavailable or invalid"}
            )
    frame = pd.DataFrame(out, columns=["symbol", "sector", "source", "retrieved_at_utc", "mapping_method"])
    if not frame.empty:
        frame = frame.drop_duplicates("symbol", keep="first")
        p.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(p, index=False)
    return frame, dict(
        status="COMPLETE" if not failures else "PARTIAL" if out else "UNAVAILABLE",
        failures=failures,
        mapped_symbols=len(frame),
        note="Unmapped stocks retain UNKNOWN sector; no fabricated membership",
    )


def market_breadth(kite, universe, now=None):
    rows = []
    current = timestamp(now)
    keys = ["NSE:" + s for s in pd.DataFrame(universe).tradingsymbol.astype(str)]
    for i in range(0, len(keys), 400):
        quotes = kite.quote(keys[i : i + 400]) or {}
        for key, q in quotes.items():
            ts = q.get("timestamp") or q.get("exchange_timestamp")
            prior = (q.get("ohlc") or {}).get("close")
            price = q.get("last_price")
            if (
                ts is None
                or not prior
                or not price
                or not 0 <= (current - required_timestamp(ts)).total_seconds() <= 120
            ):
                continue
            rows.append((float(price) / float(prior) - 1) * 100)
    return dict(
        scope="Current eligible stock-option underlyings, not all-NSE breadth",
        eligible=len(keys),
        fresh_quotes=len(rows),
        advancing=sum(v > 0 for v in rows),
        declining=sum(v < 0 for v in rows),
        unchanged=sum(v == 0 for v in rows),
        advance_fraction=sum(v > 0 for v in rows) / len(rows) if rows else None,
        status="COMPLETE" if len(rows) == len(keys) and rows else "PARTIAL" if rows else "UNAVAILABLE",
        as_of_utc=current.tz_convert("UTC").isoformat(),
    )


def market_regime(index_rows, global_rows=None, breadth=None, events=None, now=None):
    rows = list(index_rows or [])
    nifty = next((r for r in rows if r.get("index") == "NIFTY 50"), None)
    vix = next((r for r in rows if r.get("index") == "INDIA VIX"), None)
    evidence = []
    limitations = []
    bias = "UNCERTAIN"
    if nifty:
        bias = {"BULLISH_TREND": "BULLISH", "BEARISH_TREND": "BEARISH"}.get(nifty.get("regime"), "SIDEWAYS")
        evidence.append("NIFTY completed-daily " + str(nifty.get("regime")))
    else:
        limitations.append("NIFTY regime unavailable")
    if vix and (float(vix.get("close", 0)) >= 20 or float(vix.get("change_1d_pct") or 0) >= 5):
        bias = "HIGH_VOLATILITY"
        evidence.append("India VIX crossed configured heuristic level/change threshold")
    if events:
        confirmed = [
            e
            for e in events
            if e.get("date_status") == "CONFIRMED"
            and e.get("event_date") == str(timestamp(now).tz_convert(IST).date())
        ]
        if confirmed:
            limitations.append("Confirmed event risks today; direction requires reaction confirmation")
    else:
        limitations.append("Macro/event coverage incomplete")
    if breadth and breadth.get("advance_fraction") is not None:
        evidence.append(f"Eligible-stock advance fraction {breadth['advance_fraction']:.3f}")
    else:
        limitations.append("Fresh intraday breadth unavailable, expected before open")
    fresh_global = [
        r
        for r in (global_rows or [])
        if r.get("status") == "OK"
        and r.get("group") in ("US_INDEX", "ASIA_INDEX")
        and r.get("data_age_hours", 999) <= 96
    ]
    opening = "UNKNOWN"
    if nifty and len(fresh_global) >= 3:
        signs = sum(
            1 if r.get("change_pct", 0) > 0 else -1 if r.get("change_pct", 0) < 0 else 0 for r in fresh_global
        )
        opening = (
            "PROVISIONAL_BULLISH_BIAS"
            if signs > 0 and bias == "BULLISH"
            else "PROVISIONAL_BEARISH_BIAS"
            if signs < 0 and bias == "BEARISH"
            else "MIXED_OR_UNCERTAIN"
        )
    return dict(
        regime=bias,
        opening_bias=opening,
        evidence=evidence,
        limitations=limitations,
        as_of_utc=timestamp(now).tz_convert("UTC").isoformat(),
        note="Provisional contextual hypothesis only; no precise opening price/gap prediction or calibrated probability.",
    )


def parse_ics(content, source_url, now=None):
    """Official economic/IR calendars. Preserve date-only versus timed events; no NLP date guessing."""
    host = urlparse(source_url).hostname or ""
    if not source_url.startswith("https://") or not host:
        raise InputError("Calendar source must be HTTPS")
    text = content.decode("utf-8-sig") if isinstance(content, bytes) else str(content)
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    records = []
    event = None
    for line in unfolded.splitlines():
        if line.strip() == "BEGIN:VEVENT":
            event = {}
            continue
        if line.strip() == "END:VEVENT":
            if event and "DTSTART" in event:
                raw, params = event["DTSTART"]
                name = event.get("SUMMARY", ("Unspecified event", ""))[0]
                if re.fullmatch(r"\d{8}", raw):
                    day = pd.to_datetime(raw, format="%Y%m%d").date()
                    at = None
                else:
                    zone = next(
                        (p.split("=", 1)[1] for p in params.split(";") if p.startswith("TZID=")), None
                    )
                    dt = (
                        pd.to_datetime(raw, format="%Y%m%dT%H%M%SZ", utc=True)
                        if raw.endswith("Z")
                        else pd.to_datetime(raw, format="%Y%m%dT%H%M%S").tz_localize(zone)
                        if zone
                        else None
                    )
                    if dt is None:
                        raise InputError("Timed ICS event without timezone; date not inferred")
                    day = dt.tz_convert(IST).date()
                    at = dt.tz_convert("UTC").isoformat()
                records.append(
                    dict(
                        symbol="MARKET",
                        event_type="POLICY"
                        if any(w in name.lower() for w in ("fomc", "rate", "policy"))
                        else "MATERIAL_ANNOUNCEMENT",
                        subject=name,
                        event_date=str(day),
                        event_time=at,
                        date_status="CONFIRMED",
                        source_url=source_url,
                        source=host,
                        available_at_utc=timestamp(now).tz_convert("UTC").isoformat(),
                        retrieved_at_utc=timestamp(now).tz_convert("UTC").isoformat(),
                        source_verified=host.endswith(".gov")
                        or host.endswith(".gov.in")
                        or host.endswith(".europa.eu"),
                        impact_direction=None,
                    )
                )
            event = None
            continue
        if event is not None and ":" in line:
            key, value = line.split(":", 1)
            event[key.split(";")[0]] = (value, key)
    return records


def fetch_macro_calendar(session=None, now=None):
    url = "https://www.bls.gov/schedule/news_release/bls.ics"
    response = (session or public_session()).get(url, timeout=15)
    response.raise_for_status()
    return parse_ics(response.content, url, now), {
        "source": url,
        "coverage": "US BLS inflation/employment releases; not a complete global/Indian economic calendar",
        "retrieved_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
    }


def fetch_macro_news(session=None, now=None):
    import xml.etree.ElementTree as ET

    client = session or public_session()
    current = timestamp(now)
    rows = []
    failures = []
    queries = [
        "Federal Reserve markets",
        "Reserve Bank of India monetary policy",
        "India inflation GDP economic releases",
        "US inflation employment payroll markets",
        "geopolitical developments oil markets",
    ]
    for query in queries:
        try:
            response = client.get(
                "https://news.google.com/rss/search",
                params={"q": query + " when:3d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"},
                timeout=12,
            )
            response.raise_for_status()
            tree = ET.fromstring(response.content)
            for item in tree.findall(".//item")[:10]:
                published = item.findtext("pubDate")
                if not published:
                    continue
                at = required_timestamp(published)
                if not 0 <= (current - at).total_seconds() <= 3 * 86400:
                    continue
                rows.append(
                    dict(
                        headline=item.findtext("title"),
                        article_url=item.findtext("link"),
                        published_at_utc=at.tz_convert("UTC").isoformat(),
                        source="Google RSS macro discovery",
                        verification_status="UNVERIFIED",
                        directional_score=0.0,
                        topic=query,
                    )
                )
        except Exception as exc:
            failures.append({"topic": query, "reason": safe_error(exc)})
    unique = {(r["headline"], r["article_url"]): r for r in rows}
    return sorted(unique.values(), key=lambda r: r["published_at_utc"], reverse=True), {
        "status": "PARTIAL" if failures else "DISCOVERY_ONLY",
        "failures": failures,
        "note": "Unverified public headlines, zero directional score; not an exhaustive official economic calendar.",
    }
