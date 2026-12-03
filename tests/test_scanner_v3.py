import json

import pandas as pd
import pytest

from engine import analyze, sample_candles, scan


def test_scan_checkpoint_resume_and_auth_validation(tmp_path, monkeypatch):
    import engine

    calls = []

    class Fake:
        def profile(self):
            return {"ok": True}

    monkeypatch.setattr(engine, "get_kite", lambda: Fake())
    monkeypatch.setattr(
        engine,
        "load_nse_fno_equity_universe",
        lambda *a, **k: (
            pd.DataFrame(
                [
                    {"tradingsymbol": s, "name": s, "instrument_token": i}
                    for i, s in enumerate(["ABC", "DEF"], 1)
                ]
            ),
            "fixture",
        ),
    )

    def history(k, token):
        calls.append(token)
        return sample_candles(str(token))

    monkeypatch.setattr(engine, "load_historical", history)
    monkeypatch.setattr(engine.time, "sleep", lambda n: None)
    path = tmp_path / "checkpoint.json"
    first, _, meta = scan("zerodha", max_symbols=2, fno_only=True, checkpoint_path=path)
    second, _, _ = scan("zerodha", max_symbols=2, fno_only=True, checkpoint_path=path, resume=True)
    assert calls == [1, 2] and len(first) == len(second) == 2
    state = json.loads(path.read_text())
    state["signature"]["session"] = "2000-01-01"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="another session"):
        scan("zerodha", max_symbols=2, fno_only=True, checkpoint_path=path, resume=True)


def test_indicator_zero_volume_and_infinite_ohlc_rejected():
    data = sample_candles("ABC")
    data["volume"] = 0
    with pytest.raises(ValueError, match="Zero-volume"):
        analyze("ABC", data)
    data = sample_candles("ABC")
    data.loc[len(data) - 1, "close"] = float("inf")
    with pytest.raises(ValueError, match="Non-finite"):
        analyze("ABC", data)
