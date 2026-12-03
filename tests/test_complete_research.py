from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date

import pandas as pd
import pytest

from alerts import alert_records, deliver_pending, emit_local_alerts
from contracts import Calendar, timestamp
from derivatives_intelligence import OptionHistory, option_volatility
from earnings_intelligence import (
    EarningsStore,
    earnings_surprise,
    financial_comparison,
    parse_xbrl,
    reaction_scenario,
)
from engine import sample_candles
from event_intelligence import EventStore, normalize_event
from learning_intelligence import infer_model, journal_lessons, train_walk_forward
from market_intelligence import parse_ics
from notifications import TelegramNotifier
from opportunity_engine import rank_opportunities
from research_workflow import build_report
from timeframe_intelligence import aggregate_bars, multi_timeframe
from weekly_intelligence import attach_relative_strength, weekly_features

NOW = "2026-11-13 10:30+05:30"
CAL = Calendar(date(2025, 1, 1), date(2027, 12, 31), source="https://www.nseindia.com/calendar")


def valid_state(symbol="TEST"):
    option = dict(
        tradingsymbol=symbol + "26NOV100CE",
        underlying=symbol,
        option_type="CE",
        strike=100,
        expiry="2026-11-26",
        lot_size=250,
        bid=10,
        ask=10.1,
        bid_qty=1000,
        ask_qty=1000,
        volume=10000,
        oi=10000,
        quote_timestamp=NOW,
        spot_timestamp=NOW,
        underlying_spot=110.2,
        assessment="REVIEW",
        spread_pct=1.0,
        iv_pct=25.0,
        delta=0.55,
        oi_baseline_status="OBSERVED",
        oi_change=100,
        volatility_pricing="WITHIN_HEURISTIC_RANGE",
    )
    row = dict(
        symbol=symbol,
        company="Test company",
        return5_pct=4.0,
        relative5_nifty_pct=2.0,
        relative5_sector_pct=2.0,
        weekly_ready=True,
        relative_volume5=1.6,
        trend="UP",
        breakout5=True,
        breakout20=True,
        bullish_retest=False,
        close=108.0,
        ema20=106.0,
        ema50=100.0,
        atr14=3.0,
        high=110.0,
        low=104.0,
        mode="LIVE_READ_ONLY",
        freshness="FRESH",
        calendar_verified=True,
        candle_date="2026-11-12",
    )
    context = dict(direction="BULLISH", freshness="FRESH", retrieved_at_utc=NOW, session_date="2026-11-12")
    frames = {
        str(n): dict(
            timestamp_utc="2026-11-13 10:15+05:30" if n == 60 else NOW,
            direction="BULLISH",
            freshness="FRESH",
            close=110.2,
        )
        for n in (5, 15, 60)
    }
    return dict(
        mode="LIVE_READ_ONLY",
        scan_session="2026-11-13",
        analyses=[row],
        market=context,
        sectors={symbol: context.copy()},
        futures={symbol: dict(freshness="LATEST_COMPLETED_SESSION", positioning="LONG_BUILDUP_PROXY")},
        options={symbol: [option]},
        event_calendar={"next30": []},
        event_health={"status": "COMPLETE", "retrieved_at_utc": NOW},
        timeframes={symbol: dict(all_four_aligned=True, frames=frames)},
        intraday={symbol: dict(direction="BULLISH", triggered=True, complete=True, timestamp_utc=NOW)},
    )


def test_weekly_exact_five_sessions_and_missing_gap():
    bars = sample_candles("WEEKLY", 70)
    a = weekly_features(bars, NOW, CAL)
    assert len(a["weekly_ohlcv"]) == 5 and a["weekly_ready"]
    assert a["return5_pct"] == pytest.approx((bars.close.iloc[-1] / bars.close.iloc[-6] - 1) * 100, abs=1e-4)
    assert a["highest5"] == bars.high.tail(5).max() and a["avg_volume5"] == bars.volume.tail(5).mean()
    assert a["realized_vol20_pct"] > 0 and "institutional" in a["participation_note"]
    assert not weekly_features(bars.drop(index=len(bars) - 3), NOW, CAL)["weekly_ready"]


