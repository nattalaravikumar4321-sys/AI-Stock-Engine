import pandas as pd
import pytest

from intraday_analysis import analyze_intraday


def sample_history():
    rows = []
    sessions = ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    for day_index, day in enumerate(sessions):
        same_slot_volume = 300 if day_index == 3 else 100
        bars = [
            ("09:15", 100, 103, 99, 102, 100),
            ("09:20", 102, 105, 101, 104, 100),
            ("09:25", 104, 105, 102, 104, 100),
            ("09:30", 105, 108, 105, 107, same_slot_volume),
        ]
        for clock, open_, high, low, close, volume in bars:
            rows.append(
                {
                    "date": pd.Timestamp(f"{day} {clock}", tz="Asia/Kolkata"),
                    "open": open_,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": volume,
                }
            )
    return pd.DataFrame(rows)


def test_intraday_analysis_calculates_core_indicators():
    result = analyze_intraday(
        sample_history(),
        "TEST",
        now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata"),
    )
    assert result["symbol"] == "TEST"
    assert result["vwap"] is not None
    assert result["orb_high"] == 105
    assert result["orb_low"] == 99
    assert result["relative_volume"] == 3
    assert result["ema_momentum"] == "WARMING_UP"
    assert result["orb_breakout"] is True
    assert result["signal"] == "BULLISH WATCH"


def test_incomplete_latest_candle_is_excluded():
    data = sample_history()
    data.loc[len(data)] = {
        "date": pd.Timestamp("2026-11-06 09:35", tz="Asia/Kolkata"),
        "open": 107,
        "high": 120,
        "low": 106,
        "close": 119,
        "volume": 9999,
    }
    result = analyze_intraday(data, "TEST", now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata"))
    assert result["close"] == 107
    assert result["completed_candles"] == 4


def test_rejects_missing_fields():
    with pytest.raises(ValueError, match="Missing candle fields"):
        analyze_intraday(pd.DataFrame({"date": []}))


def test_rejects_invalid_ohlc():
    data = sample_history()
    data.loc[0, "high"] = 90
    with pytest.raises(ValueError, match="Inconsistent OHLC"):
        analyze_intraday(data, now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata"))


def test_requires_minimum_completed_candles():
    data = sample_history().query("date < @pd.Timestamp('2026-11-06 09:30', tz='Asia/Kolkata')")
    with pytest.raises(ValueError, match="At least four"):
        analyze_intraday(data, now=pd.Timestamp("2026-11-06 09:30", tz="Asia/Kolkata"))


def test_opening_range_requires_exact_first_three_bars():
    data = sample_history()
    # Remove the 09:20 bar from the latest session; three other bars remain.
    data = data[
        ~(
            (data["date"].dt.date == pd.Timestamp("2026-11-06").date())
            & (data["date"].dt.strftime("%H:%M") == "09:20")
        )
    ]
    data = pd.concat(
        [
            data,
            pd.DataFrame(
                [
                    {
                        "date": pd.Timestamp("2026-11-06 09:35", tz="Asia/Kolkata"),
                        "open": 107,
                        "high": 109,
                        "low": 106,
                        "close": 108,
                        "volume": 100,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    result = analyze_intraday(
        data,
        "TEST",
        now=pd.Timestamp("2026-11-06 09:41", tz="Asia/Kolkata"),
    )
    assert result["orb_ready"] is False
    assert result["orb_high"] is None
    assert result["opening_range_missing_slots"] == "09:20"
    assert result["orb_breakout"] is False


def test_reports_missing_five_minute_slots():
    data = sample_history()
    # Remove the 09:30 bar from the latest session.
    data = data[
        ~(
            (data["date"].dt.date == pd.Timestamp("2026-11-06").date())
            & (data["date"].dt.strftime("%H:%M") == "09:30")
        )
    ]
    data = pd.concat(
        [
            data,
            pd.DataFrame(
                [
                    {
                        "date": pd.Timestamp("2026-11-06 09:35", tz="Asia/Kolkata"),
                        "open": 107,
                        "high": 109,
                        "low": 106,
                        "close": 108,
                        "volume": 100,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    result = analyze_intraday(
        data,
        "TEST",
        now=pd.Timestamp("2026-11-06 09:41", tz="Asia/Kolkata"),
    )
    assert result["session_missing_candles"] == 1
    assert result["data_quality"] == "GAPS_DETECTED"


def test_reports_duplicate_timestamps_removed():
    data = sample_history()
    data = pd.concat([data, data.iloc[[-1]]], ignore_index=True)
    result = analyze_intraday(
        data,
        "TEST",
        now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata"),
    )
    assert result["duplicate_timestamps_removed"] == 1
    assert "DUPLICATES" in result["data_quality"]


def test_reports_source_and_candle_freshness():
    result = analyze_intraday(
        sample_history(),
        "TEST",
        now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata"),
        candle_source="Zerodha test historical API",
    )
    assert result["candle_source"] == "Zerodha test historical API"
    assert result["last_candle_time"].startswith("2026-11-06T09:30")
    assert result["latest_candle_age_minutes"] == 1.0
    assert result["is_latest_session_today"] is True


def full_session(day="2026-11-06"):
    rows = []
    for i, ts in enumerate(pd.date_range(f"{day} 09:15", periods=75, freq="5min", tz="Asia/Kolkata")):
        price = 100 + i * 0.1
        rows.append(
            {
                "date": ts,
                "open": price,
                "high": price + 0.2,
                "low": price - 0.2,
                "close": price + 0.1,
                "volume": 1000 + i,
            }
        )
    return pd.DataFrame(rows)


def test_after_close_flags_missing_final_three_session_slots():
    data = full_session().iloc[:-3].copy()
    result = analyze_intraday(data, "TEST", now=pd.Timestamp("2026-11-06 20:30", tz="Asia/Kolkata"))
    assert result["session_status"] == "SESSION_PARTIAL"
    assert result["session_candles_expected_full"] == 75
    assert result["session_candles_observed_full"] == 72
    assert result["session_missing_full_count"] == 3
    assert result["session_missing_full_slots"] == "15:15, 15:20, 15:25"
    assert result["data_quality"] == "GAPS_DETECTED"


def test_after_close_accepts_all_75_session_slots():
    result = analyze_intraday(full_session(), "TEST", now=pd.Timestamp("2026-11-06 20:30", tz="Asia/Kolkata"))
    assert result["session_status"] == "SESSION_COMPLETE"
    assert result["session_candles_observed_full"] == 75
    assert result["session_missing_full_count"] == 0


def test_during_session_does_not_flag_future_slots_as_missing():
    result = analyze_intraday(
        full_session().iloc[:9], "TEST", now=pd.Timestamp("2026-11-06 10:00", tz="Asia/Kolkata")
    )
    assert result["session_status"] == "SESSION_IN_PROGRESS"
    assert result["session_missing_full_count"] is None
    assert result["session_missing_candles"] == 0


def test_intraday_record_exposes_experimental_first_hour_strategy_status():
    result = analyze_intraday(
        sample_history(), "TEST", now=pd.Timestamp("2026-11-06 09:36", tz="Asia/Kolkata")
    )
    setup = result["first_hour_pullback"]
    assert setup["strategy_id"] == "FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1"
    assert setup["strategy_status"] == "EXPERIMENTAL_PAPER_ONLY"
    assert setup["triggered"] is False
