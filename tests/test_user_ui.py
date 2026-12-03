"""Display checks prevent missing records being presented as zero trades or profits."""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from user_ui import money, numeric, readable_frame, time_text, trial_summary, value_text, read_display_file, friendly_error, symbols_from_text, paper_entry_issues, PAGE_HELP

ROOT = Path(__file__).resolve().parents[1]


def config():
    return {"enabled": True, "sessions": [f"2026-11-{d}" for d in range(16, 21)],
            "virtual_capital": 1000000, "lots_per_trade": 1, "daily_unique_stock_cap": 3,
            "premium_stop_fraction": .2, "premium_target_fraction": .4,
            "entry_cutoff_ist": "15:10", "flatten_from_ist": "15:20"}


def report():
    return {"baseline_matches": True, "positions": [], "account_to_date": {"sample_size": 0, "hit_rate": None},
            "daily_observations": 207, "daily_quote_observations": 0, "daily_data_failures": 0,
            "daily_exit_count": 0, "daily_closed_net_pnl": 0}


def test_zero_completed_trades_does_not_imply_no_open_positions():
    data = report()
    data["positions"] = [{"status": "open", "remaining": 100}, {"status": "pending"}]
    view = trial_summary(config(), data, "2026-11-16")
    assert view["closed_count"] == 0 and view["open_count"] == 1 and view["pending_count"] == 1
    assert view["checks"] == 207 and view["quotes"] == 0


def test_missing_invalid_counts_and_dates_never_turn_into_zero_or_verified():
    cfg, data = config(), report()
    cfg["sessions"] = ["2026-11-16"] * 5
    data.update(positions=None, baseline_matches="true", daily_data_failures=-1, daily_closed_net_pnl=float("nan"))
    data["account_to_date"] = {"sample_size": True}
    view = trial_summary(cfg, data, "2026-11-16")
    assert view["sessions"] == [] and view["baseline"] is None
    assert all(view[k] is None for k in ("open_count", "closed_count", "failures", "today_pnl"))
    assert len(view["issues"]) >= 3
    assert money(None) == money(float("inf")) == "Not available"


def test_human_values_keep_ist_zero_and_missing_distinct():
    assert time_text("2026-11-16T07:54:00Z") == "16 Nov 2026 · 01:24 PM IST"
    assert time_text("not-a-time") == "Not available"
    assert money(0) == "₹0.00" and money(-10) == "−₹10.00"
    assert value_text(False) == "No" and value_text(None) == "Not available"
    text = readable_frame([{"evidence": {"source_ready": True, "reason": None}}]).iloc[0].evidence
    assert "Source ready: Yes" in text and "Not available" in text and "{" not in text


def test_inconsistent_account_counts_are_flagged_instead_of_published():
    data = report()
    data["account_to_date"].update(open_positions=2, sample_size=3)
    view = trial_summary(config(), data, "2026-11-16")
    assert view["open_count"] is None and view["closed_count"] is None
    assert len(view["issues"]) == 2


def test_corrupt_automation_status_has_an_actionable_empty_state(tmp_path):
    from autopilot_ui import status
    path = tmp_path / "autopilot_status.json"
    path.write_text("{broken")
    assert status(tmp_path)["state"] == "STATUS_UNAVAILABLE"
    path.write_text(json.dumps({"state": "RUNNING", "heartbeat_utc": "bad"}))
    assert status(tmp_path)["state"] == "STATUS_UNAVAILABLE"


def test_non_windows_dashboard_never_attempts_to_spawn_worker(tmp_path, monkeypatch):
    import autopilot_ui
    monkeypatch.setattr(autopilot_ui.os, "name", "posix")
    monkeypatch.setattr(autopilot_ui.subprocess, "Popen", lambda *a, **k: pytest.fail("worker spawned"))
    assert autopilot_ui.ensure_worker(tmp_path) is False


@pytest.fixture
def app(tmp_path, monkeypatch):
    import contracts
    import paper_simulator
    import research_service
    import autopilot_ui
    monkeypatch.setattr(contracts, "BASE", tmp_path)
    monkeypatch.setattr(autopilot_ui, "BASE", tmp_path)
    monkeypatch.setattr(research_service, "STATE", tmp_path / "research.json")
    monkeypatch.setattr(paper_simulator, "DEFAULT_DB", tmp_path / "paper.db")
    return AppTest.from_file(str(ROOT / "dashboard.py"), default_timeout=30)


def open_advanced(app, page):
    app.sidebar.radio[0].set_value("Settings").run()
    next(r for r in app.sidebar.radio if r.label == "Settings section").set_value("Technical tools").run()
    next(s for s in app.sidebar.selectbox if s.label == "Technical tool").set_value(page).run()
    return app


