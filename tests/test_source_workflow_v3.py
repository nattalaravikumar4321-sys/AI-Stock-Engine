from datetime import date

import pandas as pd

from contracts import Calendar, timestamp
from engine import analyze, sample_candles
from readiness import check_readiness
from research_service import (
    load_state,
    refresh_confirmations,
    refresh_context,
    refresh_filings,
    shortlist,
)


def test_readiness_probes_independent_endpoints_after_profile_failure(monkeypatch):
    calls = []

    class Fake:
        def profile(self):
            calls.append("profile")
            raise RuntimeError("TOKEN_SECRET")

        def ltp(self, keys):
            calls.append("ltp")
            return {keys[0]: {"last_price": 100}}

        def instruments(self, exchange):
            calls.append(exchange)
            return (
                [
                    {
                        "name": "RELIANCE",
                        "tradingsymbol": "RELCE",
                        "instrument_type": "CE",
                        "expiry": "2099-12-31",
                    }
                ]
                if exchange == "NFO"
                else [{"tradingsymbol": "RELIANCE", "instrument_type": "EQ", "instrument_token": 1}]
            )

        def historical_data(self, *a):
            calls.append("history")
            return [{"date": "2026-11-12", "close": 100}]

        def quote(self, keys):
            calls.append("quote")
            return {keys[0]: {"last_price": 100}}

    result = check_readiness(Fake(), True)
    assert result[result.check == "Profile"].iloc[0].status == "FAIL"
    assert result[result.check == "Historical candles"].iloc[0].status == "PASS"
    assert {"profile", "ltp", "NFO", "NSE", "history", "quote"}.issubset(calls)
    assert "TOKEN_SECRET" not in result.to_string()


def test_persisted_live_context_and_safe_failure_health(tmp_path, monkeypatch):
    import research_service as svc

    monkeypatch.setattr(svc, "BASE", tmp_path)
    monkeypatch.setattr(svc, "STATE", tmp_path / "data/research.json")
    monkeypatch.setattr(
        Calendar,
        "load",
        lambda: Calendar(date(2025, 1, 1), date(2027, 12, 31), source="https://www.nseindia.com/calendar"),
    )
    today = timestamp().tz_convert("Asia/Kolkata")
    day = Calendar.load().previous_session(today.date(), include=today.hour * 60 + today.minute >= 930)
    df = pd.DataFrame([dict(index="NIFTY 50", latest_date=str(day), regime="BULLISH_TREND")])
    sectors = pd.DataFrame([dict(sector="IT", latest_date=str(day), trend="BULLISH")])
    monkeypatch.setattr(svc, "build_market_context", lambda kite: (df, {"status": "COMPLETE"}))
    monkeypatch.setattr(svc, "build_sector_context", lambda kite: (sectors, {"status": "COMPLETE"}))
    (tmp_path / "data").mkdir()
    pd.DataFrame([dict(symbol="TEST", sector="IT")]).to_csv(
        tmp_path / "data/sector_membership.csv", index=False
    )
    row = analyze("TEST", sample_candles("TEST"))
    row.update(mode="LIVE_READ_ONLY", freshness="FRESH", calendar_verified=True)
    state = dict(mode="LIVE_READ_ONLY", analyses=[row], health={})
    state = refresh_context(state, object())
    assert state["market"]["direction"] == "BULLISH" and state["sectors"]["TEST"]["direction"] == "BULLISH"
    monkeypatch.setattr(
        svc, "fetch_corporate_announcements", lambda symbols: (pd.DataFrame(), {"status": "LIVE"})
    )
    state = refresh_filings(state)
    assert state["filings"] == []

    class Intraday:
        def historical_data(self, *args):
            return []

    monkeypatch.setattr(
        svc,
        "load_nse_equity_universe",
        lambda kite: (pd.DataFrame([dict(tradingsymbol="TEST", instrument_token=1)]), "fixture"),
    )
    state = refresh_confirmations(state, Intraday())
    assert state["health"]["intraday:TEST"]["status"] == "UNAVAILABLE"

    def fail(kite):
        raise RuntimeError("SECRET_IN_PROVIDER_TEXT")

    monkeypatch.setattr(svc, "build_market_context", fail)
    state = refresh_context(state, object())
    assert state["market"] is None
    assert "SECRET_IN_PROVIDER_TEXT" not in str(state["health"])
    assert load_state()["mode"] == "LIVE_READ_ONLY"
    ranked, _ = shortlist(state)
    assert ranked.iloc[0].decision == "WAIT"


def test_slow_context_refresh_does_not_overwrite_newer_scan(tmp_path):
    from research_service import load_state, save_state

    path = tmp_path / "state.json"
    save_state(
        {
            "mode": "LIVE_READ_ONLY",
            "analyses": [{"symbol": "NEW"}],
            "scan_metadata": {"as_of_utc": "2026-11-13T10:00:00Z"},
        },
        path,
    )
    save_state(
        {
            "mode": "LIVE_READ_ONLY",
            "analyses": [{"symbol": "OLD"}],
            "scan_metadata": {"as_of_utc": "2026-11-13T09:00:00Z"},
            "market": {"direction": "BULLISH"},
        },
        path,
    )
    result = load_state(path)
    assert result["analyses"] == [{"symbol": "NEW"}] and result["market"]["direction"] == "BULLISH"


def test_concurrent_save_preserves_newer_unavailable_source_not_old_favorable_context(tmp_path):
    from research_service import load_state, save_state

    path = tmp_path / "state.json"
    save_state(
        {
            "mode": "LIVE_READ_ONLY",
            "market": None,
            "health": {"market": {"status": "UNAVAILABLE", "retrieved_at_utc": "2026-11-13T10:00:00Z"}},
        },
        path,
    )
    save_state(
        {
            "mode": "LIVE_READ_ONLY",
            "market": {"direction": "BULLISH", "freshness": "FRESH"},
            "health": {"market": {"status": "COMPLETE", "retrieved_at_utc": "2026-11-13T09:59:00Z"}},
        },
        path,
    )
    assert load_state(path)["market"] is None
