"""Rank analysed NSE F&O stocks into a fixed-size research shortlist.

This module ranks existing technical-analysis outputs only. It does not claim
probabilities, does not create trade entries, and never places orders.
"""

from __future__ import annotations

import math
from typing import Iterable

import pandas as pd

REQUIRED_COLUMNS = {"symbol", "bullish_score", "bearish_score"}


def _score(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def rank_candidates(analyses: pd.DataFrame | Iterable[dict], limit: int = 3) -> tuple[pd.DataFrame, dict]:
    """Return up to ``limit`` unique stocks ranked by strongest directional score.

    The shortlist is deliberately separate from trade-entry validation. A weak
    stock can appear as a C-tier research candidate, but must not be treated as
    a confirmed trade. If fewer than ``limit`` unique analysed stocks are
    supplied, the function reports the shortfall rather than fabricating rows.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    frame = analyses.copy() if isinstance(analyses, pd.DataFrame) else pd.DataFrame(list(analyses))
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"Missing required analysis columns: {sorted(missing)}")
    if frame.empty:
        return pd.DataFrame(
            columns=[
                "rank",
                "symbol",
                "direction",
                "score",
                "quality",
                "bullish_score",
                "bearish_score",
                "evidence",
                "execution_status",
            ]
        ), {
            "requested_count": limit,
            "returned_count": 0,
            "shortfall": limit,
            "status": "NO_ANALYSED_CANDIDATES",
            "score_note": "Rule-based ranking score; not a probability.",
        }

    rows = []
    for record in frame.to_dict("records"):
        symbol = str(record.get("symbol", "")).strip().upper()
        if not symbol:
            continue
        bull = _score(record.get("bullish_score"))
        bear = _score(record.get("bearish_score"))
        if bull > bear:
            direction, score = "BULLISH", bull
            evidence = record.get("bullish_evidence", "")
        elif bear > bull:
            direction, score = "BEARISH", bear
            evidence = record.get("bearish_evidence", "")
        else:
            direction, score = "MIXED", bull
            evidence = "Bullish and bearish scores are tied"
        # Existing engine scores currently top out at 9. Tiers are screening
        # labels and should be recalibrated when additional data layers arrive.
        quality = "A — High" if score >= 7 else "B — Developing" if score >= 5 else "C — Speculative"
        rows.append(
            {
                "symbol": symbol,
                "direction": direction,
                "score": score,
                "quality": quality,
                "bullish_score": bull,
                "bearish_score": bear,
                "score_gap": abs(bull - bear),
                "evidence": str(evidence or "No directional evidence supplied"),
                "execution_status": "RESEARCH ONLY — intraday confirmation required",
                "candle_date": record.get("candle_date"),
                "close": record.get("close"),
                "volume_ratio": record.get("volume_ratio"),
                "rsi14": record.get("rsi14"),
                "adx14": record.get("adx14"),
                "source_direction": record.get("direction"),
            }
        )

    ranked = pd.DataFrame(rows)
    if ranked.empty:
        ranked = pd.DataFrame(
            columns=[
                "symbol",
                "direction",
                "score",
                "quality",
                "bullish_score",
                "bearish_score",
                "score_gap",
                "evidence",
                "execution_status",
            ]
        )
    else:
        ranked = (
            ranked.sort_values(
                ["score", "score_gap", "symbol"], ascending=[False, False, True], kind="stable"
            )
            .drop_duplicates("symbol", keep="first")
            .head(limit)
            .reset_index(drop=True)
        )
        ranked.insert(0, "rank", range(1, len(ranked) + 1))

    count = len(ranked)
    return ranked, {
        "requested_count": limit,
        "returned_count": count,
        "shortfall": max(0, limit - count),
        "status": "COMPLETE" if count == limit else "INSUFFICIENT_ANALYSED_STOCKS",
        "score_note": "Rule-based ranking score; not a probability.",
        "selection_note": "Ranks the strongest available direction per stock. Ranking does not mean an entry is valid.",
    }
