import json
from datetime import date, datetime

import pandas as pd
import pytest
from kiteconnect import KiteConnect

from contracts import Calendar, InputError, ReadOnlyKite
from market_intelligence import fetch_memberships
from paper_trial import create_trial
from upgrade_empty_trial_baseline import OLD_FINGERPRINT, upgrade_empty_trial


@pytest.mark.parametrize("kwargs", [False, True])
def test_actual_sdk_sends_supported_history_wire_dates_for_pandas_and_utc(kwargs, monkeypatch):
    import contracts

    monkeypatch.setattr(contracts.clock, "sleep", lambda n: None)
    sdk = KiteConnect(api_key="fixture-no-network")
    captured = []
    sdk._get = lambda route, **request: captured.append(request) or {"candles": []}
    broker = ReadOnlyKite(sdk)
    start = pd.Timestamp("2026-10-17 03:48:09.123456Z")
    end = pd.Timestamp("2026-11-16 09:18:09.654321+05:30")
    if kwargs:
        broker.historical_data(1, from_date=start, to_date=end, interval="day", oi=True)
    else:
        broker.historical_data(1, start, end, "5minute")
    params = captured[0]["params"]
    assert params["from"] == "2026-10-17 09:18:09"
    assert params["to"] == "2026-11-16 09:18:09"
    assert params["oi"] == int(kwargs)
    assert params["continuous"] == 0
    broker.historical_data(1, datetime(2026, 11, 13, 9, 15), "2026-11-13 10:00:00", "day")
    assert captured[-1]["params"]["to"] == "2026-11-13 10:00:00"
    assert not hasattr(broker, "place_order")
    with pytest.raises(InputError):
        broker.historical_data(1, None, end, "day")
    assert len(captured) == 2


def test_official_csv_memberships_fallback_priority_cache_and_html_rejection(tmp_path):
    class Response:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

    class Client:
        calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            if "archives.nseindia.com" in url:
                return Response("<html>unavailable</html>")
            symbol = "BANKINDIA" if "banklist" in url else "ALKEM" if "pharmalist" in url else "TEST"
            return Response(
                "Company Name,Industry,Symbol,Series,ISIN Code\nCompany,Sector," + symbol + ",EQ,ID\n"
            )

    c = Client()
    path = tmp_path / "membership.csv"
    frame, meta = fetch_memberships(c, path, "2026-11-16 09:45+05:30")
    assert meta["status"] == "COMPLETE"
    assert frame.set_index("symbol").loc["BANKINDIA", "sector"] == "PSU Bank"
    assert frame.set_index("symbol").loc["ALKEM", "sector"] == "Pharma"
    assert frame.source.str.startswith("https://www.niftyindices.com/").all()
    before = len(c.calls)
    cached, _ = fetch_memberships(c, path, "2026-11-16 10:00+05:30")
    assert len(c.calls) == before and len(cached) == len(frame)


def test_unavailable_memberships_keep_schema_and_do_not_invent_mapping(tmp_path):
    class Client:
        def get(self, *args, **kwargs):
            raise RuntimeError("not available")

    frame, meta = fetch_memberships(Client(), tmp_path / "absent.csv", "2026-11-16 10:00+05:30")
    assert frame.empty and {"symbol", "sector"}.issubset(frame.columns)
    assert meta["status"] == "UNAVAILABLE" and len(meta["failures"]) == 12
    assert not (tmp_path / "absent.csv").exists()


def old_trial(path):
    cal = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
    config = create_trial("2026-11-16", calendar=cal, directory=path, now="2026-11-16 08:00+05:30")
    config.update(app_version="4.0.2", strategy_fingerprint=OLD_FINGERPRINT, enabled=False)
    (path / "trial.json").write_text(json.dumps(config))
    return config


def test_empty_trial_repair_is_audited_idempotent_and_retains_rules_and_pause(tmp_path):
    config = old_trial(tmp_path)
    ledger = (tmp_path / "paper.sqlite3").read_bytes()
    result = upgrade_empty_trial(tmp_path, "2026-11-16 10:00+05:30")
    assert result["status"] == "EMPTY_TRIAL_BASELINE_UPDATED"
    updated = json.loads((tmp_path / "trial.json").read_text())
    for key in config:
        if key not in ("app_version", "strategy_fingerprint"):
            assert updated[key] == config[key]
    backups = list((tmp_path / "baseline_history").glob("*.json"))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == config
    assert (tmp_path / "paper.sqlite3").read_bytes() == ledger
    assert upgrade_empty_trial(tmp_path)["status"] == "BASELINE_ALREADY_CURRENT"


def test_trade_history_or_unknown_baseline_is_never_rebased(tmp_path):
    from paper_simulator import PaperLedger

    config = old_trial(tmp_path)
    ledger = PaperLedger(tmp_path / "paper.sqlite3")
    with ledger.connection() as db:
        ledger.append(db, "SAVED_TRADE", "CREATED", {"note": "existing trade evidence"})
    before = (tmp_path / "trial.json").read_bytes()
    with pytest.raises(InputError, match="trade events"):
        upgrade_empty_trial(tmp_path)
    assert (tmp_path / "trial.json").read_bytes() == before
    config["strategy_fingerprint"] = "UNKNOWN"
    (tmp_path / "trial.json").write_text(json.dumps(config))
    with pytest.raises(InputError, match="Unknown prior"):
        upgrade_empty_trial(tmp_path)
