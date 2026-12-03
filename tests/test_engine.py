import pytest

from engine import _normalise_instruments, analyze, sample_candles, scan


def test_dynamic_universe_filters_exchange_and_instrument_type():
    raw = [
        {
            "instrument_token": 1,
            "tradingsymbol": "INFY",
            "name": "INFOSYS",
            "instrument_type": "EQ",
            "segment": "NSE",
            "exchange": "NSE",
        },
        {
            "instrument_token": 2,
            "tradingsymbol": "INFY26NOVFUT",
            "name": "",
            "instrument_type": "FUT",
            "segment": "NFO-FUT",
            "exchange": "NFO",
        },
        {
            "instrument_token": 3,
            "tradingsymbol": "GOLDETF",
            "name": "GOLD ETF",
            "instrument_type": "EQ",
            "segment": "NSE",
            "exchange": "NSE",
        },
        {
            "instrument_token": 4,
            "tradingsymbol": "ABC",
            "name": "ABC LTD",
            "instrument_type": "EQ",
            "segment": "BSE",
            "exchange": "BSE",
        },
    ]
    result = _normalise_instruments(raw)
    assert set(result["tradingsymbol"]) == {"INFY", "GOLDETF"}
    assert (result["exchange"] == "NSE").all()
    assert (result["instrument_type"] == "EQ").all()


def test_analyze_returns_valid_direction():
    row = analyze("TEST", sample_candles("TEST"))
    assert row["direction"] in {"BULLISH", "BEARISH", "WATCH", "WAIT"}
    assert row["candle_date"]


def test_analyze_rejects_short_history():
    with pytest.raises(ValueError):
        analyze("TEST", sample_candles("TEST", 20))


def test_sample_scan():
    result, failures, metadata = scan("sample", max_symbols=3)
    assert len(result) == 3
    assert failures == []
    assert metadata["selected_count"] == 3


def test_invalid_scan_limit():
    with pytest.raises(ValueError):
        scan("zerodha", max_symbols=0)


def test_fno_universe_matches_active_stock_underlyings(monkeypatch):
    from datetime import date, timedelta

    import engine

    eq = _normalise_instruments(
        [
            {
                "instrument_token": 1,
                "tradingsymbol": "INFY",
                "name": "INFOSYS",
                "instrument_type": "EQ",
                "segment": "NSE",
                "exchange": "NSE",
            },
            {
                "instrument_token": 2,
                "tradingsymbol": "RELIANCE",
                "name": "RELIANCE INDUSTRIES",
                "instrument_type": "EQ",
                "segment": "NSE",
                "exchange": "NSE",
            },
        ]
    )

    class FakeKite:
        def instruments(self, exchange):
            assert exchange == "NFO"
            return [
                {
                    "name": "INFY",
                    "instrument_type": "CE",
                    "expiry": date.today() + timedelta(days=10),
                    "exchange": "NFO",
                },
                {
                    "name": "NIFTY",
                    "instrument_type": "CE",
                    "expiry": date.today() + timedelta(days=10),
                    "exchange": "NFO",
                },
                {
                    "name": "RELIANCE",
                    "instrument_type": "FUT",
                    "expiry": date.today() - timedelta(days=1),
                    "exchange": "NFO",
                },
            ]

    monkeypatch.setattr(engine, "load_nse_equity_universe", lambda kite, refresh=False: (eq, "test"))
    result, source = engine.load_nse_fno_equity_universe(FakeKite())
    assert result["tradingsymbol"].tolist() == ["INFY"]
    assert "active NFO" in source


def test_analysis_contains_explanatory_evidence():
    row = analyze("TEST", sample_candles("TEST"))
    assert "bullish_evidence" in row
    assert "bearish_evidence" in row
    assert row["score_note"] == "Rule-based screening score; not a probability"


def test_sample_scan_is_ranked_by_strongest_directional_score():
    result, failures, metadata = scan("sample", max_symbols=4)
    scores = result[["bullish_score", "bearish_score"]].max(axis=1).tolist()
    assert scores == sorted(scores, reverse=True)
