import pandas as pd
import pytest

from sector_intelligence import (
    rank_sector_strength,
    resolve_sector_instruments,
    summarise_sector_history,
)


def _inst(token, symbol):
    return {
        "instrument_token": token,
        "tradingsymbol": symbol,
        "exchange": "NSE",
        "segment": "INDICES",
        "instrument_type": "INDEX",
    }


def test_resolves_nse_sector_indices_and_benchmark():
    raw = [_inst(1, "NIFTY AUTO"), _inst(2, "NIFTY IT"), _inst(3, "NIFTY 50"), _inst(4, "NIFTY BANK")]
    found = resolve_sector_instruments(raw)
    assert set(found) == {"Auto", "IT", "NIFTY 50", "Bank"}


def test_ignores_wrong_exchange():
    raw = [_inst(1, "NIFTY AUTO")]
    raw[0]["exchange"] = "BSE"
    assert resolve_sector_instruments(raw) == {}


def test_summarises_daily_history():
    dates = pd.date_range("2026-01-01", periods=65, freq="B")
    result = summarise_sector_history(
        pd.DataFrame({"date": dates, "close": [100 + i for i in range(65)]}), "Auto"
    )
    assert result["trend"] == "BULLISH"
    assert result["return_5d_pct"] is not None
    assert result["return_20d_pct"] is not None


def test_rejects_insufficient_history():
    with pytest.raises(ValueError):
        summarise_sector_history([{"date": "2026-01-01", "close": 100}], "Auto")


def test_relative_strength_ranks_leader_over_lagger():
    rows = [
        {"sector": "NIFTY 50", "return_5d_pct": 1.0, "return_20d_pct": 2.0},
        {"sector": "Auto", "return_5d_pct": 3.0, "return_20d_pct": 5.0},
        {"sector": "IT", "return_5d_pct": -1.0, "return_20d_pct": 0.0},
    ]
    result = rank_sector_strength(rows)
    assert result.iloc[0]["sector"] == "Auto"
    assert result.iloc[0]["relative_bias"] == "LEADING"
    assert result.iloc[1]["relative_bias"] == "LAGGING"


def test_missing_benchmark_keeps_relative_strength_unknown():
    result = rank_sector_strength([{"sector": "Auto", "return_5d_pct": 2.0, "return_20d_pct": 4.0}])
    assert pd.isna(result.iloc[0]["relative_strength_score"])
