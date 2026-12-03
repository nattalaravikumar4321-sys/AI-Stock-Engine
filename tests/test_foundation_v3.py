import logging
from datetime import date

import pandas as pd
import pytest

from contracts import (
    Calendar,
    InputError,
    ReadOnlyKite,
    RedactionFilter,
    completed_daily,
    safe_error,
    timestamp,
)
from readiness import check_readiness
from risk import size_option, validate_quote


@pytest.fixture
def cal():
    return Calendar(
        date(2026, 1, 1),
        date(2026, 12, 31),
        frozenset({date(2026, 11, 10)}),
        "https://www.nseindia.com/calendar",
    )


def test_completed_daily_excludes_open_session_and_future(cal):
    rows = pd.DataFrame({"date": ["2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"]})
    assert completed_daily(rows, "2026-11-12 10:00+05:30", cal).date.tolist() == ["2026-11-09", "2026-11-11"]
    assert completed_daily(rows, "2026-11-12 15:30+05:30", cal).date.tolist() == [
        "2026-11-09",
        "2026-11-11",
        "2026-11-12",
    ]


def test_ist_boundary_and_unverified_session_fail_closed(cal):
    assert cal.session_open("2026-11-12 04:00Z")
    assert not cal.session_open("2026-11-12 10:00Z")
    assert not cal.session_open("2026-11-10 10:00+05:30")
    assert not Calendar().session_open("2026-11-12 10:00+05:30")
    assert timestamp("2026-11-12 10:00").tzname() == "IST"


def test_readonly_denies_mutation_and_does_not_delegate():
    class Fake:
        def profile(self):
            return {"ok": True}

        def place_order(self):
            raise AssertionError("Broker method called")

    k = ReadOnlyKite(Fake())
    assert k.profile()["ok"]
    for method in ("place_order", "modify_order", "cancel_order", "orders", "positions", "trades"):
        with pytest.raises(AttributeError):
            getattr(k, method)


def test_secret_redaction_and_safe_errors():
    record = logging.LogRecord(
        "test", 20, "", 0, "api_secret=SECRET request_token=TOKEN&access_token=PRIVATE", (), None
    )
    RedactionFilter().filter(record)
    assert all(s not in record.msg for s in ("SECRET", "TOKEN", "PRIVATE"))
    assert "PRIVATE" not in safe_error(RuntimeError("PRIVATE"))
    assert safe_error(InputError("Insufficient paper cash")) == "Insufficient paper cash"


def test_retry_only_transient(monkeypatch):
    import contracts

    monkeypatch.setattr(contracts.clock, "sleep", lambda n: None)

    class Transient(Exception):
        code = 429

    class Fake:
        calls = 0

        def quote(self, *args):
            self.calls += 1
            if self.calls < 3:
                raise Transient()
            return {"ok": True}

    fake = Fake()
    assert ReadOnlyKite(fake).quote()["ok"]
    assert fake.calls == 3


def test_readiness_without_credentials(monkeypatch):
    import readiness

    monkeypatch.setattr(readiness, "get_kite", lambda: (_ for _ in ()).throw(RuntimeError("SECRET")))
    result = check_readiness(live=True)
    assert "BLOCKED" in set(result.status)
    assert "SECRET" not in result.to_string()


def test_affordability_uses_full_premium_fees_and_integer_lots():
    result = size_option(25, 250, 5000)
    assert result["lots"] == 0 and result["status"].startswith("NOT AFFORDABLE")
    result = size_option(10, 250, 10000, 3000, 8)
    assert result["lots"] == 1 and result["capital_required"] <= 3000
    assert result["worst_case_full_premium_loss"] == result["capital_required"]
    assert result["risk_at_stop"] > 500
    for args in [(10, 0, 10000), (float("nan"), 250, 10000), (10, 2.5, 10000)]:
        with pytest.raises(ValueError):
            size_option(*args)


def test_no_current_quote_from_future_or_missing_depth(cal):
    q = dict(
        bid=10,
        ask=10.1,
        bid_qty=1000,
        ask_qty=1000,
        volume=100,
        oi=1000,
        lot_size=250,
        expiry="2026-11-26",
        quote_timestamp="2026-11-12 10:00+05:30",
    )
    assert validate_quote(q, "2026-11-12 10:01+05:30", cal) == []
    assert validate_quote(q, "2026-11-12 09:59+05:30", cal)
    assert validate_quote({**q, "bid": 0}, "2026-11-12 10:01+05:30", cal)
    assert validate_quote({**q, "ask": 15}, "2026-11-12 10:01+05:30", cal)
    assert validate_quote({**q, "lot_size": None}, "2026-11-12 10:01+05:30", cal)
    assert validate_quote({**q, "expiry": "2026-11-11"}, "2026-11-12 10:01+05:30", cal)


def test_json_and_authorization_header_redaction():
    for raw in ['{"api_secret": "PRIVATE_KEY"}', "Authorization: Bearer PRIVATE_TOKEN"]:
        record = logging.LogRecord("test", 20, "", 0, raw, (), None)
        RedactionFilter().filter(record)
        assert "PRIVATE" not in record.msg


def test_candidate_revalidates_spot_timestamp_instead_of_cached_fresh_boolean(cal):
    from risk import validate_option_candidate

    q = dict(
        bid=10,
        ask=10.1,
        bid_qty=1000,
        ask_qty=1000,
        volume=100,
        oi=1000,
        lot_size=250,
        expiry="2026-11-26",
        quote_timestamp="2026-11-12 10:02+05:30",
        assessment="REVIEW",
        spot_fresh=True,
        spot_timestamp="2026-11-12 10:00+05:30",
    )
    assert validate_option_candidate(q, "2026-11-12 10:02+05:30", cal) == []
    assert any("spot" in s for s in validate_option_candidate(q, "2026-11-12 10:03+05:30", cal))


def test_required_market_dates_never_default_to_current_time(cal):
    from test_backtest_v3 import option_rows

    from backtest import import_option_history, prepare_bars
    from contracts import required_timestamp

    q = dict(
        bid=10,
        ask=10.1,
        bid_qty=1000,
        ask_qty=1000,
        volume=100,
        oi=1000,
        lot_size=250,
        quote_timestamp="2026-11-12 10:00+05:30",
    )
    for missing in (None, "", pd.NaT):
        with pytest.raises(ValueError):
            required_timestamp(missing)
        assert any(
            "expiry" in s.lower()
            for s in validate_quote({**q, "expiry": missing}, "2026-11-12 10:00+05:30", cal)
        )
    bars = pd.DataFrame([dict(date=None, open=100, high=101, low=99, close=100, volume=100)])
    with pytest.raises(ValueError):
        prepare_bars(bars)
    option_data = option_rows()
    option_data["expiry"] = None
    with pytest.raises(ValueError):
        import_option_history(option_data)


def test_telegram_token_url_and_json_redaction():
    record = logging.LogRecord(
        "test",
        20,
        "",
        0,
        'https://api.telegram.org/botPRIVATE_BOT_TOKEN/sendMessage {"TELEGRAM_BOT_TOKEN":"PRIVATE_OTHER_TOKEN"}',
        (),
        None,
    )
    RedactionFilter().filter(record)
    assert "PRIVATE_" not in record.msg
