import pandas as pd

from first_hour_strategy import evaluate_first_hour_pullback, floor_pivots


def candles(direction="BULLISH"):
    rows = []
    for i, ts in enumerate(pd.date_range("2026-11-05 09:15", periods=75, freq="5min", tz="Asia/Kolkata")):
        rows.append(dict(date=ts, open=100, high=101, low=99, close=100, volume=1000))
    # Previous H/L/C = 101/99/100 -> P=100, R1=101, S1=99, R2=102, S2=98.
    first = [100, 100.2, 100.4, 100.6, 100.8, 101.0, 101.2, 101.4, 101.6, 101.8, 102.0, 102.2]
    if direction == "BEARISH":
        first = [200 - value for value in first]
    for i, ts in enumerate(pd.date_range("2026-11-06 09:15", periods=12, freq="5min", tz="Asia/Kolkata")):
        close = first[i]
        open_ = first[i - 1] if i else 100
        rows.append(dict(date=ts, open=open_, high=max(open_, close) + .05, low=min(open_, close) - .05, close=close, volume=1000))
    if direction == "BULLISH":
        post = [(102.2, 101.8), (101.8, 101.35), (101.35, 101.55), (101.50, 101.9)]
    else:
        post = [(97.8, 98.2), (98.2, 98.65), (98.65, 98.45), (98.50, 98.1)]
    for ts, (open_, close) in zip(pd.date_range("2026-11-06 10:15", periods=4, freq="5min", tz="Asia/Kolkata"), post):
        rows.append(dict(date=ts, open=open_, high=max(open_, close) + .03, low=min(open_, close) - .03, close=close, volume=1000))
    return pd.DataFrame(rows)


def test_floor_pivots_are_deterministic():
    assert floor_pivots(110, 90, 100) == {"pivot": 100, "r1": 110, "s1": 90, "r2": 120, "s2": 80, "r3": 130, "s3": 70}


def test_bullish_signal_uses_only_completed_candles():
    result = evaluate_first_hour_pullback(candles(), "TEST", now="2026-11-06 10:40+05:30")
    assert result["status"] == "SIGNAL"
    assert result["direction"] == "BULLISH"
    assert result["entry"] > result["stop"]
    assert result["target"] > result["entry"]
    assert result["available_at"].endswith("+00:00")


def test_bearish_rules_are_symmetric():
    result = evaluate_first_hour_pullback(candles("BEARISH"), "TEST", now="2026-11-06 10:40+05:30")
    assert result["status"] == "SIGNAL"
    assert result["direction"] == "BEARISH"
    assert result["entry"] < result["stop"]
    assert result["target"] < result["entry"]


def test_never_signals_before_first_hour_is_complete():
    result = evaluate_first_hour_pullback(candles(), "TEST", now="2026-11-06 10:00+05:30")
    assert result["status"] == "WAIT_FIRST_HOUR"
    assert result["triggered"] is False


def test_missing_first_hour_bar_fails_closed():
    data = candles()
    data = data[data.date != pd.Timestamp("2026-11-06 09:40", tz="Asia/Kolkata")]
    result = evaluate_first_hour_pullback(data, "TEST", now="2026-11-06 10:40+05:30")
    assert result["status"] == "WAIT_DATA"
    assert "09:40" in result["reasons"][0]
