"""Dated, issuer-matched RSS discovery; always zero directional contribution."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from urllib.parse import quote, urlparse

import pandas as pd

from contracts import safe_error, timestamp
from sources import public_session

RSS_URL = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AIStockEngine/3.0)"}


def fetch_company_news(
    symbols, session=None, timeout=20, max_items=10, now=None, max_age_days=3, company_names=None
):
    if not 0 < max_age_days <= 30 or not 1 <= max_items <= 100:
        raise ValueError("Invalid news freshness or item limit")
    session = session or public_session()
    current = timestamp(now).tz_convert("UTC")
    requested = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not requested or len(requested) > 30:
        raise ValueError("Enter 1–30 symbols")
    rows, failures = [], []
    for symbol in requested:
        company = (company_names or {}).get(symbol, "")
        query = quote(f'"{company or symbol}" stock India when:{max_age_days}d')
        try:
            response = session.get(RSS_URL.format(query=query), headers=HEADERS, timeout=timeout)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            matched = []
            for item in root.findall(".//item"):
                title, link = item.findtext("title") or "", item.findtext("link") or ""
                raw_date = item.findtext("pubDate")
                if not raw_date:
                    continue
                try:
                    published = timestamp(raw_date).tz_convert("UTC")
                except (ValueError, TypeError):
                    continue
                if not current - timedelta(days=max_age_days) <= published <= current:
                    continue
                symbol_match = bool(re.search(r"(?<![\w])" + re.escape(symbol) + r"(?![\w])", title, re.I))
                company_match = bool(company and re.search(re.escape(company), title, re.I))
                # Very short symbols are collisions unless the exact issuer is supplied.
                if not (company_match or (len(symbol) >= 3 and symbol_match)):
                    continue
                if urlparse(link).scheme not in ("http", "https"):
                    continue
                publisher_node = item.find("source")
                matched.append(
                    dict(
                        symbol=symbol,
                        headline=title,
                        publisher=publisher_node.text if publisher_node is not None else "Google News RSS",
                        published_at=published.isoformat(),
                        article_url=link,
                        source_type="MEDIA DISCOVERY",
                        retrieved_at_utc=current.isoformat(),
                        verification_status="UNVERIFIED",
                        directional_score=0.0,
                        entity_match="ISSUER_NAME" if company_match else "SYMBOL_ONLY — VERIFY ISSUER",
                        freshness="WITHIN_CUTOFF",
                    )
                )
            rows.extend(sorted(matched, key=lambda r: r["published_at"], reverse=True)[:max_items])
        except Exception as exc:
            failures.append({"symbol": symbol, "reason": safe_error(exc)})
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame = (
            frame.drop_duplicates(["symbol", "headline"])
            .drop_duplicates(["symbol", "article_url"])
            .sort_values("published_at", ascending=False)
            .reset_index(drop=True)
        )
    return frame, dict(
        status="PARTIAL" if failures else "LIVE" if rows else "NO_RESULTS",
        source="Google News RSS",
        retrieved_at_utc=current.isoformat(),
        failures=failures,
        symbols=requested,
        note="Unverified discovery only. Publisher and issuer must be checked; directional contribution is zero.",
    )