def test_weekly_future_bar_does_not_leak_and_benchmark_dates_must_match():
    bars = sample_candles("WEEKLY", 70)
    future = bars.iloc[-1:].copy()
    future["date"] = pd.Timestamp("2026-11-16")
    future[["open", "high", "low", "close"]] *= 20
    a = weekly_features(bars, NOW, CAL)
    b = weekly_features(pd.concat([bars, future]), NOW, CAL)
    assert a == b
    row = {"symbol": "TEST", **a}
    market = [dict(index="NIFTY 50", return_5d_pct=1, latest_date="2026-11-12")]
    sector = [dict(sector="IT", return_5d_pct=2, latest_date="2026-11-11")]
    result = attach_relative_strength([row], market, sector, {"TEST": "IT"})[0]
    assert (
        result["relative5_nifty_pct"] == pytest.approx(a["return5_pct"] - 1)
        and result["relative5_sector_pct"] is None
    )


def intraday_history():
    rows = []
    for day in pd.bdate_range("2026-10-26", "2026-11-13"):
        for i, at in enumerate(
            pd.date_range(str(day.date()) + " 09:15", periods=75, freq="5min", tz="Asia/Kolkata")
        ):
            price = 100 + len(rows) * 0.01
            rows.append(
                dict(date=at, open=price, high=price + 0.2, low=price - 0.1, close=price + 0.1, volume=1000)
            )
    return pd.DataFrame(rows)


def test_all_intraday_frames_completed_and_hourly_gaps_not_interpolated():
    bars = intraday_history()
    result = multi_timeframe(bars, "BULLISH", NOW, CAL)
    assert set(result["frames"]) == {"5", "15", "60"} and result["all_four_aligned"]
    for key, row in result["frames"].items():
        assert timestamp(row["timestamp_utc"]) <= timestamp(NOW) and "macd" in row and "rsi14" in row
    hourly = aggregate_bars(bars, 60, NOW, CAL)
    at = timestamp("2026-11-13 09:20+05:30")
    changed = aggregate_bars(bars[bars.date != at], 60, NOW, CAL)
    assert len(changed) == len(hourly) - 1


def test_event_date_is_not_publication_date_and_asof_excludes_future_capture(tmp_path):
    store = EventStore(tmp_path / "events.db")
    event = normalize_event(
        dict(
            symbol="TEST",
            bm_purpose="Quarterly financial results",
            bm_date="14-Nov-2026",
            an_dt="12-Nov-2026 17:00",
        ),
        "https://www.nseindia.com/api/corporate-board-meetings",
        NOW,
        "bm_date",
    )
    store.ingest([event])
    assert store.as_of("2026-11-13 10:29+05:30") == []
    assert store.calendar(NOW)["tomorrow"][0]["event_type"] == "QUARTERLY_RESULTS"
    undated = normalize_event(
        dict(symbol="OTHER", subject="Board meeting", an_dt="12-Nov-2026"),
        "https://www.nseindia.com/filings",
        NOW,
    )
    assert undated["event_date"] is None and undated["date_status"] == "UNCONFIRMED"
    store.review(event["event_id"], "ACKNOWLEDGED", "Original official schedule read", NOW)
    assert store.as_of(NOW)[0]["review_status"] == "ACKNOWLEDGED"


def actual(symbol="TEST", end="2026-09-30", revenue=200, profit=30, published="2026-11-12 17:00+05:30"):
    return dict(
        symbol=symbol,
        period_end=end,
        revenue=revenue,
        net_profit=profit,
        eps=2,
        published_at=published,
        available_at=published,
        source_url="https://www.nseindia.com/results.xml",
        currency="INR",
        basis="CONSOLIDATED",
    )


