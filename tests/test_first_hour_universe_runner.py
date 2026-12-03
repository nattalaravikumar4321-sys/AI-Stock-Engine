import json

import pandas as pd
from test_first_hour_backtest import with_exit

import run_first_hour_universe_backtest as runner


class Kite:
    def historical_data(self, token, start, end, interval):
        assert token == 1 and interval == "5minute"
        return with_exit().to_dict("records")


def test_universe_runner_writes_auditable_read_only_artifact(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "get_kite", lambda: Kite())
    monkeypatch.setattr(
        runner,
        "load_nse_fno_equity_universe",
        lambda kite, refresh: (
            pd.DataFrame([{"tradingsymbol": "TEST", "instrument_token": 1}]),
            "Test instrument master",
        ),
    )
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: None)
    destination, report = runner.run(days=30, output=tmp_path / "report.json")
    saved = json.loads(destination.read_text())
    assert saved == report
    assert report["aggregate"]["trades"] == 1
    assert report["decision"].startswith("DO_NOT_PROMOTE")
    assert "option" in " ".join(report["limitations"]).lower()
