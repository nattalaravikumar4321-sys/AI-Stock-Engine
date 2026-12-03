import json
from datetime import date

import pandas as pd
import pytest

from backtest import (
    import_option_history,
    run_option_backtest,
    run_underlying_backtest,
    save_artifact,
    walk_forward,
)
from contracts import Calendar, timestamp
from engine import sample_candles

CAL = Calendar(date(2025, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")


def strategy(prefix):
    return {"direction": "BULLISH", "atr14": 3.0, "trend": "UP"}


def test_point_in_time_next_session_fills_and_reproducibility(tmp_path):
    bars = sample_candles("BACKTEST", 120)
    observed = []

    def inspect(prefix):
        observed.append(prefix.index[-1])
        return strategy(prefix)

    a = run_underlying_backtest(bars, calendar=CAL, strategy=inspect)
    assert observed == sorted(observed)
    b = run_underlying_backtest(bars, calendar=CAL, strategy=inspect)
    assert a == b
    assert a["trades"] and a["metrics"]["fees"] > 0
    for trade in a["trades"]:
        assert timestamp(trade["entry_time"]) > timestamp(trade["signal_time"])
    dest = save_artifact(a, bars, tmp_path)
    assert json.loads((dest / "manifest.json").read_text())["run_id"] == dest.name
    assert save_artifact(a, bars, tmp_path) == dest


def test_future_mutation_does_not_change_earlier_trade():
    bars = sample_candles("BACKTEST", 160)
    a = run_underlying_backtest(bars, calendar=CAL, strategy=strategy)
    changed = bars.copy()
    changed.loc[150:, "close"] *= 2
    changed.loc[150:, "open"] *= 2
    changed.loc[150:, "high"] *= 2
    changed.loc[150:, "low"] *= 2
    b = run_underlying_backtest(changed, calendar=CAL, strategy=strategy)
    cutoff = timestamp(bars.iloc[145].date)

    def early(report):
        return [t for t in report["trades"] if timestamp(t["exit_time"]) < cutoff]

    assert early(a) == early(b)


def test_walkforward_parameter_freeze_and_baseline():
    reports = walk_forward(sample_candles("TEST", 130), calendar=CAL)
    assert len(reports) == 3
    for fold in reports:
        assert timestamp(fold["training_end"]) < timestamp(fold["test_start"])
        assert "naive_long_metrics" in fold
        assert fold["parameter_freeze"] == reports[0]["parameter_freeze"]


def test_options_history_never_synthesized():
    with pytest.raises(ValueError, match="Historical option quotes unavailable"):
        import_option_history(sample_candles("A"))


def option_rows():
    return pd.DataFrame(
        [
            dict(
                timestamp=f"2026-11-12 10:{minute:02d}+05:30",
                tradingsymbol="TEST26NOV100CE",
                underlying="TEST",
                expiry="2026-11-26",
                strike=100,
                option_type="CE",
                lot_size=250,
                bid=bid,
                ask=bid + 0.1,
                bid_qty=1000,
                ask_qty=1000,
                volume=1000,
                oi=5000,
                source="Authorized provider import",
            )
            for minute, bid in [(0, 10), (5, 10), (10, 15)]
        ]
    )


def test_real_option_quotes_fill_after_signal_and_include_costs():
    quotes = option_rows()
    signals = pd.DataFrame(
        [dict(available_at="2026-11-12 10:00+05:30", tradingsymbol="TEST26NOV100CE", direction="BULLISH")]
    )
    report = run_option_backtest(quotes, signals, CAL)
    assert len(report["trades"]) == 1
    trade = report["trades"][0]
    assert timestamp(trade["entry_time"]) == timestamp("2026-11-12 10:05+05:30")
    assert trade["entry_price"] > 10.1 and trade["exit_price"] < 15
    assert trade["fees"] > 0
    assert report["metrics"]["sample_size"] == 1


def test_option_missing_bar_uses_observed_bid_and_no_forced_fake_exit():
    quotes = option_rows()
    quotes.loc[2, "timestamp"] = "2026-11-12 11:00+05:30"
    signals = [
        dict(available_at="2026-11-12 10:00+05:30", tradingsymbol="TEST26NOV100CE", direction="BULLISH")
    ]
    report = run_option_backtest(quotes, signals, CAL)
    assert report["trades"][0]["exit_reason"] == "MISSING_QUOTES_NEXT_OBSERVED_BID"
    report = run_option_backtest(quotes.iloc[:2], signals, CAL)
    assert report["open_position"] and not report["trades"]


def test_synthetic_options_and_unauthorized_metadata_rejected():
    quotes = option_rows()
    quotes["source"] = "SYNTHETIC DEMO"
    with pytest.raises(ValueError):
        import_option_history(quotes)
    quotes = option_rows()
    quotes.loc[1, "lot_size"] = 500
    with pytest.raises(ValueError, match="metadata changed"):
        import_option_history(quotes)


def test_option_history_normalizes_numeric_csv_strings_and_reports_exposure():
    quotes = option_rows()
    for col in ("strike", "lot_size", "bid", "ask", "bid_qty", "ask_qty", "volume", "oi"):
        quotes[col] = quotes[col].astype(str)
    signals = [
        dict(available_at="2026-11-12 10:00+05:30", tradingsymbol="TEST26NOV100CE", direction="BULLISH")
    ]
    result = run_option_backtest(quotes, signals, CAL)
    assert len(result["trades"]) == 1
    assert 0 < result["metrics"]["exposure_fraction"] <= 1


def test_option_history_rejects_invalid_contract_metadata_before_replay():
    quotes = option_rows()
    quotes["lot_size"] = 250.5
    with pytest.raises(ValueError, match="lot|metadata"):
        import_option_history(quotes)