def test_financial_growth_dated_consensus_and_all_four_reaction_cases(tmp_path):
    store = EarningsStore(tmp_path / "financials.db")
    store.import_actuals(
        [
            actual(end="2025-09-30", revenue=100, profit=10, published="2025-11-12 17:00+05:30"),
            actual(end="2026-06-30", revenue=160, profit=20, published="2026-08-12 17:00+05:30"),
            actual(),
        ],
        NOW,
    )
    comparison = financial_comparison(store.rows(now=NOW), "TEST", NOW)
    assert comparison["yoy_revenue_growth_pct"] == 100 and comparison["qoq_net_profit_growth_pct"] == 50
    assert comparison["net_margin_pct"] == 15
    estimate = dict(
        symbol="TEST",
        period_end="2026-09-30",
        revenue=180,
        net_profit=25,
        eps=1.8,
        available_at="2026-11-11 10:00+05:30",
        source_url="https://provider.example/estimate",
        currency="INR",
        basis="CONSOLIDATED",
    )
    store.import_estimates([estimate], NOW)
    assert (
        earnings_surprise(comparison["actual"], store.rows("estimates", NOW))["net_profit_surprise_pct"] == 20
    )
    future = {**estimate, "available_at": "2026-11-13 09:00+05:30"}
    assert earnings_surprise(comparison["actual"], [future])["status"] == "UNAVAILABLE"
    scenarios = {reaction_scenario(f, p) for f in ("POSITIVE", "NEGATIVE") for p in (-1, 1)}
    assert len(scenarios) == 4 and reaction_scenario("UNKNOWN", 1) == "INSUFFICIENT_EVIDENCE"


def test_xbrl_parser_and_missing_figures_are_not_invented():
    content = b"""<xbrl><context id="q"><period><startDate>2026-07-01</startDate><endDate>2026-09-30</endDate></period></context><unit id="u"><measure>INR</measure></unit><RevenueFromOperations contextRef="q" unitRef="u">200</RevenueFromOperations><ProfitLossForPeriod contextRef="q" unitRef="u">30</ProfitLossForPeriod></xbrl>"""
    rows = parse_xbrl(
        content, "TEST", "2026-11-12 17:00+05:30", "https://www.nseindia.com/results.xml", now=NOW
    )
    assert rows[0]["revenue"] == 200 and rows[0]["net_profit"] == 30 and rows[0]["eps"] is None
    with pytest.raises(ValueError):
        parse_xbrl(b"<!DOCTYPE x><x/>", "TEST", NOW, "https://www.nseindia.com/a", now=NOW)


def test_option_oi_baseline_and_realized_volatility(tmp_path):
    history = OptionHistory(tmp_path / "oi.db")
    q = valid_state()["options"]["TEST"][0]
    first = history.observe(q, NOW)
    assert first["oi_change"] is None
    later = "2026-11-13 10:31+05:30"
    second = history.observe({**q, "quote_timestamp": later, "oi": 11000}, later)
    assert second["oi_change"] == 1000 and second["oi_change_horizon"].startswith("SINCE_PREVIOUS")
    assert option_volatility(q, 10)["volatility_pricing"] == "IV_RICH_REVIEW"


def test_seven_factor_score_and_missing_option_independent_gate():
    state = valid_state()
    frame, meta = rank_opportunities(state, NOW, CAL)
    assert len(meta["weights"]) == 7 and sum(meta["weights"].values()) == 100
    assert frame.iloc[0].decision == "TRADE WATCH" and frame.iloc[0].quantity_recommended is None
    assert frame.iloc[0].score == pytest.approx(sum(frame.iloc[0].score_breakdown.values()))
    state["options"] = {}
    blocked, _ = rank_opportunities(state, NOW, CAL)
    assert blocked.iloc[0].decision == "WAIT" and not blocked.iloc[0].alert_eligible


def test_live_extension_stale_timeframe_and_near_earnings_reject():
    for changed in ("extension", "timeframe", "event"):
        state = valid_state()
        if changed == "extension":
            state["options"]["TEST"][0]["underlying_spot"] = 130
        elif changed == "timeframe":
            state["timeframes"]["TEST"]["frames"]["15"]["timestamp_utc"] = "2026-11-13 09:00+05:30"
        else:
            state["event_calendar"]["next30"] = [
                dict(
                    symbol="TEST",
                    event_date="2026-11-13",
                    event_type="QUARTERLY_RESULTS",
                    date_status="CONFIRMED",
                )
            ]
        frame, _ = rank_opportunities(state, NOW, CAL)
        assert frame.iloc[0].decision == "WAIT", changed


def eligible(symbol):
    return rank_opportunities(valid_state(symbol), NOW, CAL)[0].iloc[0].to_dict()


