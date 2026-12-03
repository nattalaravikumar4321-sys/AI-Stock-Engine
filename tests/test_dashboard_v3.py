from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def ui(tmp_path, monkeypatch):
    import contracts
    import autopilot_ui
    import paper_simulator
    import research_service

    monkeypatch.setattr(contracts, "BASE", tmp_path)
    monkeypatch.setattr(autopilot_ui, "BASE", tmp_path)
    monkeypatch.setattr(research_service, "STATE", tmp_path / "research.json")
    monkeypatch.setattr(paper_simulator, "DEFAULT_DB", tmp_path / "paper.db")
    return AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "dashboard.py"), default_timeout=30
    ).run()


def open_advanced(ui, page):
    ui.sidebar.radio[0].set_value("Settings").run()
    next(r for r in ui.sidebar.radio if r.label == "Settings section").set_value("Technical tools").run()
    next(s for s in ui.sidebar.selectbox if s.label == "Technical tool").set_value(page).run()
    return ui


def test_all_navigation_pages_render_offline(ui):
    assert not ui.exception
    assert ui.sidebar.radio[0].options == ["Dashboard", "Paper Trading", "Settings"]
    for page in [
        "Pre-Market",
        "Live Scanner",
        "Top Three",
        "Option Contract & Risk",
        "Events & News",
        "Backtest",
        "Paper Trading",
        "Performance & Logs",
        "Weekly Momentum",
        "Corporate Calendar",
        "Earnings Research",
        "Market Environment",
        "Model & Journal Research",
        "Advanced Data Sources",
    ]:
        open_advanced(ui, page)
        assert not ui.exception, page
    for page in ("Dashboard", "Paper Trading", "Settings"):
        ui.sidebar.radio[0].set_value(page).run()
        assert not ui.exception, page


def test_scan_shortlist_and_mode_switch_never_mixes_demo(ui):
    open_advanced(ui, "Live Scanner")
    next(b for b in ui.button if b.label == "Run scan").click().run()
    assert not ui.exception
    open_advanced(ui, "Top Three")
    frames = [d.value for d in ui.dataframe if "decision" in d.value]
    assert len(frames) == 1
    frame = frames[0]
    assert len(frame) == 3 and (frame.decision == "WAIT").all()
    ui.sidebar.selectbox[0].set_value("LIVE_READ_ONLY").run()
    assert not ui.exception and not any("decision" in d.value for d in ui.dataframe)


def test_demo_backtest_runs_from_dashboard(ui):
    open_advanced(ui, "Backtest")
    next(c for c in ui.checkbox if c.label.startswith("Use fixed synthetic")).check().run()
    next(b for b in ui.button if b.label == "Run reproducible backtest").click().run()
    assert not ui.exception
    assert any("Saved input" in str(s.value) for s in ui.success)


def test_user_sets_initial_paper_capital_in_dashboard(ui):
    open_advanced(ui, "Paper Trading")
    next(n for n in ui.number_input if n.label == "Initial paper capital ₹").set_value(5000.0).run()
    next(b for b in ui.button if b.label == "Create paper account").click().run()
    assert not ui.exception
    from paper_simulator import PaperLedger

    assert PaperLedger().performance()["cash"] == 5000.0


def test_overview_quick_links_open_existing_workflows(ui):
    assert any("Morning trading dashboard" in str(h.value) for h in ui.header)
    ui.sidebar.radio[0].set_value("Settings").run()
    assert not ui.exception and ui.sidebar.radio[0].value == "Settings"
    ui.sidebar.radio[0].set_value("Paper Trading").run()
    assert not ui.exception and ui.sidebar.radio[0].value == "Paper Trading"


def test_closed_session_does_not_imply_missing_verified_calendar():
    from datetime import date

    from contracts import Calendar, timestamp
    from ui_theme import session_badge

    calendar = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
    label, _, _ = session_badge(calendar, timestamp("2026-11-15 18:00+05:30"))
    assert label == "Market closed"


def test_premium_objective_is_hypothetical_and_requires_stop_for_risk(ui):
    open_advanced(ui, "Option Contract & Risk")
    next(b for b in ui.button if b.label == "Calculate premium objective").click().run()
    assert not ui.exception
    assert any("not market quotes" in str(i.value) for i in ui.info)
    result = ui.dataframe[-1].value.set_index("Detail")["Value"]
    assert result["Required premium move (%)"] == "20"
    assert result["Break-even winning rate (%)"] == "Not available"
    assert not ui.json
    next(n for n in ui.number_input if n.key == "move_stop").set_value(40.0).run()
    next(b for b in ui.button if b.label == "Calculate premium objective").click().run()
    assert not ui.exception
    result = ui.dataframe[-1].value.set_index("Detail")["Value"]
    assert result["Stop premium reference"] == "40"


def test_option_workspace_does_not_reuse_another_stock_contract(ui):
    ui.session_state["options"] = [{"underlying": "INFY", "tradingsymbol": "OTHER"}]
    ui.sidebar.selectbox[0].set_value("LIVE_READ_ONLY").run()
    open_advanced(ui, "Option Contract & Risk")
    assert not ui.exception
    assert any("selected stock" in str(i.value) for i in ui.info)
    assert not any(s.label == "Contract for risk analysis" for s in ui.selectbox)


def test_dashboard_shows_live_automatic_job_status(ui, tmp_path, monkeypatch):
    import json

    import autopilot_ui
    from contracts import timestamp

    monkeypatch.setattr(autopilot_ui, "BASE", tmp_path)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data/autopilot_status.json").write_text(
        json.dumps(
            {
                "state": "RUNNING",
                "heartbeat_utc": timestamp().isoformat(),
                "research_stage": "Stock scan 16/218",
                "baseline_matches": True,
            }
        )
    )
    ui.run()
    assert not ui.exception
    assert any("Automatic paper trial" in e.label and "Running" in e.label for e in ui.expander)
    assert any("Stock scan 16/218" in str(m.value) for m in ui.markdown)
