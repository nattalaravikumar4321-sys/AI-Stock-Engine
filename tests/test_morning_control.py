from premarket_intelligence import morning_control_model


def stage(status, items=None):
    return {"status": status, "items": items or []}


def test_control_centre_uses_saved_status_and_never_invents_counts():
    run = {
        "stages": {
            "scan": stage("In progress"),
            "indices": stage("Completed"),
            "filings": stage("Pending"),
            "world": stage("Completed"),
            "events": stage("Pending"),
            "earnings": stage("Pending"),
            "plan": stage("Pending"),
            "contracts": stage("Pending"),
            "rank": stage("Pending"),
        }
    }
    model = morning_control_model(run)
    assert model["stocks_scanned"] is None
    assert model["potential_opportunities"] is None
    assert model["final_shortlist_status"] == "Pending"
    assert 0 < model["progress"] < 1


def test_control_centre_reports_real_scan_and_live_completion():
    scan_items = [
        {"title": "Eligible stock universe", "status": "Completed", "rows": [{"eligible": 218, "scanned": 218}]},
        {"title": "Five-session momentum and volume", "status": "Completed", "rows": [{}]},
        {"title": "Support, resistance, breakout and reversal", "status": "Completed", "rows": [{}]},
    ]
    run = {
        "shortlist": [{"symbol": "A"}, {"symbol": "B"}],
        "stages": {key: stage("Completed") for key in (
            "indices", "filings", "world", "events", "earnings", "plan", "contracts", "rank"
        )},
    }
    run["stages"]["scan"] = stage("Completed", scan_items)
    model = morning_control_model(run, live_available=True)
    assert model["stocks_scanned"] == 218
    assert model["strategy_checks_completed"] == 2
    assert model["potential_opportunities"] == 2
    assert model["final_shortlist_status"] == "Ready"


def test_missed_workflow_is_never_presented_as_pending_or_completed():
    run = {"stages": {key: stage("Missed") for key in (
        "scan", "indices", "filings", "world", "events", "earnings", "plan", "contracts", "rank"
    )}}
    model = morning_control_model(run)
    assert model["completed"] == 0
    assert model["final_shortlist_status"] == "Missed"
