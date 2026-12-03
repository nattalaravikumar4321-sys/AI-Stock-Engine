from datetime import date

from user_ui import thirty_day_tracker


def test_rolling_history_uses_filled_entry_dates_and_weights_each_closed_trade_once():
    trial = {"sessions": ["2026-11-25", "2026-11-26", "2026-11-27"],
             "campaign_history": [{"sessions": ["2026-10-28", "2026-11-02", "2026-11-03"]}]}
    first = {"opened_at": "2026-10-27T18:30:00Z", "closed_at": "2026-10-28T10:00:00Z",
             "mode": "SIMULATED FROM LIVE QUOTES", "status": "closed", "underlying": "AAA",
             "tradingsymbol": "AAACE", "realized_pnl": 10}
    second = {**first, "opened_at": "2026-11-25T09:45:00+05:30", "closed_at": "2026-11-26T09:40:00+05:30"}
    positions = [first, {**first, "opened_at": "2026-10-27T18:29:59Z"},
                 {**second, "realized_pnl": -15}, {**second, "realized_pnl": 0}, {**second, "realized_pnl": -10},
                 {**second, "status": "partial", "realized_pnl": 100}, {**second, "status": "open"},
                 {**second, "status": "pending"}, {**second, "status": "cancelled"},
                 {**second, "mode": "MANUAL HYPOTHETICAL"}, {**second, "mode": "SIMULATED FROM HISTORICAL QUOTES"}]
    start, total, days, journal = thirty_day_tracker(positions, trial, date(2026, 11, 26))
    assert start == date(2026, 10, 28)
    assert total == {"Filled": 6, "Open": 2, "Closed": 4, "Wins": 1, "Losses": 2,
                     "Break-even": 1, "Win rate (%)": 25, "Net P&L (₹)": -15}
    assert days[0]["Entry date"] == "2026-11-26" and days[0]["Filled"] == 0
    assert days[0]["Win rate (%)"] is None and days[0]["Net P&L (₹)"] is None
    assert days[1]["Stocks entered"] == "AAA" and days[1]["Filled"] == 5
    assert days[-1]["Win rate (%)"] == 100
    assert journal[-1]["Entry date"] == "2026-10-28" and journal[-1]["Entry time (IST)"] == "00:00:00"
    assert all(r["Net P&L (₹)"] is None for r in journal if r["Outcome"] in ("Open", "Partially closed"))
