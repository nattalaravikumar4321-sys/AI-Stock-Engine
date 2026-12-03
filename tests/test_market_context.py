import pandas as pd
import pytest

from market_context import (
    _resolve_index_instruments,
    _summarise_candles,
    build_market_context,
)


def test_resolves_known_nse_indices():
    raw = [
        {
            "instrument_token": 1,
            "tradingsymbol": "NIFTY 50",
            "instrument_type": "INDEX",
            "segment": "INDICES",
            "exchange": "NSE",
        },
        {
            "instrument_token": 2,
            "tradingsymbol": "NIFTY BANK",
            "instrument_type": "INDEX",
            "segment": "INDICES",
            "exchange": "NSE",
        },
        {
            "instrument_token": 3,
            "tradingsymbol": "INDIA VIX",
            "instrument_type": "INDEX",
            "segment": "INDICES",
            "exchange": "NSE",
        },
    ]
    result = _resolve_index_instruments(raw, "NSE")
    assert set(result) == {"NIFTY 50", "NIFTY BANK", "INDIA VIX"}


def test_resolves_sensex_from_bse_only():
    raw = [
        {
            "instrument_token": 4,
            "tradingsymbol": "SENSEX",
            "instrument_type": "INDEX",
            "segment": "INDICES",
            "exchange": "BSE",
        },
    ]
    result = _resolve_index_instruments(raw, "BSE")
    assert set(result) == {"SENSEX"}
    assert result["SENSEX"]["instrument_token"] == 4


def test_does_not_resolve_sensex_from_nse():
    raw = [
        {
            "instrument_token": 4,
            "tradingsymbol": "SENSEX",
            "instrument_type": "INDEX",
            "segment": "INDICES",
            "exchange": "BSE",
        },
    ]
    assert _resolve_index_instruments(raw, "NSE") == {}


def test_summary_detects_bullish_trend():
    dates = pd.date_range("2026-01-01", periods=65, freq="B")
    closes = [100 + i for i in range(65)]
    result = _summarise_candles(pd.DataFrame({"date": dates, "close": closes}), "NIFTY 50")
    assert result["regime"] == "BULLISH_TREND"
    assert result["change_1d_pct"] > 0
    assert result["return_5d_pct"] is not None
    assert result["volatility_regime"] is None


def test_summary_detects_bearish_trend():
    dates = pd.date_range("2026-01-01", periods=65, freq="B")
    closes = [200 - i for i in range(65)]
    result = _summarise_candles(pd.DataFrame({"date": dates, "close": closes}), "NIFTY 50")
    assert result["regime"] == "BEARISH_TREND"


def test_vix_has_volatility_not_directional_classification():
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    rising = _summarise_candles(
        pd.DataFrame({"date": dates, "close": [15, 15, 15, 15, 15, 15, 15, 15, 15, 16]}),
        "INDIA VIX",
    )
    falling = _summarise_candles(
        pd.DataFrame({"date": dates, "close": [16, 16, 16, 16, 16, 16, 16, 16, 16, 15]}),
        "INDIA VIX",
    )
    assert rising["regime"] == "VOLATILITY_INDEX"
    assert rising["volatility_regime"] == "RISING_VOLATILITY"
    assert falling["volatility_regime"] == "FALLING_VOLATILITY"


def test_vix_stable_classification():
    dates = pd.date_range("2026-01-01", periods=10, freq="B")
    result = _summarise_candles(
        pd.DataFrame({"date": dates, "close": [15] * 9 + [15.05]}),
        "INDIA VIX",
    )
    assert result["volatility_regime"] == "STABLE_VOLATILITY"


def test_summary_rejects_insufficient_candles():
    with pytest.raises(ValueError):
        _summarise_candles([{"date": "2026-01-01", "close": 100}], "NIFTY 50")


def test_build_context_reports_missing_indices():
    class FakeKite:
        def instruments(self, exchange):
            return []

    frame, meta = build_market_context(FakeKite())
    assert frame.empty
    assert meta["status"] == "PARTIAL"
    assert len(meta["failures"]) == 5
    assert meta["requested_indices"] == 5