def test_three_per_day_cap_across_refreshes_threads_and_restart(tmp_path):
    assert emit_local_alerts([eligible("AAA"), eligible("BBB")], True, NOW, CAL, tmp_path) == 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(
            pool.map(lambda s: emit_local_alerts([eligible(s)], True, NOW, CAL, tmp_path), ["CCC", "DDD"])
        )
    assert sum(counts) == 1 and len(alert_records(tmp_path)) == 3
    assert emit_local_alerts([eligible("EEE")], True, NOW, CAL, tmp_path) == 0
    assert emit_local_alerts([{"symbol": "BAD", "decision": "TRADE WATCH"}], True, NOW, CAL, tmp_path) == 0


def test_telegram_optin_timeout_redaction_and_outbox_no_duplicate(tmp_path):
    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True, "result": {"message_id": 42}}

    class Session:
        calls = 0

        def post(self, url, **kwargs):
            self.calls += 1
            assert kwargs["json"]["chat_id"] == "OWN_CHAT"
            assert "No quantity" in kwargs["json"]["text"]
            return Response()

    session = Session()
    notifier = TelegramNotifier("FAKE_TEST_TOKEN", "OWN_CHAT", session)
    emit_local_alerts([eligible("AAA")], True, NOW, CAL, tmp_path)
    assert deliver_pending(notifier, tmp_path, NOW, CAL)[0]["status"] == "SENT"
    assert deliver_pending(notifier, tmp_path, NOW, CAL) == [] and session.calls == 1

    class Failed:
        def post(self, *a, **k):
            raise RuntimeError("botVERY_SECRET_TOKEN")

    assert "VERY_SECRET" not in str(
        TelegramNotifier("VERY_SECRET_TOKEN", "OWN_CHAT", Failed()).send(eligible("AAA"))
    )


def test_twelve_report_sections_and_no_synthetic_live_premiums():
    state = valid_state()
    report = build_report(state, "premarket", NOW)
    assert len(report["sections"]) == 12 and report["status"] == "PROVISIONAL_RESEARCH"
    assert "No quantity" not in str(
        report["shortlist"]
    )  # Structured fields, not a fabricated size recommendation.
    assert report["shortlist"][0]["quantity_recommended"] is None


def test_ics_timezone_and_missing_timezone_rejection():
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART;TZID=America/New_York:20261113T083000\nSUMMARY:Employment release\nEND:VEVENT\nEND:VCALENDAR"
    result = parse_ics(ics, "https://www.bls.gov/calendar.ics", NOW)
    assert result[0]["event_time"].endswith("+00:00") and result[0]["source_verified"]
    with pytest.raises(ValueError):
        parse_ics(ics.replace(";TZID=America/New_York", ""), "https://www.bls.gov/calendar.ics", NOW)


def test_local_ml_train_labels_purged_and_synthetic_model_blocked():
    data = sample_candles("MODEL_TEST", 220)
    model = train_walk_forward(data, "SYNTHETIC TEST FIXTURE", synthetic=True, min_train=60, test_size=25)
    for fold in model["evaluation"]["folds"]:
        assert timestamp(fold["last_training_outcome_available"]) < timestamp(fold["test_start"])
    assert infer_model(model, data, NOW)["status"] == "DEMO_MODEL_NOT_ALLOWED_FOR_LIVE"
    assert (
        journal_lessons(pd.DataFrame([dict(net_pnl=100, provenance="MANUAL_HYPOTHETICAL")] * 30))["status"]
        == "INSUFFICIENT_VERIFIED_RECORDS"
    )


def test_hourly_previous_completed_session_is_valid_before_first_hour_today():
    from timeframe_intelligence import expected_bar_end, frame_is_fresh

    early = "2026-11-13 09:40+05:30"
    expected = expected_bar_end(60, early, CAL)
    assert expected == timestamp("2026-11-12 15:15+05:30")
    result = multi_timeframe(intraday_history(), "BULLISH", early, CAL)
    assert result["frames"]["60"]["freshness"] == "FRESH" and result["all_four_aligned"]
    assert not frame_is_fresh(result["frames"]["60"], 60, "2026-11-13 10:16+05:30", CAL)


