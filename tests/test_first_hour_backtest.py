import pandas as pd
from test_first_hour_strategy import candles

from first_hour_backtest import replay_first_hour_strategy


def with_exit(direction="BULLISH", outcome="TARGET"):
    data = candles(direction)
    start = pd.Timestamp("2026-11-06 10:35", tz="Asia/Kolkata")
    rows = []
    for i, ts in enumerate(pd.date_range(start, periods=8, freq="5min")):
        if direction == "BULLISH":
            open_ = 101.9
            high, low, close = (103.2, 101.8, 103.0) if outcome == "TARGET" and i == 1 else (102.0, 101.8, 101.9)
            if outcome == "STOP" and i == 1:
                high, low, close = 102.0, 101.2, 101.3
        else:
            open_ = 98.1
            high, low, close = (98.2, 96.8, 97.0) if outcome == "TARGET" and i == 1 else (98.2, 98.0, 98.1)
            if outcome == "STOP" and i == 1:
                high, low, close = 98.8, 98.0, 98.7
        rows.append(dict(date=ts, open=open_, high=high, low=low, close=close, volume=1000))
    return pd.concat([data, pd.DataFrame(rows)], ignore_index=True)


def test_replay_enters_next_bar_and_records_target_after_costs():
    report = replay_first_hour_strategy(with_exit(), "TEST")
    assert report["metrics"]["trades"] == 1
    trade = report["trades"][0]
    assert trade["entry_time"].startswith("2026-11-06T10:35")
    assert trade["exit_reason"] == "TARGET"
    assert trade["net_r"] < trade["gross_r"]
    assert report["kind"] == "UNDERLYING_INTRADAY_SIGNAL_REPLAY_ONLY"


def test_replay_is_symmetric_and_stop_first():
    bullish = replay_first_hour_strategy(with_exit("BULLISH", "STOP"), "TEST")
    bearish = replay_first_hour_strategy(with_exit("BEARISH", "STOP"), "TEST")
    assert bullish["trades"][0]["exit_reason"] == "STOP"
    assert bearish["trades"][0]["exit_reason"] == "STOP"
    assert bullish["trades"][0]["net_r"] < 0
    assert bearish["trades"][0]["net_r"] < 0


def test_replay_does_not_force_a_trade():
    data = candles()
    data.loc[data.date.dt.date == pd.Timestamp("2026-11-06").date(), ["open", "high", "low", "close"]] = 100
    report = replay_first_hour_strategy(data, "TEST")
    assert report["metrics"]["trades"] == 0
    assert report["metrics"]["no_trade_sessions"] == 1
    assert report["sessions"][0]["status"] == "NO_TRADE"
