import io
import json
import zipfile
from datetime import date

import pytest
from test_complete_research import CAL, NOW, valid_state

from contracts import Calendar
from paper_simulator import PaperLedger
from paper_trial import create_trial, export_review, tick


def setup_trial(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    return tmp_path


def quotes(state, at=NOW, bid=10, ask=10.1, spot=110.2):
    q = state["options"]["TEST"][0]
    return {
        q["tradingsymbol"]: {
            **q,
            "quote_timestamp": at,
            "spot_timestamp": at,
            "bid": bid,
            "ask": ask,
            "underlying_spot": spot,
        }
    }


def test_trial_uses_five_verified_sessions_and_never_overwrites(tmp_path):
    holidays = Calendar(
        date(2026, 1, 1),
        date(2026, 12, 31),
        frozenset({date(2026, 11, 17)}),
        source="https://www.nseindia.com/calendar",
    )
    cfg = create_trial("2026-11-16", calendar=holidays, directory=tmp_path, now=NOW)
    assert cfg["sessions"] == ["2026-11-16", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23"]
    with pytest.raises(ValueError, match="preserved"):
        create_trial("2026-11-16", calendar=holidays, directory=tmp_path, now=NOW)
    with pytest.raises(ValueError, match="calendar"):
        create_trial("2026-11-16", calendar=Calendar(), directory=tmp_path / "unverified", now=NOW)


def test_entry_waits_next_quote_and_baseline_restart_dedup(tmp_path):
    setup_trial(tmp_path)
    state = valid_state()
    first = tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    assert first["positions"][0]["status"] == "pending"
    again = tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    assert len(again["positions"]) == 1 and again["positions"][0]["status"] == "pending"
    later = "2026-11-13 10:31+05:30"
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later))
    p = result["positions"][0]
    assert p["status"] == "open" and p["mode"] == "SIMULATED FROM LIVE QUOTES"
    assert p["stop"] == pytest.approx(p["price"] * 0.8)
    assert p["target"] == pytest.approx(p["price"] * 1.4)
    assert p["quantity"] == 250 and result["account_to_date"]["fees"] > 0
    assert len(PaperLedger(tmp_path / "paper.sqlite3").positions()) == 1


def test_pending_never_fills_stale_or_late_and_cannot_be_requeued(tmp_path):
    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    result = tick(state, now="2026-11-13 10:31+05:30", calendar=CAL, directory=tmp_path, quotes=quotes(state))
    assert result["positions"][0]["status"] == "pending"
    result = tick(state, now="2026-11-13 10:33+05:30", calendar=CAL, directory=tmp_path, quotes={})
    assert result["positions"][0]["status"] == "cancelled"
    assert result["account_to_date"]["turnover"] == 0


def test_stop_uses_next_observed_bid_and_daily_export_has_no_credentials(tmp_path):
    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    tick(
        state,
        now="2026-11-13 10:31+05:30",
        calendar=CAL,
        directory=tmp_path,
        quotes=quotes(state, "2026-11-13 10:31+05:30"),
    )
    later = "2026-11-13 10:32+05:30"
    result = tick(
        state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later, bid=7, ask=7.1)
    )
    assert result["positions"][0]["status"] == "closed"
    assert result["account_to_date"]["net_realized_pnl"] < 0
    assert PaperLedger(tmp_path / "paper.sqlite3").events()[-1]["payload"]["reason"] == "PREMIUM_STOP"
    assert result["real_money_ready"] is None
    with zipfile.ZipFile(io.BytesIO(export_review(tmp_path, later))) as archive:
        assert archive.testzip() is None
        assert "review.json" in archive.namelist() and "quote_observations.jsonl" in archive.namelist()
        assert not any(name in archive.namelist() for name in (".env", ".access_token"))
        assert json.loads(archive.read("review.json"))["closed_trade_sample"] == 1


def test_eod_without_exit_quote_stays_unresolved_then_exits_when_observed(tmp_path):
    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    tick(
        state,
        now="2026-11-13 10:31+05:30",
        calendar=CAL,
        directory=tmp_path,
        quotes=quotes(state, "2026-11-13 10:31+05:30"),
    )
    close = "2026-11-13 15:20+05:30"
    result = tick(state, now=close, calendar=CAL, directory=tmp_path, quotes={})
    assert result["unresolved_trade_ids"] and result["positions"][0]["status"] == "open"
    later = "2026-11-13 15:21+05:30"
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later))
    assert not result["unresolved_trade_ids"]
    assert PaperLedger(tmp_path / "paper.sqlite3").events()[-1]["payload"]["reason"] == "SESSION_FLATTEN"
    assert (
        tick(state, now="2026-11-13 16:00+05:30", calendar=CAL, directory=tmp_path, quotes={})["status"]
        == "WAIT_SESSION"
    )


def test_changed_strategy_blocks_entries_but_manages_existing_exits(tmp_path, monkeypatch):
    import paper_trial

    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    monkeypatch.setattr(paper_trial, "strategy_fingerprint", lambda: "CHANGED")
    later = "2026-11-13 10:31+05:30"
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later))
    assert result["positions"][0]["status"] == "cancelled" and result["baseline_matches"] is False


