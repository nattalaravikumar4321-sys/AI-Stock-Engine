"""Evidence triage across exchange filings and media headlines; not probabilities."""

from __future__ import annotations

import pandas as pd

CATEGORY_WEIGHTS = {
    "POSITIVE": 2.0,
    "NEGATIVE": -2.0,
    "MATERIAL_REVIEW": 0.5,
    "NEUTRAL_REVIEW": 0.0,
}


def score_catalysts(announcements, news=None):
    filings = pd.DataFrame(announcements).copy() if announcements is not None else pd.DataFrame()
    media = pd.DataFrame(news).copy() if news is not None else pd.DataFrame()
    parts = []
    if not filings.empty:
        filings["evidence_type"] = "OFFICIAL_EXCHANGE_FILING"
        filings["evidence_weight"] = 1.0
        filings["evidence_status"] = "EXCHANGE DISCLOSURE — READ ORIGINAL"
        filings["catalyst_score"] = (
            filings.get("category", pd.Series(index=filings.index, dtype=str)).map(CATEGORY_WEIGHTS).fillna(0)
        )
        filings["headline_or_subject"] = filings.get("subject", "")
        filings["source_link"] = filings.get("source_url", "")
        parts.append(filings)
    if not media.empty:
        media["evidence_type"] = "MEDIA_HEADLINE"
        media["evidence_weight"] = 0.25
        media["evidence_status"] = "UNVERIFIED MEDIA LEAD — DO NOT TREAT AS CONFIRMED"
        media["catalyst_score"] = 0.0
        media["headline_or_subject"] = media.get("headline", "")
        media["source_link"] = media.get("article_url", "")
        parts.append(media)
    if not parts:
        return pd.DataFrame(
            columns=[
                "symbol",
                "headline_or_subject",
                "evidence_type",
                "catalyst_score",
                "evidence_status",
                "source_link",
            ]
        )
    combined = pd.concat(parts, ignore_index=True, sort=False)
    combined["directional_score"] = 0.0
    combined["triage_score"] = combined["catalyst_score"]
    combined["execution_status"] = "RESEARCH ONLY — NO TRADE SIGNAL"
    return combined.sort_values(
        ["catalyst_score", "published_at"], ascending=[False, False], na_position="last"
    ).reset_index(drop=True)
