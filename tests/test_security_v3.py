"""Repository-wide execution boundary checks, plus important data regressions."""

import ast
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from contracts import Calendar
from intraday_analysis import analyze_intraday
from options_intelligence import analyse_option_quotes
from sources import fetch_official_calendar


def test_application_contains_no_broker_order_calls():
    forbidden = {
        "place_order",
        "modify_order",
        "cancel_order",
        "exit_order",
        "place_gtt",
        "modify_gtt",
        "delete_gtt",
    }
    root = Path(__file__).resolve().parents[1]
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]
        assert not (set(calls) & forbidden), path.name


def test_option_expiry_timezone_always_ist_and_hard_spread_gate():
    contracts = pd.DataFrame(
        [dict(tradingsymbol="TESTCE", instrument_type="CE", strike=100, lot_size=250, instrument_token=123)]
    )

    class Quote:
        def quote(self, keys):
            return {
                keys[0]: dict(
                    last_price=10,
                    volume=1000,
                    oi=1000,
                    timestamp="2026-11-12 10:00+05:30",
                    depth=dict(buy=[dict(price=9, quantity=1000)], sell=[dict(price=11, quantity=1000)]),
                )
            }

    a = analyse_option_quotes(
        Quote(), contracts, 100, date(2026, 11, 26), now=pd.Timestamp("2026-11-12 04:30Z").to_pydatetime()
    )
    b = analyse_option_quotes(
        Quote(),
        contracts,
        100,
        date(2026, 11, 26),
        now=pd.Timestamp("2026-11-12 10:00+05:30").to_pydatetime(),
    )
    assert a.iloc[0].iv_pct == b.iloc[0].iv_pct
    assert a.iloc[0].assessment != "REVIEW" and "Spread" in a.iloc[0].validation_reasons


def test_calendar_source_schema_and_year_guard():
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"CM": [{"tradingDate": "26-Jan-2026"}]}

    class Session:
        def get(self, *a, **k):
            return Resp()

    raw = fetch_official_calendar(Session(), 2026)
    cal = Calendar.from_dict(raw)
    assert not cal.trading_day(date(2026, 1, 26))
    with pytest.raises(ValueError):
        fetch_official_calendar(Session(), 2025)


def test_prior_session_is_closed_before_next_open():
    from test_intraday_analysis import full_session

    result = analyze_intraday(full_session("2026-11-12"), now="2026-11-13 08:00+05:30")
    assert result["session_status"] == "SESSION_COMPLETE" and not result["is_latest_session_today"]
