import pandas as pd
import pytest

from stock_ranking import rank_candidates


def test_returns_three_ranked_candidates_and_directions():
    data = pd.DataFrame(
        [
            {"symbol": "AAA", "bullish_score": 8, "bearish_score": 2, "bullish_evidence": "trend"},
            {"symbol": "BBB", "bullish_score": 1, "bearish_score": 7, "bearish_evidence": "breakdown"},
            {"symbol": "CCC", "bullish_score": 4, "bearish_score": 5},
            {"symbol": "DDD", "bullish_score": 3, "bearish_score": 2},
        ]
    )
    ranked, meta = rank_candidates(data)
    assert ranked.symbol.tolist() == ["AAA", "BBB", "CCC"]
    assert ranked.direction.tolist() == ["BULLISH", "BEARISH", "BEARISH"]
    assert ranked["rank"].tolist() == [1, 2, 3]
    assert meta["status"] == "COMPLETE"
    assert meta["returned_count"] == 3


def test_does_not_fabricate_when_fewer_than_three_stocks():
    ranked, meta = rank_candidates([{"symbol": "AAA", "bullish_score": 0, "bearish_score": 0}])
    assert len(ranked) == 1
    assert meta["shortfall"] == 2
    assert meta["status"] == "INSUFFICIENT_ANALYSED_STOCKS"
    assert ranked.iloc[0].direction == "MIXED"


def test_deduplicates_symbols_and_handles_missing_scores():
    ranked, meta = rank_candidates(
        [
            {"symbol": "AAA", "bullish_score": 6, "bearish_score": 1},
            {"symbol": "aaa", "bullish_score": 2, "bearish_score": 7},
            {"symbol": "BBB", "bullish_score": None, "bearish_score": None},
        ]
    )
    assert ranked.symbol.tolist() == ["AAA", "BBB"]
    assert ranked.iloc[0].direction == "BEARISH"
    assert meta["returned_count"] == 2


def test_requires_analysis_columns():
    with pytest.raises(ValueError, match="Missing required"):
        rank_candidates(pd.DataFrame([{"symbol": "AAA"}]))


def test_limit_must_be_positive():
    with pytest.raises(ValueError, match="at least 1"):
        rank_candidates([], limit=0)