def test_futures_same_contract_oi_and_missing_session():
    from derivatives_intelligence import futures_context

    days = pd.bdate_range("2026-11-05", periods=6)

    class Broker:
        def historical_data(self, token, start, end, interval, oi=False):
            assert oi and interval == "day"
            return [
                dict(
                    date=d,
                    open=100 + i,
                    high=102 + i,
                    low=99 + i,
                    close=101 + i,
                    volume=1000,
                    oi=1000 + 100 * i,
                )
                for i, d in enumerate(days)
            ]

    master = [
        dict(
            exchange="NFO",
            name="TEST",
            instrument_type="FUT",
            expiry="2026-11-26",
            instrument_token=100,
            tradingsymbol="TEST26NOVFUT",
        )
    ]
    r = futures_context(Broker(), "TEST", NOW, master, CAL)
    assert r["positioning"] == "LONG_BUILDUP_PROXY" and r["oi_change5_pct"] == 50
    assert "identity" in r["note"]


def test_exchange_events_adapter_and_dayfirst_dates(tmp_path):
    from event_intelligence import fetch_corporate_events

    class Response:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class Source:
        def get(self, url, **kwargs):
            return (
                Response([dict(symbol="TEST", bm_date="14-11-2026", bm_purpose="Financial results")])
                if "board-meetings" in url
                else Response([dict(symbol="TEST", exDate="20-11-2026", subject="Dividend")])
            )

    windows, health = fetch_corporate_events(["TEST"], NOW, Source(), EventStore(tmp_path / "events.db"))
    assert health["status"] == "COMPLETE" and len(windows["next7"]) == 2
    assert windows["tomorrow"][0]["event_date"] == "2026-11-14"


def test_official_inline_financial_facts_and_manual_import_not_implicitly_verified(tmp_path):
    content = b"""<html><body><xbrli:context id="q"><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context><xbrli:unit id="u"><xbrli:measure>iso4217:INR</xbrli:measure></xbrli:unit><ix:nonFraction name="ind-as:RevenueFromOperations" contextRef="q" unitRef="u" scale="3">1,000</ix:nonFraction><ix:nonFraction name="ind-as:ProfitLossForPeriod" contextRef="q" unitRef="u" scale="3">200</ix:nonFraction></body></html>"""
    facts = parse_xbrl(
        content,
        "TEST",
        "2026-11-12 17:00+05:30",
        "https://www.nseindia.com/facts.xml",
        now=NOW,
        origin_verified=True,
    )
    assert facts[0]["revenue"] == 1000000 and facts[0]["net_profit"] == 200000 and facts[0]["source_verified"]
    store = EarningsStore(tmp_path / "a.db")
    manual = store.import_actuals([actual()], NOW)[0]
    assert manual["source_verified"] is False


def test_post_results_reaction_does_not_assume_good_results_mean_bullish_price():
    from earnings_intelligence import post_results_from_intraday

    candles = intraday_history()
    release = "2026-11-13 09:55+05:30"
    # A fall AFTER the public release, with valid OHLCV fixtures.
    after = candles.date >= timestamp("2026-11-13 10:00+05:30")
    candles.loc[after, ["open", "high", "low", "close"]] *= 0.8
    record = {**actual(published=release), "source_verified": True}
    result = post_results_from_intraday(
        record, {"yoy_revenue_growth_pct": 10, "yoy_net_profit_growth_pct": 20}, [], candles, NOW
    )
    assert (
        result["scenario"] == "POSITIVE_RESULTS_BEARISH_PRICE_REACTION" and result["direction"] == "BEARISH"
    )


def test_index_and_mismatched_direction_option_never_alert(tmp_path):
    state = valid_state("NIFTY")
    frame, _ = rank_opportunities(state, NOW, CAL)
    assert frame.empty
    row = eligible("TEST")
    row["option_evidence"]["option_type"] = "PE"
    assert emit_local_alerts([row], True, NOW, CAL, tmp_path) == 0