def test_live_quote_provenance_cannot_bypass_freshness(tmp_path):
    from test_paper_v3 import CONTRACT, quote

    ledger = PaperLedger(tmp_path / "paper.sqlite3")
    ident = ledger.create(CONTRACT, 1, mode="SIMULATED FROM LIVE QUOTES", at=NOW)
    with pytest.raises(ValueError, match="cannot bypass"):
        ledger.fill(ident, {"ask": 10}, NOW, CAL, True)
    with pytest.raises(ValueError, match="Stale"):
        ledger.fill(ident, quote(), NOW, CAL)


def test_gap_at_next_quote_invalidates_entry_without_fabricating_fill(tmp_path):
    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    later = "2026-11-13 10:31+05:30"
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later, spot=115))
    assert result["positions"][0]["status"] == "cancelled"
    assert result["account_to_date"]["turnover"] == 0


def test_pause_manages_existing_trade_without_new_entries(tmp_path):
    from paper_trial import pause_trial

    setup_trial(tmp_path)
    state = valid_state()
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(state))
    tick(
        state,
        now="2026-11-13 10:31+05:30",
        calendar=CAL,
        directory=tmp_path,
        quotes=quotes(state, "2026-11-13 10:31+05:30"),
    )
    pause_trial(tmp_path)
    later = "2026-11-13 10:32+05:30"
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=quotes(state, later))
    assert result["positions"][0]["status"] == "closed"
    assert not result["unresolved_trade_ids"]


def test_trial_cap_three_unique_stocks_across_restart(tmp_path):
    setup_trial(tmp_path)
    state = valid_state("A")
    for symbol in ("B", "C", "D"):
        more = valid_state(symbol)
        state["analyses"] += more["analyses"]
        for field in ("sectors", "futures", "options", "timeframes", "intraday"):
            state[field].update(more[field])
    all_quotes = {r["tradingsymbol"]: r for group in state["options"].values() for r in group}
    result = tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=all_quotes)
    assert len(result["positions"]) == 3
    result = tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=all_quotes)
    assert len(result["positions"]) == 3


def test_connection_failure_is_logged_for_daily_review_without_raw_secret(tmp_path, monkeypatch):
    import paper_trial

    setup_trial(tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("private_access_token_in_provider_error")

    monkeypatch.setattr(paper_trial, "fetch_trial_quotes", broken)
    result = tick(valid_state(), kite=object(), now=NOW, calendar=CAL, directory=tmp_path)
    assert result["status"] == "WAIT_DATA"
    assert "private_access_token" not in json.dumps(result)
    assert result["daily_data_failures"] == 1


def test_quote_collector_keeps_actual_bid_ask_and_source_timestamps():
    from paper_trial import fetch_trial_quotes

    q = valid_state()["options"]["TEST"][0]

    class Broker:
        def quote(self, keys):
            assert set(keys) == {"NSE:TEST", "NFO:" + q["tradingsymbol"]}
            return {
                "NSE:TEST": {"last_price": 110.2, "timestamp": NOW},
                "NFO:" + q["tradingsymbol"]: {
                    "last_price": 10.05,
                    "timestamp": NOW,
                    "oi": 5000,
                    "volume": 1000,
                    "depth": {
                        "buy": [{"price": 10, "quantity": 1000}],
                        "sell": [{"price": 10.1, "quantity": 1000}],
                    },
                },
            }

    result = fetch_trial_quotes(Broker(), [{**q, "option_instrument_token": 123}], NOW)
    observed = result[q["tradingsymbol"]]
    assert observed["bid"] == 10 and observed["ask"] == 10.1
    assert observed["spot_timestamp"] is not None and observed["quote_timestamp"] is not None
    assert observed["underlying"] == "TEST" and observed["option_instrument_token"] == 123


def test_mixed_filled_and_pending_positions_export_as_valid_json(tmp_path):
    setup_trial(tmp_path)
    state = valid_state("TEST")
    other = valid_state("OTHER")
    state["analyses"] += other["analyses"]
    for field in ("sectors", "futures", "options", "timeframes", "intraday"):
        state[field].update(other[field])
    initial = {r["tradingsymbol"]: r for group in state["options"].values() for r in group}
    tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=initial)
    later = "2026-11-13 10:31+05:30"
    partial = quotes(state, later)
    result = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=partial)
    assert {p["status"] for p in result["positions"]} == {"pending", "open"}
    json.dumps(result, allow_nan=False)
    with zipfile.ZipFile(io.BytesIO(export_review(tmp_path, later))) as archive:
        assert len(json.loads(archive.read("review.json"))["positions"]) == 2


def test_alert_optional_missing_numeric_fields_are_json_null(tmp_path):
    from test_complete_research import eligible

    from alerts import alert_records, emit_local_alerts

    candidate = eligible("TEST")
    candidate["optional_delivery_pct"] = float("nan")
    assert emit_local_alerts([candidate], True, NOW, CAL, tmp_path) == 1
    assert alert_records(tmp_path)[0]["payload"]["optional_delivery_pct"] is None
