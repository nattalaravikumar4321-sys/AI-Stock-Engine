# AI Stock Engine — v0.8 Intraday Intelligence

This is a patch for an existing v0.7 project. It adds a read-only 5-minute intraday analysis layer while preserving the existing daily research scanner and Zerodha WebSocket feed.

## Added capability

- Session VWAP from 5-minute OHLCV candles.
- First-15-minute opening range (09:15–09:30 IST).
- Relative volume compared with the same 5-minute clock slot across available prior sessions (minimum three prior observations).
- EMA 9/20 intraday momentum.
- Opening-range breakout/breakdown and conservative retest context.
- Transparent bullish/bearish confluence counts and WATCH labels.
- CSV export of analysis results.

## Important boundaries

- Research-only; no order placement, trade recommendations, entry, stop-loss, target, or position sizing.
- Uses Zerodha 5-minute historical candles. The latest incomplete candle is excluded.
- Relative volume is unavailable when fewer than three prior same-slot observations are present.
- Scores are condition counts, not probabilities. A `BULLISH WATCH` or `BEARISH WATCH` is not an instruction to trade.
- The 30-calendar-day lookback may not contain enough same-slot history for every symbol/session.
- Validate live WebSocket tick delivery separately during market hours. Historical candle analysis can be tested after market close.

## Installation

1. Stop Streamlit with `Ctrl+C`.
2. Back up the entire project folder.
3. Extract this patch to a temporary folder.
4. Copy `dashboard.py` and `intraday_analysis.py` into the project root, replacing `dashboard.py` and adding the new module.
5. Copy `tests/test_intraday_analysis.py` into the existing `tests` folder. Do not overwrite existing tests.
6. Do not replace `.env`, `.access_token`, `certs`, `.venv`, `data`, `engine.py`, `live_feed.py`, or `tests/test_engine.py` / `tests/test_live_feed.py`.

## Verify

```powershell
cd C:\AI-Stock-Engine
.\.venv\Scripts\Activate.ps1
python -m py_compile engine.py dashboard.py live_feed.py intraday_analysis.py login.py
python -m pytest -q
python -m streamlit run dashboard.py
```

The expected total test count is the existing v0.7 tests plus the new v0.8 tests. The exact total depends on the existing test files in the user's project.

## Use

Open the **Intraday Engine** tab, scroll to **Intraday Signal Intelligence**, enter up to 10 NSE cash symbols, and click **Analyse latest intraday session**. The app fetches up to 30 calendar days of 5-minute candles per symbol from Kite and displays the latest completed session's analysis.


## Phase 2 — Institutional flows and corporate catalysts

New modules:
- `institutional_flows.py`: NSE FII/FPI and DII cash-market activity, provisional flag, local historical cache, 5/20-session sums.
- `corporate_intelligence.py`: NSE corporate announcements with transparent keyword triage labels.
- `catalyst_scoring.py`: evidence triage score, not a probability or trade signal.
- `stock_ranking.py` is now connected to the technical scan dashboard to display up to three unique research candidates.

Install/update dependencies:
`python -m pip install -r requirements.txt`

Important limitations:
- NSE FII/FPI figures are provisional and may be revised after custodial confirmation.
- FII/DII figures are aggregate cash-market data, not stock-specific flows and not derivatives positioning.
- 5/20-session totals use dates retained in the local cache; check `sessions_available`.
- Corporate announcement keyword labels are only triage aids. Open and read the original exchange filing before acting.
- If an exchange endpoint is blocked, rate-limited or changes format, the dashboard reports an error rather than inventing data.
- No probabilities, trade instructions or order execution are added by Phase 2.
