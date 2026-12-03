import json

import pytest

from activate_learning_week import activate_learning_week, check_activation, OLD_FINGERPRINT
from paper_simulator import PaperLedger
from paper_trial import create_trial, tick
from test_complete_research import NOW, CAL, valid_state
from test_paper_trial import quotes


def old_trial(path):
    config = create_trial("2026-11-13", 100000, CAL, path, NOW)
    config.update(app_version="4.0.3", strategy_fingerprint=OLD_FINGERPRINT)
    (path / "trial.json").write_text(json.dumps(config))
    return config


def test_activation_preserves_dates_paused_state_balance_and_every_ledger_event(tmp_path):
    config = old_trial(tmp_path)
    config["enabled"] = False
    (tmp_path / "trial.json").write_text(json.dumps(config))
    before = PaperLedger(tmp_path / "paper.sqlite3").events()
    result = activate_learning_week(tmp_path, now=NOW)
    updated = json.loads((tmp_path / "trial.json").read_text())
    assert result["status"] == "LEARNING_PHASE_ACTIVATED"
    for key in ("sessions", "virtual_capital", "costs", "enabled", "weights", "premium_stop_fraction", "premium_target_fraction"):
        assert updated[key] == config[key]
    assert updated["daily_trade_target"] == 3 and updated["paper_selection_policy"] == "QUALIFIED_ONLY"
    assert updated["daily_minimum_trades"] == 1
    assert updated["research_candidate_budget"] == 20 and updated["rotate_research_candidates"] is True
    assert PaperLedger(tmp_path / "paper.sqlite3").events() == before
    assert list((tmp_path / "baseline_history").glob("before_learning_phase_*.json"))
    assert activate_learning_week(tmp_path, now=NOW)["status"] == "LEARNING_POLICY_ALREADY_ACTIVE"


def test_activation_refuses_unknown_baseline_and_pending_positions_without_mutation(tmp_path):
    create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    s = valid_state()
    tick(s, now=NOW, calendar=CAL, directory=tmp_path, quotes=quotes(s))
    before = (tmp_path / "trial.json").read_bytes()
    with pytest.raises(ValueError, match="Open or pending"):
        activate_learning_week(tmp_path, now=NOW)
    assert (tmp_path / "trial.json").read_bytes() == before
    config = json.loads(before)
    config["strategy_fingerprint"] = "UNKNOWN"
    (tmp_path / "trial.json").write_text(json.dumps(config))
    with pytest.raises(ValueError, match="recognized"):
        check_activation(tmp_path)


def test_empty_ledger_is_not_silently_reinitialized_during_preflight(tmp_path):
    old_trial(tmp_path)
    ledger = tmp_path / "paper.sqlite3"
    ledger.write_bytes(b"")
    with pytest.raises(ValueError, match="could not be verified"):
        check_activation(tmp_path)
    assert ledger.stat().st_size == 0


def test_407_trial_with_current_strategy_can_migrate_without_reset(tmp_path):
    config = create_trial("2026-11-13", 100000, CAL, tmp_path, NOW)
    config["app_version"] = "4.0.7"
    (tmp_path / "trial.json").write_text(json.dumps(config))
    before = PaperLedger(tmp_path / "paper.sqlite3").events()
    result = activate_learning_week(tmp_path, now=NOW)
    updated = json.loads((tmp_path / "trial.json").read_text())
    assert result["status"] == "LEARNING_PHASE_ACTIVATED"
    assert updated["app_version"] == "4.0.8"
    assert PaperLedger(tmp_path / "paper.sqlite3").events() == before
