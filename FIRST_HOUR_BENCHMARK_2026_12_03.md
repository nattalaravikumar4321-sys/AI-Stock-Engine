# First-hour Pivot/VWAP provisional benchmark

## Decision

**Do not replace the existing engine with this strategy.** Keep
`FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1` experimental until it passes independent
out-of-sample and historical option-quote gates.

## Provisional public-data result

- Source: Yahoo Finance public 5-minute adjusted underlying bars via `yfinance`.
- Sample: 12 liquid NSE stocks, latest 60-day provider window.
- Evaluated stock-sessions: 708.
- Trades: 82.
- Net result: **-38.545 R**.
- Weighted expectancy: **-0.4701 R per trade**.
- Positive symbols: ICICIBANK and BAJAJFINSV only.
- BAJAJFINSV generated only three trades, which is not meaningful evidence.

The replay uses the next observed bar for entry, adverse slippage, additional
friction, a stop-first assumption when both levels touch within a five-minute
bar, and no forced daily trades.

## Interpretation

This rejects the video's unsupported 55-70% success expectation for the tested
sample and implementation. It does not prove the strategy can never work, but
it prevents us from promoting it merely because selected chart examples looked
convincing. Parameter tuning on this same sample would be overfitting.

## Required next evidence

1. Run `run_first_hour_universe_backtest.py` locally against Zerodha's current
   active stock F&O universe and authenticated five-minute history.
2. Freeze any revised hypothesis before examining a separate test period.
3. Replay actual historical option bid/ask, depth, OI and contract metadata.
4. Compare against the existing engine and a simple no-skill baseline.
5. Require positive after-cost expectancy, acceptable drawdown and robustness
   across symbols and regimes before paper admission.
