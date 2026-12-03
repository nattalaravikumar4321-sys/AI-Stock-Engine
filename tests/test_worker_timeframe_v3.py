from threading import Event

import pandas as pd
import pytest

from intraday_analysis import analyze_intraday15
from scan_worker import ScanWorker


def test_worker_is_nonblocking_persisted_and_cancellable(tmp_path, monkeypatch):
    import scan_worker

    release = Event()
    entered = Event()

    def fake_scan(**kwargs):
        entered.set()
        release.wait(5)
        kwargs["progress"](1, 3, "TEST", 1, 0)

    monkeypatch.setattr(scan_worker, "run_scan", fake_scan)
    worker = ScanWorker(tmp_path / "job.json")
    worker.start(mode="LIVE_READ_ONLY")
    assert entered.wait(2) and worker.snapshot()["status"] == "RUNNING"
    worker.stop()
    release.set()
    assert worker.wait(5)["status"] == "CANCELLED"
    assert ScanWorker(tmp_path / "job.json").snapshot()["status"] == "CANCELLED"


def test_fifteen_minute_bars_require_exact_complete_components():
    from test_intraday_analysis import full_session

    bars = full_session("2026-11-12")
    a = analyze_intraday15(bars, "TEST", "2026-11-12 15:30+05:30")
    assert a["observed_bars"] == 25 and a["ema_ready"] and a["freshness"] == "FRESH"
    assert a["timestamp_utc"] == pd.Timestamp("2026-11-12 15:30+05:30").tz_convert("UTC").isoformat()
    b = analyze_intraday15(bars, "TEST", "2026-11-12 15:29+05:30")
    assert b["observed_bars"] == 24
    missing = bars.drop(index=1)
    c = analyze_intraday15(missing, "TEST", "2026-11-12 15:30+05:30")
    assert c["observed_bars"] == 24 and c["missing_bars_to_latest"] == 1
    with pytest.raises(ValueError):
        analyze_intraday15(bars.iloc[:2], "TEST", "2026-11-12 09:30+05:30")
