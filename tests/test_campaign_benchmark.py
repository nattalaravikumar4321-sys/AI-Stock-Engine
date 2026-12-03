import json
from datetime import date

import pytest

from contracts import Calendar
from paper_campaign import campaign_sessions, renew_campaign, week_window
from paper_trial import create_trial, load_trial, review, tick
from paper_simulator import PaperLedger
from paper_learning import EXPLORATORY
from risk import Costs
from test_complete_research import CAL, NOW, valid_state
from test_paper_trial import quotes

CAL_HOLIDAY = Calendar(date(2026, 1, 1), date(2026, 12, 31), frozenset({date(2026, 11, 24)}), "https://www.nseindia.com/calendar")
FORWARD = "2026-11-23 09:00+05:30"


def test_calendar_refresh_uses_sourced_closures_preserves_later_additions_and_backup(tmp_path):
    from paper_campaign import refresh_campaign_calendar
    old = {"start": "2026-01-01", "end": "2026-12-31", "holidays": ["2026-11-25"],
           "source": "https://www.nseindia.com/calendar"}
    (tmp_path / "calendar.json").write_text(json.dumps(old))
    cal = refresh_campaign_calendar(tmp_path, FORWARD)
    assert not cal.trading_day(date(2026, 11, 24)) and not cal.trading_day(date(2026, 11, 25))
    saved = (tmp_path / "calendar.json").read_bytes()
    refresh_campaign_calendar(tmp_path, FORWARD)
    assert saved == (tmp_path / "calendar.json").read_bytes()
    assert len(list((tmp_path / "calendar_backups").glob("*.json"))) == 1


def test_renewal_honors_holidays_preserves_cash_pause_policy_and_every_event(tmp_path):
    cfg = create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    cfg.update(enabled=False, paper_selection_policy=EXPLORATORY)
    (tmp_path / "trial.json").write_text(json.dumps(cfg))
    ledger = PaperLedger(tmp_path / "paper.sqlite3")
    before = ledger.events()
    result = renew_campaign("2026-11-23", "2026-11-27", tmp_path, CAL_HOLIDAY, FORWARD)
    assert result["sessions"] == ["2026-11-23", "2026-11-25", "2026-11-26", "2026-11-27"]
    after = load_trial(tmp_path)
    assert after["trial_id"] == cfg["trial_id"] and after["phase_id"] != cfg["phase_id"]
    assert after["enabled"] is False and after["paper_selection_policy"] == EXPLORATORY
    assert after["campaign_history"][0]["sessions"] == cfg["sessions"]
    assert ledger.events()[:len(before)] == before
    assert ledger.performance()["cash"] == 100000
    assert renew_campaign("2026-11-23", "2026-11-27", tmp_path, CAL_HOLIDAY, FORWARD)["status"] == "CAMPAIGN_ALREADY_SCHEDULED"


def test_renewal_refuses_active_dates_pending_positions_and_unverified_calendars(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    with pytest.raises(ValueError, match="not ended"):
        renew_campaign("2026-11-16", "2026-11-20", tmp_path, CAL, NOW)
    s = valid_state()
    tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(s))
    before = (tmp_path / "trial.json").read_bytes()
    with pytest.raises(ValueError, match="pending"):
        renew_campaign("2026-11-23", "2026-11-27", tmp_path, CAL_HOLIDAY, FORWARD)
    assert (tmp_path / "trial.json").read_bytes() == before
    with pytest.raises(ValueError, match="calendar"):
        campaign_sessions("2026-11-23", "2026-11-27", Calendar(), FORWARD)
    with pytest.raises(ValueError, match="forward"):
        campaign_sessions("2026-11-20", "2026-11-27", CAL_HOLIDAY, FORWARD)
    assert week_window("2026-11-28 09:00+05:30") == (date(2026, 11, 30), date(2026, 12, 4))
    assert week_window("2026-11-23 21:00+05:30") == (date(2026, 11, 24), date(2026, 11, 27))
    assert campaign_sessions("2026-11-23", "2026-11-27", CAL_HOLIDAY, "2026-11-23 21:00+05:30") == ["2026-11-25", "2026-11-26", "2026-11-27"]


def test_cost_phase_is_append_only_prospective_and_preserves_historical_outcomes(tmp_path):
    from test_paper_v3 import CONTRACT, quote
    old = Costs(stt_sell_rate=.001)
    ledger = PaperLedger(tmp_path / "paper.sqlite3", costs=old)
    ident = ledger.create(CONTRACT, 2, at=NOW)
    ledger.fill(ident, {"ask": 10}, NOW, CAL, True)
    with pytest.raises(ValueError, match="positions"):
        ledger.change_costs(Costs(), "Prospective STT", FORWARD)
    ledger.close(ident, {"bid": 12}, 1, NOW, CAL, True)
    ledger.close(ident, {"bid": 13}, now=NOW, calendar=CAL, manual_hypothetical=True)
    before, metrics = ledger.events(), ledger.performance()
    stale_instance = PaperLedger(ledger.path)
    ledger.change_costs(Costs(), "Prospective STT", FORWARD)
    assert ledger.events()[:len(before)] == before
    assert ledger.performance() == metrics
    assert PaperLedger(ledger.path).costs.stt_sell_rate == .0015
    new_contract = {**CONTRACT, "expiry": "2026-12-29"}
    ident2 = stale_instance.create(new_contract, 1, at=FORWARD)
    stale_instance.fill(ident2, {"ask": 10}, FORWARD, CAL, True)
    stale_instance.close(ident2, {"bid": 12}, now=FORWARD, calendar=CAL, manual_hypothetical=True)
    last = stale_instance.events()[-1]["payload"]
    assert last["fee"] == Costs().fee(last["price"] * 250, "SELL")