def test_full_model_replay_uses_next_actual_quote_and_rejects_future_evidence():
    from evaluation import replay_full_model

    state = valid_state()
    state["historical_universe_verified"] = True
    q = state["options"]["TEST"][0]
    quotes = pd.DataFrame(
        [
            {**q, "timestamp": "2026-11-13 10:31+05:30", "source": "Authorized fixture import"},
            {
                **q,
                "timestamp": "2026-11-13 10:36+05:30",
                "bid": 15,
                "ask": 15.1,
                "source": "Authorized fixture import",
            },
        ]
    )
    result = replay_full_model([{"as_of_utc": NOW, "state": state}], quotes, CAL)
    assert len(result["trades"]) == 1 and timestamp(result["trades"][0]["entry_time"]) > timestamp(NOW)
    bad = deepcopy(state)
    bad["options"]["TEST"][0]["quote_timestamp"] = "2026-11-13 10:31+05:30"
    with pytest.raises(ValueError, match="Future source"):
        replay_full_model([{"as_of_utc": NOW, "state": bad}], quotes, CAL)


def test_stale_or_closed_session_alerts_never_sent_late(tmp_path):
    class Never:
        def send(self, payload):
            raise AssertionError("Stale alert must not reach the network")

    emit_local_alerts([eligible("AAA")], True, NOW, CAL, tmp_path)
    assert deliver_pending(Never(), tmp_path, "2026-11-13 10:33+05:30", CAL) == []
    assert alert_records(tmp_path)[0]["status"] == "EXPIRED"


def test_local_workflow_lock_releases_and_blocks_overlap(tmp_path):
    from locking import local_lock

    path = tmp_path / "workflow.lock"
    with local_lock(path):
        with pytest.raises(ValueError, match="Another local research job"):
            with local_lock(path, timeout=0):
                raise AssertionError("Overlapping job entered")
    with local_lock(path, timeout=0):
        pass


def test_forward_capture_roundtrip_and_quotes_export(tmp_path, monkeypatch):
    import research_workflow as flow

    monkeypatch.setattr(flow, "BASE", tmp_path)
    state = valid_state()
    state["scan_metadata"] = {"universe_snapshot": [{"tradingsymbol": "TEST", "instrument_token": 123}]}
    saved = flow.capture_point_in_time(state, NOW)
    assert saved.exists()
    restored = flow.export_forward_snapshots(tmp_path / "data/forward_snapshots")
    assert restored[0]["state"]["historical_universe_verified"] is True
    assert restored[0]["state"]["analyses"] == state["analyses"]
    history = OptionHistory(tmp_path / "quotes.sqlite3")
    history.observe(state["options"]["TEST"][0], NOW)
    exported = history.export()
    assert len(exported) == 1 and exported.iloc[0].timestamp == timestamp(NOW).tz_convert("UTC").isoformat()


def test_complete_cycle_refreshes_quotes_after_slow_sources(tmp_path, monkeypatch):
    import research_service as service
    import research_workflow as flow

    monkeypatch.setattr(flow, "BASE", tmp_path)
    calls = []
    for module, names in (
        (
            flow,
            [
                "refresh_event_calendar",
                "refresh_environment",
                "refresh_earnings",
                "refresh_derivatives",
                "refresh_models",
                "refresh_quote_batch",
            ],
        ),
        (service, ["refresh_context", "refresh_filings", "refresh_confirmations"]),
    ):
        for name in names:

            def operation(state, name=name, **kwargs):
                calls.append(name)
                return state

            monkeypatch.setattr(module, name, operation)
    monkeypatch.setattr(service, "save_state", lambda state: None)
    monkeypatch.setattr(flow, "capture_point_in_time", lambda state: None)
    flow.complete_cycle({"mode": "LIVE_READ_ONLY", "analyses": []})
    assert calls[-1] == "refresh_quote_batch" and calls.index("refresh_environment") < calls.index(
        "refresh_event_calendar"
    )


def test_public_registry_rejects_secrets_in_urls():
    from source_registry import validate_source_config

    assert validate_source_config([{"kind": "macro_ics", "url": "https://www.bls.gov/calendar.ics"}])
    for url in [
        "https://user:password@example.org/secret.ics",
        "https://example.org/file?token=private",
        "http://example.org/file",
    ]:
        with pytest.raises(ValueError):
            validate_source_config([{"kind": "macro_ics", "url": url}])


