import json
from datetime import date

import pytest

from autopilot import Supervisor, due_jobs
from autopilot_ui import status
from contracts import Calendar
from paper_trial import create_trial

CAL = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
SESSIONS = ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]


@pytest.mark.parametrize(
    "clock,expected",
    [
        ("07:45", ["readiness"]),
        ("08:45", ["readiness", "premarket"]),
        ("09:10", ["readiness", "premarket"]),
        ("09:25", ["paper", "readiness"]),
        ("09:36", ["paper", "readiness", "intraday"]),
        ("15:22", ["paper", "readiness", "intraday", "btst"]),
        ("16:10", ["review"]),
    ],
)
def test_catch_up_is_bounded_by_actual_windows(clock, expected):
    jobs = due_jobs("2026-11-16 " + clock + "+05:30", SESSIONS, CAL)
    assert [kind for _, kind in jobs] == expected


def test_holidays_unverified_days_and_trial_completion_do_not_start_new_research():
    assert not due_jobs("2026-11-16 09:40+05:30", SESSIONS, Calendar())
    assert not due_jobs("2026-11-21 09:40+05:30", SESSIONS, CAL)
    assert not due_jobs("2026-11-23 09:40+05:30", SESSIONS, CAL)
    assert [k for _, k in due_jobs("2026-11-23 09:40+05:30", SESSIONS, CAL, True)] == ["paper"]


def service(tmp_path):
    (tmp_path / "autopilot_settings.json").write_text(json.dumps({"enabled": True}))
    create_trial("2026-11-16", calendar=CAL, directory=tmp_path / "paper_trial", now="2026-11-16 07:30+05:30")
    return Supervisor(tmp_path, workers=False)


def test_login_gate_recovery_and_concurrent_research_quote_groups(tmp_path):
    s = service(tmp_path)
    submitted = []

    def submit(*args):
        submitted.append(args)

    s.step("2026-11-16 09:40+05:30", CAL, authenticate=lambda: False, submit=submit)
    assert not submitted and s.status["state"] == "ZERODHA_LOGIN_OR_CONNECTION_REQUIRED"
    s.step("2026-11-16 09:41+05:30", CAL, authenticate=lambda: True, submit=submit)
    assert len(submitted) == 2
    assert set(s.running) == {"paper", "research"}
    s.step("2026-11-16 09:42+05:30", CAL, authenticate=lambda: True, submit=submit)
    assert len(submitted) == 2
    assert s.status["baseline_matches"] is True


def test_claim_survives_restart_and_failed_job_has_cooldown(tmp_path):
    s = service(tmp_path)
    now = "2026-11-16 09:40+05:30"
    assert s.claim("completed", "intraday", now)
    assert s.claim("interrupted", "intraday", now)
    with s.db() as db:
        db.execute("UPDATE jobs SET status='SUCCESS' WHERE id='completed'")
    resumed = Supervisor(tmp_path, workers=False)
    assert not resumed.claim("completed", "intraday", "2026-11-16 10:00+05:30")
    assert not resumed.claim("interrupted", "intraday", "2026-11-16 09:40:30+05:30")
    assert resumed.claim("interrupted", "intraday", "2026-11-16 09:41+05:30")


def test_daily_review_works_without_broker_login(tmp_path):
    s = service(tmp_path)
    submitted = []

    def no_broker():
        raise AssertionError("Broker should not be contacted after close")

    s.step("2026-11-16 16:01+05:30", CAL, authenticate=no_broker, submit=lambda *args: submitted.append(args))
    assert len(submitted) == 1 and submitted[0][2] == "review"
    s.execute(submitted[0][1], "review")
    assert list((tmp_path / "paper_trial").glob("daily_review_*.zip"))
    assert s.status["last_review"]["net_pnl"] == 0


def test_status_never_calls_an_old_heartbeat_running(tmp_path):
    (tmp_path / "autopilot_status.json").write_text(
        json.dumps({"state": "RUNNING", "heartbeat_utc": "2026-11-16T03:30:00Z"})
    )
    assert status(tmp_path, "2026-11-16T03:30:30Z")["state"] == "RUNNING"
    assert status(tmp_path, "2026-11-16T03:33:00Z")["state"] == "STOPPED_OR_PC_ASLEEP"


def test_automatic_readiness_is_persisted_for_the_dashboard(tmp_path, monkeypatch):
    import pandas as pd

    import readiness

    s = service(tmp_path)
    monkeypatch.setattr(
        readiness, "check_readiness", lambda **kwargs: pd.DataFrame([{"check": "Profile", "status": "PASS"}])
    )
    assert s.claim("today:readiness", "readiness", "2026-11-16 08:00+05:30")
    s.execute("today:readiness", "readiness")
    saved = json.loads((tmp_path / "auto_readiness.json").read_text())
    assert saved["rows"][0]["status"] == "PASS"
    assert s.status["readiness_at"] == saved["at_utc"]


def test_failed_research_names_the_specific_stage(tmp_path, monkeypatch):
    supervisor = service(tmp_path)

    def failing_workflow(workflow, alerts, telegram, progress):
        progress("Final fresh stock and option quotes")
        raise ValueError("Invalid source data")

    monkeypatch.setattr("scheduled_report.run", failing_workflow)
    supervisor.execute("sample-intraday", "intraday")
    assert supervisor.status["last_error"]["job"] == "intraday"
    assert supervisor.status["last_error"]["note"].startswith("Final fresh stock and option quotes")
