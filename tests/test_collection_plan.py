"""Regression tests for collecting charts/derivatives for different top-stock lists."""

from copy import deepcopy
from datetime import date

import pandas as pd
import pytest

from contracts import Calendar
from collection_plan import begin_collection, collection_coverage, collection_symbols

NOW = "2026-11-13 10:30+05:30"


def state():
    return {"mode": "LIVE_READ_ONLY", "analyses": [
        {"symbol": s, "close": 100, "trend": "UP", "candle_date": "2026-11-12"}
        for s in ("PNB", "GRASIM", "BANKINDIA", "FORTIS")
    ], "watchlists": {"bullish": [{"symbol": "FORTIS"}]}}


@pytest.fixture
def rank(monkeypatch):
    import research_service as svc
    order = ["BANKINDIA", "PNB", "GRASIM", "FORTIS"]
    def ranking(current, now=None, limit=3):
        return pd.DataFrame([{"symbol": s, "confirmation_trigger": 100} for s in order[:limit]]), {}
    monkeypatch.setattr(svc, "shortlist", ranking)
    return order


def test_plan_uses_ranked_stock_list_not_an_unrelated_weekly_watchlist(rank):
    s = state()
    assert begin_collection(s, limit=2, now=NOW) == ["BANKINDIA", "PNB"]
    rank[:] = ["FORTIS", "GRASIM", "PNB", "BANKINDIA"]
    assert begin_collection(s, limit=2, now=NOW) == ["BANKINDIA", "PNB"]
    assert begin_collection(s, limit=2, now=NOW, force=True) == ["FORTIS", "GRASIM"]


def test_plan_expires_and_new_scan_invalidates_it(rank):
    s = state()
    begin_collection(s, limit=2, now=NOW)
    old = s["collection_plan"]["cycle_id"]
    begin_collection(s, limit=2, now="2026-11-13 10:46+05:30")
    assert s["collection_plan"]["cycle_id"] != old
    old = s["collection_plan"]["cycle_id"]
    s["scan_metadata"] = {"as_of_utc": "2026-11-13T05:17:00Z"}
    begin_collection(s, limit=2, now="2026-11-13 10:47+05:30")
    assert s["collection_plan"]["cycle_id"] != old


def test_no_collection_is_not_reported_as_a_rejected_option(rank):
    s = state()
    begin_collection(s, limit=2, now=NOW)
    report = collection_coverage(s)
    assert report["eligible_stock_count"] == 4 and report["planned_candidates"] == 2
    assert report["candidates_with_all_sources_attempted"] == 0
    assert report["rows"][0]["options"] == "NOT_ATTEMPTED"
    with pytest.raises(ValueError):
        collection_symbols(s, symbols=["NOT_IN_UNIVERSE"], now=NOW)
    with pytest.raises(ValueError):
        begin_collection({"mode": "OFFLINE_DEMO"}, now=NOW)


