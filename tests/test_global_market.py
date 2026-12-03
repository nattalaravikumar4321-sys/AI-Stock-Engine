import pandas as pd

from global_market import _normalise_history, _sentiment, build_global_context


def test_normalise_history_calculates_daily_change():
    idx = pd.date_range("2026-01-01", periods=2, freq="B", tz="UTC")
    frame = pd.DataFrame({"Close": [100.0, 102.0]}, index=idx)
    result = _normalise_history(frame, "S&P 500", "^GSPC", "US_INDEX")
    assert result["change_pct"] == 2.0
    assert result["status"] == "OK"


def test_sentiment_positive_when_breadth_positive():
    rows = [
        {"group": "US_INDEX", "change_pct": 1.0, "status": "OK"},
        {"group": "US_INDEX", "change_pct": 0.5, "status": "OK"},
        {"group": "ASIA_INDEX", "change_pct": -0.2, "status": "OK"},
    ]
    result = _sentiment(rows)
    assert result["label"] == "POSITIVE"
    assert result["advancing"] == 2
    assert result["declining"] == 1


def test_sentiment_ignores_macro_series():
    rows = [{"group": "MACRO", "change_pct": 2.0, "status": "OK"}]
    assert _sentiment(rows)["label"] == "INSUFFICIENT_DATA"


def test_build_context_reports_partial_data():
    def provider(ticker):
        if ticker == "^GSPC":
            idx = pd.date_range("2026-01-01", periods=2, freq="B", tz="UTC")
            return pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        raise RuntimeError("provider unavailable")

    frame, meta = build_global_context(provider)
    assert len(frame) == 1
    assert meta["status"] == "PARTIAL"
    assert meta["returned_instruments"] == 1
    assert meta["gift_nifty_status"] == "NOT_INCLUDED"
