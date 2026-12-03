import json

import pytest

from activate_learning_week import activate_learning_week, PRIOR_404_FINGERPRINT
from paper_learning import policy, objective_status, EXPLORATORY
from paper_simulator import PaperLedger
from paper_trial import create_trial, tick, review
from test_complete_research import NOW, CAL
from test_learning_week import many_state, current_quotes


@pytest.mark.parametrize("filled,expected", [(0, "MINIMUM_MISSED"), (1, "MINIMUM_REACHED"),
                                             (2, "MINIMUM_REACHED"), (3, "TARGET_REACHED")])
def test_cutoff_distinguishes_minimum_and_preferred_target(filled, expected):
    assert objective_status(filled, True, True, False) == expected


def test_one_fill_meets_minimum_but_does_not_stop_the_next_qualified_entry(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    state = many_state(("A", "B"))
    state["timeframes"]["B"]["all_four_aligned"] = False
    pending = tick(state, now=NOW, calendar=CAL, directory=tmp_path, quotes=current_quotes(state, NOW))
    assert pending["daily_plan"]["filled_stocks"] == 0
    assert pending["daily_plan"]["minimum_met"] is False
    later = "2026-11-13 10:31+05:30"
    first = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=current_quotes(state, later))
    assert first["daily_plan"]["filled_stocks"] == 1
    assert first["daily_plan"]["minimum_met"] is True
    assert first["daily_plan"]["target_met"] is False
    assert first["daily_plan"]["objective_status"] == "MINIMUM_REACHED"
    state["timeframes"]["B"]["all_four_aligned"] = True
    for group in state["options"].values():
        for quote in group:
            quote.update(quote_timestamp=later, spot_timestamp=later)
    continued = tick(state, now=later, calendar=CAL, directory=tmp_path, quotes=current_quotes(state, later))
    assert any(p["underlying"] == "B" and p["status"] == "pending" for p in continued["positions"])
    filled = tick(state, now="2026-11-13 10:32+05:30", calendar=CAL, directory=tmp_path,
                  quotes=current_quotes(state, "2026-11-13 10:32+05:30"))
    assert filled["daily_plan"]["filled_stocks"] == 2
    end = review(tmp_path, "2026-11-13 16:00+05:30")
    assert end["daily_plan"]["objective_status"] == "MINIMUM_REACHED"
    assert end["week_learning"]["days"][0]["minimum_met"] is True
    assert not any("minimum" in q["question"].lower() and "missed" in q["question"].lower()
                   for q in end["learning_review"]["review_proposals"])


def test_404_upgrade_preserves_prior_exploratory_choice_and_ledger(tmp_path):
    cfg = create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    cfg.update(app_version="4.0.4", strategy_fingerprint=PRIOR_404_FINGERPRINT,
               paper_selection_policy=EXPLORATORY)
    cfg.pop("daily_minimum_trades")
    (tmp_path / "trial.json").write_text(json.dumps(cfg))
    original = PaperLedger(tmp_path / "paper.sqlite3").events()
    activate_learning_week(tmp_path, now=NOW)
    updated = json.loads((tmp_path / "trial.json").read_text())
    from version import VERSION
    assert updated["app_version"] == VERSION and updated["daily_minimum_trades"] == 1
    assert updated["daily_trade_target"] == 3 and updated["paper_selection_policy"] == EXPLORATORY
    assert updated["sessions"] == cfg["sessions"] and updated["costs"] == cfg["costs"]
    assert PaperLedger(tmp_path / "paper.sqlite3").events() == original
    assert activate_learning_week(tmp_path, now=NOW)["status"] == "LEARNING_POLICY_ALREADY_ACTIVE"


@pytest.mark.parametrize("minimum", [0, 2, True, "1"])
def test_invalid_minimum_configuration_is_not_silently_accepted(minimum):
    with pytest.raises(ValueError):
        policy({"daily_minimum_trades": minimum})
