import io
import json
import sqlite3
import zipfile
from copy import deepcopy

import pytest

from contracts import timestamp
from paper_learning import daily_plan, learning_review, save_learning_review, QUALIFIED, EXPLORATORY
from paper_simulator import PaperLedger
from paper_trial import create_trial, tick, review, export_review
from test_complete_research import CAL, NOW, valid_state


def many_state(names=("A", "B", "C", "D")):
    s = valid_state(names[0])
    for name in names[1:]:
        more = valid_state(name)
        s["analyses"] += more["analyses"]
        for field in ("sectors", "futures", "options", "timeframes", "intraday"):
            s[field].update(more[field])
    return s


def current_quotes(state, at, bid=10, ask=10.1):
    return {q["tradingsymbol"]: {**q, "quote_timestamp": at, "spot_timestamp": at, "bid": bid, "ask": ask}
            for group in state["options"].values() for q in group}


def test_three_qualified_fills_exits_and_learning_results_are_measured_not_fabricated(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = many_state()
    first = tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, NOW))
    assert first["daily_plan"]["filled_stocks"] == 0 and first["daily_plan"]["pending_stocks"] == 3
    later = "2026-11-13 10:31+05:30"
    filled = tick(s, now=later, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, later))
    assert filled["daily_plan"]["filled_stocks"] == 3
    assert filled["daily_plan"]["objective_status"] == "TARGET_REACHED"
    assert len(filled["positions"]) == 3 and all(p["paper_classification"] == "QUALIFIED" for p in filled["positions"])
    assert {p["underlying"] for p in filled["positions"]} == {"A", "B", "C"}
    exit_at = "2026-11-13 10:32+05:30"
    closed = tick(s, now=exit_at, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, exit_at, 7, 7.1))
    assert closed["account_to_date"]["sample_size"] == 3
    assert closed["week_learning"]["results_by_phase_and_admission"][0]["closed_trades"] == 3
    assert closed["week_learning"]["days"][1]["filled_stocks"] is None
    assert len(closed["learning_review"]["trade_observations"]) == 3
    assert all(p["fully_closed"] and p["net_realized_pnl"] < 0 for p in closed["learning_review"]["trade_observations"])
    again = tick(s, now=exit_at, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, exit_at))
    assert len(again["positions"]) == 3  # No fourth trade or re-entry after the daily objective.
    assert again["learning_review"]["rules_auto_changed"] is False
    with zipfile.ZipFile(io.BytesIO(export_review(tmp_path, exit_at))) as z:
        assert "learning_review.md" in z.namelist()
        assert json.loads(z.read("learning_review.json"))["daily_objective"]["filled_stocks"] == 3


def test_cancelled_entry_does_not_consume_one_of_three_fill_slots(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = many_state()
    tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, NOW))
    cancellation = "2026-11-13 10:33+05:30"
    cancelled = tick(s, now=cancellation, calendar=CAL, directory=tmp_path, quotes={})
    assert all(p["status"] == "cancelled" for p in cancelled["positions"])
    fresh = current_quotes(s, cancellation)
    for group in s["options"].values():
        for quote in group:
            quote.update(quote_timestamp=cancellation, spot_timestamp=cancellation)
    replacement = tick(s, now=cancellation, calendar=CAL, directory=tmp_path, quotes=fresh)
    assert any(p["underlying"] == "D" and p["status"] == "pending" for p in replacement["positions"])
    assert replacement["daily_plan"]["filled_stocks"] == 0


def test_strict_shortfall_is_explicit_and_no_unqualified_trade_is_invented(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = valid_state()
    s["timeframes"]["TEST"]["all_four_aligned"] = False
    out = tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, NOW))
    assert not out["positions"] and out["daily_plan"]["filled_stocks"] == 0
    eod = review(tmp_path, "2026-11-13 16:00+05:30")
    assert eod["daily_plan"]["objective_status"] == "MINIMUM_MISSED"
    assert eod["daily_plan"]["candidate_blockers"]
    assert eod["learning_review"]["review_proposals"]


def test_exploratory_mode_is_explicitly_labelled_and_still_rejects_stale_quotes(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    cfg = json.loads((tmp_path / "trial.json").read_text())
    cfg["paper_selection_policy"] = EXPLORATORY
    (tmp_path / "trial.json").write_text(json.dumps(cfg))
    s = valid_state()
    s["timeframes"]["TEST"]["all_four_aligned"] = False
    out = tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(s, NOW))
    assert out["positions"][0]["paper_classification"] == "EXPLORATORY"
    assert out["positions"][0]["signal_evidence"]["alert_eligible"] is False
    later = "2026-11-13 10:31+05:30"
    stale = tick(s, now=later, calendar=CAL, directory=tmp_path, quotes={})
    assert stale["positions"][0]["status"] == "pending" and stale["daily_plan"]["filled_stocks"] == 0


def test_learning_journal_is_idempotent_and_keeps_revisions(tmp_path):
    cfg = create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    result = review(tmp_path, NOW)["learning_review"]
    save_learning_review(tmp_path, result, NOW)
    save_learning_review(tmp_path, result, NOW)
    changed = deepcopy(result)
    changed["daily_objective"]["objective_status"] = "MINIMUM_MISSED"
    save_learning_review(tmp_path, changed, NOW)
    with sqlite3.connect(tmp_path / "learning_journal.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 2
    assert "Daily paper-trading learning review" in (tmp_path / "learning_20261113.md").read_text()


def test_research_rotation_checks_beyond_the_same_top_stock_list(monkeypatch):
    import research_service as svc
    from collection_plan import begin_collection, record_attempt
    import pandas as pd
    names = [f"STOCK{i}" for i in range(12)]
    state = {"mode": "LIVE_READ_ONLY", "analyses": [{"symbol": s, "candle_date": "2026-11-12"} for s in names]}
    monkeypatch.setattr(svc, "shortlist", lambda *args, **kwargs: (pd.DataFrame({"symbol": names}), {}))
    first = begin_collection(state, limit=4, now=NOW, force=True, rotating=True)
    for s in first:
        for source in ("futures", "options", "charts"):
            record_attempt(state, s, source, "COLLECTED", NOW)
    later = begin_collection(state, limit=4, now="2026-11-13 10:35+05:30", force=True, rotating=True)
    assert first[:2] == later[:2] == names[:2]
    assert set(later[2:]).isdisjoint(first[2:])


def test_daily_objective_has_three_readable_slots_without_json_or_code():
    from streamlit.testing.v1 import AppTest
    plan = {"filled_stocks": 3, "objective_status": "TARGET_REACHED", "policy": QUALIFIED,
            "slots": [{"slot": i + 1, "symbol": s, "contract": s + "CE", "filled": True,
                       "status": "OPEN", "paper_classification": "QUALIFIED", "entry_premium": 10,
                       "stop_premium": 8, "target_premium": 14} for i, s in enumerate(("A", "B", "C"))]}
    code = "import streamlit as st\nfrom user_ui import render_daily_objective\nrender_daily_objective(st, " + repr(plan) + ")"
    app = AppTest.from_string(code).run()
    assert not app.exception and not app.json and not app.code
    assert [h.value for h in app.subheader if h.value in ("A", "B", "C")] == ["A", "B", "C"]