def test_trial_page_cards_and_pause_confirmation_without_json(app, monkeypatch):
    import paper_trial
    monkeypatch.setattr(paper_trial, "load_trial", config)
    monkeypatch.setattr(paper_trial, "review", report)
    monkeypatch.setattr(paper_trial, "export_review", lambda: b"test-support-export")
    app.run()
    app.sidebar.radio[0].set_value("Paper Trading").run()
    assert not app.exception and not app.json and not app.code
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Checks recorded"] == "207" and metrics["Completed trades"] == "0"
    assert metrics["Today's realized P&L"] == "₹0.00"
    assert any("No completed paper trades" in i.value for i in app.info)
    assert next(b for b in app.button if b.label == "Pause new paper entries").disabled


def test_live_default_only_when_existing_automation_is_enabled(app, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/autopilot_settings.json").write_text(json.dumps({"enabled": True}))
    app.run()
    assert not app.exception and app.sidebar.selectbox[0].value == "LIVE_READ_ONLY"
    app.sidebar.selectbox[0].set_value("OFFLINE_DEMO").run()
    assert app.sidebar.selectbox[0].value == "OFFLINE_DEMO"


def test_core_workspaces_do_not_render_raw_json_or_code(app):
    app.run()
    for page in ("Overview / Readiness", "Pre-Market", "Live Scanner", "Option Contract & Risk", "Market Environment", "Settings & Alerts"):
        if page == "Settings & Alerts":
            app.sidebar.radio[0].set_value("Settings").run()
        else:
            open_advanced(app, page)
        assert not app.exception, page
        assert not app.json and not app.code, page


def test_all_workspaces_have_help_and_render_without_code(app):
    app.run()
    for page in PAGE_HELP:
        if page in ("Paper Trial & Daily Review", "Settings & Alerts"):
            continue
        open_advanced(app, page)
        assert not app.exception, page
        assert not app.json and not app.code, page
        assert any(e.label == "How to use this page" for e in app.expander), page


def test_results_default_to_the_automatic_trial_not_the_manual_ledger(app, monkeypatch):
    import paper_trial
    monkeypatch.setattr(paper_trial, "load_trial", config)
    monkeypatch.setattr(paper_trial, "review", report)
    monkeypatch.setattr(paper_trial, "export_review", lambda: b"support-export")
    app.run()
    open_advanced(app, "Performance & Logs")
    assert not app.exception
    assert next(r for r in app.radio if r.label == "Results account").value == "Automatic paper trial"
    assert {m.label: m.value for m in app.metric}["Checks recorded"] == "207"
    assert not any(b.label == "Create paper account" for b in app.button)
    next(r for r in app.radio if r.label == "Results account").set_value("Manual practice account").run()
    assert any("No manual practice account" in i.value for i in app.info)


def test_bad_settings_are_reported_and_not_replaced(app, tmp_path):
    path = tmp_path / "data/notification_settings.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{broken")
    app.run()
    app.sidebar.radio[0].set_value("Settings").run()
    assert not app.exception
    assert next(b for b in app.button if b.label == "Save notification preferences").disabled
    assert path.read_text() == "{broken"


def test_bad_research_file_keeps_trial_page_accessible_and_blocks_rewrites(app, tmp_path):
    path = tmp_path / "research.json"
    path.write_text("{broken")
    app.run()
    assert not app.exception
    open_advanced(app, "Live Scanner")
    assert not app.exception and not any(b.label == "Run scan" for b in app.button)
    app.sidebar.radio[0].set_value("Paper Trading").run()
    assert not app.exception
    assert path.read_text() == "{broken"


def test_bad_calendar_has_no_traceback_or_false_readiness(app, tmp_path):
    path = tmp_path / "data/calendar.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{broken")
    app.run()
    assert not app.exception
    assert any("calendar could not be verified" in w.value for w in app.warning)
    assert path.read_text() == "{broken"


def test_form_validation_checks_symbols_funds_and_stops_before_creating_records():
    from contracts import InputError
    from risk import Costs
    costs = Costs()
    assert symbols_from_text("m&m, reliance, M&M") == ["M&M", "RELIANCE"]
    with pytest.raises(InputError):
        symbols_from_text("RELIANCE; invalid")
    assert paper_entry_issues("PNB", "test-contract", 50, 100, 1, 100, costs)
    assert paper_entry_issues("PNB", "test-contract", 50, 100, 1, 10000, costs, 60, 40)
    assert not paper_entry_issues("PNB", "test-contract", 50, 100, 1, 10000, costs, 40, 70)
    assert "SENSITIVE" not in friendly_error(RuntimeError("SENSITIVE"))
