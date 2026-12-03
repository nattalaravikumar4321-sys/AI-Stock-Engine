from datetime import date

from contracts import Calendar
from strategy_governance import active_shortlist_status, paper_risk_budget


CAL = Calendar(
    date(2026, 1, 1),
    date(2026, 12, 31),
    frozenset(),
    source="https://www.nseindia.com/calendar",
)


def test_sunday_never_reuses_friday_shortlist():
    result = active_shortlist_status(
        {"scan_session": "2026-11-27"}, "2026-11-29 10:00+05:30", CAL
    )
    assert result["active_shortlist"] is False
    assert result["shortlist_status"] == "NON_TRADING_DAY"


def test_next_session_requires_fresh_scan_and_closes_after_market():
    stale = active_shortlist_status(
        {"scan_session": "2026-11-27"}, "2026-11-30 08:45+05:30", CAL
    )
    current = active_shortlist_status(
        {"scan_session": "2026-11-30"}, "2026-11-30 08:45+05:30", CAL
    )
    closed = active_shortlist_status(
        {"scan_session": "2026-11-30"}, "2026-11-30 15:31+05:30", CAL
    )
    assert stale["shortlist_status"] == "AWAITING_TODAYS_SCAN"
    assert current["active_shortlist"] is True
    assert closed["shortlist_status"] == "SESSION_CLOSED"


def test_paper_risk_budget_is_bounded():
    assert paper_risk_budget(100_000) == 1_000
