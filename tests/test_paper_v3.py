import sqlite3
from datetime import date

import pytest

from contracts import Calendar
from paper_simulator import PaperLedger

CAL = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
CONTRACT = dict(
    tradingsymbol="TEST26NOV100CE",
    underlying="TEST",
    expiry="2026-11-26",
    option_type="CE",
    strike=100,
    lot_size=250,
)
NOW = "2026-11-12 10:00+05:30"


def quote(bid=10.0, ask=10.1, at=NOW):
    return {
        **CONTRACT,
        "bid": bid,
        "ask": ask,
        "bid_qty": 1000,
        "ask_qty": 1000,
        "volume": 1000,
        "oi": 5000,
        "quote_timestamp": at,
        "source": "historical fixture",
    }


def test_event_state_partial_close_and_restart(tmp_path):
    path = tmp_path / "paper.db"
    ledger = PaperLedger(path)
    ident = ledger.create(CONTRACT, 2, mode="SIMULATED FROM HISTORICAL QUOTES", at=NOW)
    assert ledger.positions().iloc[0].status == "pending"
    ledger.fill(ident, quote(), NOW, CAL)
    ledger = PaperLedger(path)
    assert ledger.positions().iloc[0].remaining == 500
    pnl = ledger.close(ident, quote(12, 12.1), 1, NOW, CAL)
    assert 400 < pnl < 500
    assert ledger.positions().iloc[0].status == "partial"
    ledger.close(ident, quote(13, 13.1), now=NOW, calendar=CAL)
    assert PaperLedger(path).positions().iloc[0].status == "closed"
    metrics = ledger.performance()
    assert metrics["cash"] > 10000 and metrics["sample_size"] == 1
    with pytest.raises(ValueError, match="double-close"):
        ledger.close(ident, quote(), now=NOW, calendar=CAL)
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM events")


def test_cash_fractional_lots_stale_and_outside_session_fail(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", initial_capital=3000)
    with pytest.raises(ValueError):
        ledger.create(CONTRACT, 1.5, at=NOW)
    ident = ledger.create(CONTRACT, 2, at=NOW)
    with pytest.raises(ValueError, match="Insufficient paper cash"):
        ledger.fill(ident, quote(), NOW, CAL)
    assert ledger.performance()["cash"] == 3000
    ident = ledger.create(CONTRACT, 1, at=NOW)
    with pytest.raises(ValueError, match="Stale"):
        ledger.fill(ident, quote(at="2026-11-11 10:00+05:30"), NOW, CAL)
    with pytest.raises(ValueError, match="Outside verified"):
        ledger.fill(ident, quote(at="2026-11-12 17:00+05:30"), "2026-11-12 17:00+05:30", CAL)
    ledger.cancel(ident, now=NOW)
    with pytest.raises(ValueError):
        ledger.fill(ident, quote(), NOW, CAL)


def test_stop_event_and_contract_mismatch(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    ident = ledger.create(CONTRACT, 1, stop=8, target=14, at=NOW)
    with pytest.raises(ValueError, match="mismatch"):
        ledger.fill(ident, {**quote(), "lot_size": 500}, NOW, CAL)
    ledger.fill(ident, quote(), NOW, CAL)
    ledger.process_quote(ident, quote(7.9, 8), NOW, CAL)
    assert ledger.positions().iloc[0].status == "closed"
    assert ledger.performance()["net_realized_pnl"] < 0
    assert ledger.events()[-1]["payload"]["reason"] == "PREMIUM_STOP"


def test_manual_hypothetical_requires_explicit_override_and_provenance(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    ident = ledger.create(CONTRACT, 1, at=NOW)
    with pytest.raises(ValueError):
        ledger.fill(ident, {"ask": 10}, NOW, CAL)
    ledger.fill(ident, {"ask": 10}, NOW, CAL, True)
    assert ledger.positions().iloc[0].fill_provenance == "MANUAL HYPOTHETICAL"
    historical = ledger.create(CONTRACT, 1, mode="SIMULATED FROM HISTORICAL QUOTES", at=NOW)
    with pytest.raises(ValueError, match="cannot bypass"):
        ledger.fill(historical, {"ask": 10}, NOW, CAL, True)


def test_legacy_import_preserves_original_and_deduplicates(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    source = tmp_path / "old.csv"
    source.write_text("symbol,pnl\nTEST,100\n")
    before = source.read_bytes()
    ledger.import_legacy_journal(source)
    assert source.read_bytes() == before and ledger.performance()["cash"] == 10000
    with pytest.raises(sqlite3.IntegrityError):
        ledger.import_legacy_journal(source)


def test_partial_exit_account_totals_and_remaining_mark_are_consistent(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    ident = ledger.create(CONTRACT, 2, at=NOW)
    ledger.fill(ident, quote(), NOW, CAL)
    entry = ledger.positions().iloc[0]
    assert ledger.performance()["fees"] == pytest.approx(entry.entry_fee)
    pnl = ledger.close(ident, quote(12, 12.1), 1, NOW, CAL)
    position = ledger.positions().iloc[0]
    account = ledger.performance()
    assert account["sample_size"] == 0  # Hit rate waits for the whole trade to close.
    assert account["net_realized_pnl"] == pytest.approx(pnl)
    assert account["turnover"] > entry.price * 500
    assert position.mark == pytest.approx(12 * (1 - ledger.costs.slippage_bps / 10000))
    assert position.mark_fee == ledger.costs.fee(position.mark * position.remaining, "SELL")
    assert account["current_equity_estimate"] - ledger.initial_capital == pytest.approx(
        pnl + position.unrealized_pnl, abs=0.01
    )


def test_partial_exit_rejects_time_reversal_and_accepts_equivalent_numeric_metadata(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    ident = ledger.create(CONTRACT, 2, at=NOW)
    later = "2026-11-12 10:01+05:30"
    equivalent = {**quote(), "strike": 100.0, "lot_size": 250.0}
    ledger.fill(ident, equivalent, NOW, CAL)
    ledger.close(ident, quote(12, 12.1, at=later), 1, later, CAL)
    with pytest.raises(ValueError, match="precedes|Out-of-order"):
        ledger.close(ident, quote(), 1, NOW, CAL)


def test_fill_cannot_precede_position_creation(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db")
    ident = ledger.create(CONTRACT, 1, at="2026-11-12 10:01+05:30")
    with pytest.raises(ValueError, match="precedes"):
        ledger.fill(ident, quote(), NOW, CAL)