def test_event_option_reaction_uses_actual_same_contract_and_no_future_quote(tmp_path):
    from derivatives_intelligence import option_event_reaction

    history = OptionHistory(tmp_path / "event_quotes.sqlite3")
    q = valid_state()["options"]["TEST"][0]
    before = "2026-11-13 10:28+05:30"
    history.observe({**q, "quote_timestamp": before}, before)
    history.observe({**q, "bid": 12, "ask": 12.1, "iv_pct": 24}, NOW)
    future = "2026-11-13 10:35+05:30"
    history.observe({**q, "bid": 90, "ask": 90.1, "quote_timestamp": future}, future)
    observed = option_event_reaction(history, "TEST", "2026-11-13 10:29+05:30", NOW)
    assert observed["status"] == "OBSERVED" and len(observed["contracts"]) == 1
    assert observed["contracts"][0]["mid_premium_change_pct"] == pytest.approx((12.05 / 10.05 - 1) * 100)
    assert observed["contracts"][0]["iv_change_points"] == -1


def test_weekly_relative_strength_acceleration_is_two_dated_windows():
    row = {"symbol": "TEST", "weekly_as_of": "2026-11-12", "return5_pct": 3.0, "return5_prior_pct": 1.0}
    market = [
        {"index": "NIFTY 50", "latest_date": "2026-11-12", "return_5d_pct": 1.0, "return_5d_prior_pct": 0.5}
    ]
    result = attach_relative_strength([row], market, [], {})[0]
    assert result["relative_strength_acceleration_pct"] == 1.5


def test_final_quote_batch_refreshes_cash_and_option_together(tmp_path, monkeypatch):
    import research_workflow as flow

    history = OptionHistory(tmp_path / "batch_quotes.sqlite3")
    monkeypatch.setattr(flow, "OptionHistory", lambda: history)
    q = valid_state()["options"]["TEST"][0]
    state = valid_state()
    state["options"]["TEST"][0]["option_instrument_token"] = 888
    state["analyses"][0]["realized_vol20_pct"] = 25

    class Broker:
        def quote(self, keys):
            assert set(keys) == {"NSE:TEST", "NFO:" + q["tradingsymbol"]}
            return {
                "NSE:TEST": {"last_price": 110.2, "timestamp": NOW},
                "NFO:" + q["tradingsymbol"]: {
                    "last_price": 10.05,
                    "timestamp": NOW,
                    "volume": 10000,
                    "oi": 10000,
                    "depth": {
                        "buy": [{"price": 10.0, "quantity": 1000}],
                        "sell": [{"price": 10.1, "quantity": 1000}],
                    },
                },
            }

    out = flow.refresh_quote_batch(state, Broker(), NOW)
    assert out["options"]["TEST"][0]["underlying_spot"] == 110.2
    assert out["options"]["TEST"][0]["underlying"] == "TEST"
    assert out["options"]["TEST"][0]["spot_timestamp"] is not None


def test_scheduler_uses_twelve_sections_and_time_guard(tmp_path, monkeypatch):
    import locking
    import scheduled_report as scheduler

    monkeypatch.setattr(locking, "BASE", tmp_path)
    monkeypatch.setattr(scheduler, "BASE", tmp_path)
    monkeypatch.setattr(
        scheduler, "timestamp", lambda value=None: timestamp(value or "2026-11-13 08:00+05:30")
    )
    monkeypatch.setattr(scheduler.Calendar, "load", lambda: CAL)
    monkeypatch.setattr(
        scheduler,
        "load_state",
        lambda: {"mode": "LIVE_READ_ONLY", "scan_session": "2026-11-13", "analyses": []},
    )
    monkeypatch.setattr(scheduler, "save_state", lambda state: None)
    calls = []
    for name in [
        "refresh_context",
        "refresh_relatives",
        "refresh_filings",
        "refresh_environment",
        "refresh_event_calendar",
        "refresh_earnings",
        "refresh_derivatives",
    ]:

        def operation(state, name=name, **kwargs):
            calls.append(name)
            return state

        monkeypatch.setattr(scheduler, name, operation)
    report = scheduler.run("premarket")
    assert len(report["sections"]) == 12
    assert calls.index("refresh_environment") < calls.index("refresh_event_calendar")
    assert list((tmp_path / "data/reports").glob("*premarket.json"))
    with pytest.raises(ValueError, match="Intraday report requires"):
        scheduler.run("intraday")
    with pytest.raises(ValueError, match="Unknown scheduled workflow"):
        scheduler.run("invalid")