def install_source_mocks(monkeypatch, rank, fail_charts=False):
    import research_service as svc
    import research_workflow as flow
    import derivatives_intelligence as derivatives
    import earnings_intelligence as earnings

    calls = {"futures": [], "options": [], "charts": []}
    names = ["PNB", "GRASIM", "BANKINDIA", "FORTIS"]
    class Broker:
        def instruments(self, exchange):
            return []
        def historical_data(self, token, *args):
            calls["charts"].append(names[token - 1])
            if fail_charts:
                raise RuntimeError("PRIVATE_PROVIDER_TEXT")
            return [{"date": "2026-11-13 10:25+05:30", "close": 101}]
    class History:
        def observe(self, row, now):
            return row
    def futures(kite, symbol, *args, **kwargs):
        calls["futures"].append(symbol)
        return {"freshness": "LATEST_COMPLETED_SESSION", "as_of": "2026-11-12"}
    def options(kite, symbol, *args, **kwargs):
        calls["options"].append(symbol)
        # Pretend enrichment changes the score order before chart collection.
        rank[:] = ["FORTIS", "GRASIM", "PNB", "BANKINDIA"]
        return pd.DataFrame([{"tradingsymbol": symbol + "CE"}]), {"spot": 101}
    monkeypatch.setattr(flow, "futures_context", futures)
    monkeypatch.setattr(flow, "build_options_snapshot", options)
    monkeypatch.setattr(flow, "option_volatility", lambda row, rv: row)
    monkeypatch.setattr(derivatives, "fetch_delivery_history", lambda *args: [])
    monkeypatch.setattr(svc, "save_state", lambda current: None)
    monkeypatch.setattr(svc, "load_nse_equity_universe", lambda kite: (pd.DataFrame([
        {"tradingsymbol": s, "instrument_token": i + 1} for i, s in enumerate(names)
    ]), "test master"))
    monkeypatch.setattr(earnings, "EarningsStore", lambda: type("Store", (), {"rows": lambda *args, **kwargs: []})())
    monkeypatch.setattr(svc, "analyze_intraday", lambda *args: {
        "last_candle_time": "2026-11-13 10:25+05:30", "close": 101,
        "relative_volume": 2, "orb_breakout": True, "above_vwap": True,
        "data_quality": "OK", "is_latest_session_today": True,
    })
    monkeypatch.setattr(svc, "multi_timeframe", lambda *args: {"all_four_aligned": False,
        "frames": {"5": {"direction": "BULLISH", "warmup_ready": True}}})
    monkeypatch.setattr(svc, "analyze_intraday15", lambda *args: {})
    monkeypatch.setattr(Calendar, "load", lambda: Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/test-calendar"))
    return Broker(), History(), calls


def test_same_list_reaches_actual_derivatives_and_chart_collectors_when_scores_change(monkeypatch, rank):
    import research_service as svc
    import research_workflow as flow
    broker, history, calls = install_source_mocks(monkeypatch, rank)
    s = state()
    planned = begin_collection(s, limit=2, now=NOW)
    flow.refresh_derivatives(s, broker, NOW, limit=2, history=history)
    svc.refresh_confirmations(s, broker, max_symbols=2, now=NOW)
    assert planned == ["BANKINDIA", "PNB"]
    assert calls["futures"] == calls["options"] == calls["charts"] == planned
    coverage = collection_coverage(s)
    assert coverage["candidates_with_all_sources_attempted"] == 2
    assert s["timeframes"]["BANKINDIA"]["all_four_aligned"] is False


def test_failed_source_and_successful_recovery_are_not_hidden(monkeypatch, rank):
    import research_service as svc
    import research_workflow as flow
    broker, history, calls = install_source_mocks(monkeypatch, rank, fail_charts=True)
    s = state()
    begin_collection(s, limit=2, now=NOW)
    s["derivative_health"] = {"BANKINDIA:future": {"status": "UNAVAILABLE", "reason": "old error"}}
    flow.refresh_derivatives(s, broker, NOW, limit=2, history=history)
    svc.refresh_confirmations(s, broker, max_symbols=2, now=NOW)
    assert s["derivative_health"]["BANKINDIA:future"]["reason"] is None
    report = collection_coverage(s)
    assert report["rows"][0]["charts"] == "UNAVAILABLE"
    assert report["candidates_with_all_sources_attempted"] == 2
    assert "PRIVATE_PROVIDER_TEXT" not in str(s["health"])


def test_scan_membership_and_budget_are_enforced(rank):
    s = state()
    for budget in (0, -1, True, 2.5):
        with pytest.raises(ValueError):
            begin_collection(s, limit=budget, now=NOW)
    with pytest.raises(ValueError):
        collection_symbols(s, ["PNB", "GRASIM"], limit=1, now=NOW)
    begin_collection(s, limit=2, now=NOW)
    previous = deepcopy(s["collection_plan"])
    s["collection_plan"]["symbols"] = ["FOREIGN_SYMBOL"]
    assert begin_collection(s, limit=2, now=NOW) == ["BANKINDIA", "PNB"]
    assert s["collection_plan"]["cycle_id"] != previous["cycle_id"]
