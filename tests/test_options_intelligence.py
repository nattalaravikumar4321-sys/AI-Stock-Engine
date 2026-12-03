from datetime import date, datetime, timedelta, timezone

import pytest

from options_intelligence import (
    analyse_option_quotes,
    build_options_snapshot,
    discover_stock_options,
    select_near_atm_contracts,
)


def option_row(symbol, kind, strike, expiry=None, name="RELIANCE", token=100):
    return {
        "exchange": "NFO",
        "name": name,
        "tradingsymbol": symbol,
        "instrument_token": token,
        "instrument_type": kind,
        "expiry": expiry or date.today() + timedelta(days=10),
        "strike": strike,
        "lot_size": 250,
    }


class FakeKite:
    def __init__(self):
        expiry = date.today() + timedelta(days=10)
        self.rows = [
            option_row("RELCE1000", "CE", 1000, expiry, token=1),
            option_row("RELPE1000", "PE", 1000, expiry, token=2),
            option_row("RELCE1100", "CE", 1100, expiry, token=3),
            option_row("RELPE1100", "PE", 1100, expiry, token=4),
            option_row("OLDCE", "CE", 1000, date.today() - timedelta(days=1), token=5),
            option_row("IDXCE", "CE", 1000, expiry, name="NIFTY", token=6),
        ]

    def instruments(self, exchange):
        if exchange == "NSE":
            return [{"tradingsymbol": "RELIANCE", "instrument_type": "EQ", "exchange": "NSE"}]
        assert exchange == "NFO"
        return self.rows

    def ltp(self, keys):
        return {keys[0]: {"last_price": 1050.0}}

    def quote(self, keys):
        now = datetime.now(timezone.utc)
        out = {}
        for key in keys:
            out[key] = {
                "last_price": 1050.0 if key.startswith("NSE:") else 55.0,
                "volume": 12000,
                "oi": 45000,
                "timestamp": now,
                "depth": {
                    "buy": [{"price": 54.8, "quantity": 1000}],
                    "sell": [{"price": 55.2, "quantity": 900}],
                },
            }
        return out


def test_discover_stock_options_filters_underlying_and_expiry():
    contracts, expiry = discover_stock_options(FakeKite(), "RELIANCE")
    assert set(contracts["instrument_type"]) == {"CE", "PE"}
    assert len(contracts) == 4
    assert expiry >= date.today()


def test_discover_rejects_unknown_underlying():
    with pytest.raises(ValueError, match="No active"):
        discover_stock_options(FakeKite(), "UNKNOWN")


def test_select_near_atm_contracts_uses_available_strikes():
    contracts, _ = discover_stock_options(FakeKite(), "RELIANCE")
    selected = select_near_atm_contracts(contracts, 1040, wings=0)
    assert set(selected["strike"]) == {1000.0}


def test_select_rejects_invalid_spot():
    contracts, _ = discover_stock_options(FakeKite(), "RELIANCE")
    with pytest.raises(ValueError, match="positive"):
        select_near_atm_contracts(contracts, 0)


def test_quote_analysis_returns_liquidity_and_greeks():
    kite = FakeKite()
    contracts, expiry = discover_stock_options(kite, "RELIANCE")
    selected = select_near_atm_contracts(contracts, 1050, wings=1)
    result = analyse_option_quotes(kite, selected, 1050, expiry)
    assert len(result) == len(selected)
    assert (result["volume"] == 12000).all()
    assert (result["oi"] == 45000).all()
    assert result["spread_pct"].notna().all()
    assert result["delta"].notna().all()
    assert result["assessment"].eq("REVIEW").all()


def test_end_to_end_snapshot_is_read_only():
    result, meta = build_options_snapshot(FakeKite(), "RELIANCE", wings=1)
    assert meta["mode"] == "READ_ONLY"
    assert meta["not_a_trade_signal"] is True
    assert meta["underlying"] == "RELIANCE"
    assert not result.empty


def test_quote_without_depth_is_not_marked_review():
    class NoDepth(FakeKite):
        def quote(self, keys):
            return {k: {"last_price": 55, "volume": 0, "oi": 0, "timestamp": None} for k in keys}

    contracts, expiry = discover_stock_options(NoDepth(), "RELIANCE")
    result = analyse_option_quotes(NoDepth(), contracts, 1050, expiry)
    assert not result["assessment"].eq("REVIEW").any()