def test_observation_is_visible_without_creating_a_fill_or_relaxing_a_gate(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = valid_state()
    s["timeframes"]["TEST"]["all_four_aligned"] = False
    result = tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(s))
    watch = result["daily_plan"]["observation_candidate"]
    assert watch["symbol"] == "TEST" and watch["tradable"] is False
    assert not result["positions"] and result["daily_plan"]["filled_stocks"] == 0
    assert not result["campaign_analysis"]["trade_journal"]


def test_bearish_put_can_fill_and_close_with_net_results_and_regime_recorded(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = valid_state()
    r = s["analyses"][0]
    r.update(trend="DOWN", return5_pct=-4, relative5_nifty_pct=-2, relative5_sector_pct=-2,
             breakdown5=True, breakout5=False, close=106, ema20=108, ema50=112)
    s["market"]["direction"] = s["sectors"]["TEST"]["direction"] = "BEARISH"
    s["regime"] = {"regime": "NORMAL"}
    s["futures"]["TEST"]["positioning"] = "SHORT_BUILDUP_PROXY"
    for frame in s["timeframes"]["TEST"]["frames"].values():
        frame.update(direction="BEARISH", close=103.8)
    s["timeframes"]["TEST"].update(direction="BEARISH")
    s["intraday"]["TEST"].update(direction="BEARISH", trigger_confirmed=True)
    q = s["options"]["TEST"][0]
    q.update(tradingsymbol="TEST26NOV100PE", option_type="PE", delta=-.55, underlying_spot=103.8)
    from test_learning_week import current_quotes
    first = tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, NOW))
    assert len(first["positions"]) == 1, first["daily_plan"]
    at = "2026-11-13 10:31+05:30"
    filled = tick(s, now=at, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, at))
    assert filled["daily_plan"]["filled_stocks"] == 1
    at = "2026-11-13 10:32+05:30"
    out = tick(s, now=at, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, at, 14.5, 14.6))
    report = out["campaign_analysis"]
    journal = report["trade_journal"][0]
    assert journal["option"] == "PUT" and journal["outcome_complete"]
    assert journal["gross_realized_pnl"] > journal["net_realized_pnl"] > 0
    assert any(r["group"] == "BEARISH" and r["dimension"] == "market_direction" for r in report["groups"])
    assert any(r["group"] == "NORMAL" and r["dimension"] == "regime" for r in report["groups"])
    assert any(r["group"] == "PE" for r in report["groups"])


def test_readable_benchmark_and_strategy_review_have_no_json_widgets():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("import streamlit as st\nfrom benchmark_ui import render_strategy_review\nrender_strategy_review(st)").run()
    assert not app.exception and not app.json and not app.code


def test_full_trial_report_renders_with_four_sessions_and_readable_comparisons(tmp_path):
    from streamlit.testing.v1 import AppTest
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    renew_campaign("2026-11-23", "2026-11-27", tmp_path, CAL_HOLIDAY, FORWARD)
    code = ("import streamlit as st\nfrom paper_trial import load_trial, review\n"
            "from user_ui import render_trial\n"
            f"render_trial(st, load_trial({str(tmp_path)!r}), review({str(tmp_path)!r}, {FORWARD!r}), {FORWARD!r})")
    app = AppTest.from_string(code).run()
    assert not app.exception and not app.json and not app.code
    assert any("4 trading sessions" in c.value for c in app.caption)


def test_comparisons_keep_phase_and_admission_separate_and_unknown_regime_unknown():
    from paper_benchmark import campaign_analysis
    base = {"status": "closed", "underlying": "TEST", "tradingsymbol": "TESTCE", "option_type": "CE",
            "strike": 100, "expiry": "2026-12-29", "quantity": 250, "remaining": 0,
            "entry_fee": 25, "exit_fees": 25, "price": 10, "signal_evidence": {}, "strategy_version": "4.0.6",
            "mode": "SIMULATED FROM LIVE QUOTES"}
    positions = [{**base, "trade_id": "a", "paper_classification": "QUALIFIED", "phase_id": "strict", "realized_pnl": 100},
                 {**base, "trade_id": "b", "paper_classification": "EXPLORATORY", "phase_id": "experiment", "realized_pnl": -50}]
    events = [{"trade_id": p["trade_id"], "kind": "FILLED", "at": FORWARD, "payload": {}} for p in positions]
    events += [{"trade_id": p["trade_id"], "kind": "CLOSED", "at": FORWARD, "payload": {"net_pnl": p["realized_pnl"], "price": 10}} for p in positions]
    result = campaign_analysis(positions, events, {"sessions": ["2026-11-23", "2026-11-25"]}, now=FORWARD)
    options = [r for r in result["groups"] if r["dimension"] == "option"]
    assert len(options) == 2 and {r["phase_id"] for r in options} == {"strict", "experiment"}
    assert {r["net_pnl"] for r in options} == {100, -50}
    assert all(r["group"] == "UNKNOWN" for r in result["groups"] if r["dimension"] == "regime")
    assert result["days"][1]["filled_stocks"] is None
    positions[0]["mode"] = "MANUAL HYPOTHETICAL"
    separate = campaign_analysis(positions, events, {"sessions": ["2026-11-23"]}, now=FORWARD)
    assert separate["excluded_non_live_paper_fills"] == 1
    assert separate["summary"]["closed_trades"] == 1 and separate["summary"]["net_pnl"] == -50
