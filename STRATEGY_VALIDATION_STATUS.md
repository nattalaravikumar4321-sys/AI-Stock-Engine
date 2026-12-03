# Strategy validation status — 29 November 2026

## Current decision

**Experimental paper simulation only. Real-money automation remains disabled.**

The application software is functioning consistently, but the original daily underlying-direction strategy failed its historical profitability gate:

- 10 liquid NSE stocks
- 2,232 simulated trades
- 37.63% trade-weighted hit rate
- 0 of 10 independent stock accounts profitable
- 0 of 30 chronological walk-forward folds profitable

The strongest conservative research candidate tested was a long-only EMA20 retest with trend, ADX and participation confirmation. Wider ATR exits improved results materially, but robustness was insufficient:

- Development: 6 of 10 independent accounts profitable
- Validation: 5 of 10 independent accounts profitable
- Positive median validation return in one exit profile, but not enough cross-stock consistency

It remains a labelled shadow/paper hypothesis, not a promoted strategy.

## Application safeguards now enforced

- Previous-session Top Three cards are hidden after the session closes.
- Non-trading days never present an old shortlist as current.
- Each new trading day waits for that day's pre-market scan.
- Saved prior results remain available for audit/history.
- Paper entries require a current-session scan.
- One-lot paper entries must fit both available virtual cash and the configured loss-to-stop risk budget.
- Every candidate is labelled `EXPERIMENTAL_PAPER_ONLY`; real-money permission is false.
- The morning control centre reports only persisted workflow status and actual counts.

## Promotion gate

A strategy may be considered for further approval only after all of these are satisfied:

1. Positive after-cost expectancy on an untouched validation period.
2. Positive performance across a majority of stocks and multiple market regimes.
3. Acceptable drawdown under a predefined limit.
4. Adequate sample size without parameter searching on the validation period.
5. Historical option bid/ask/depth replay for any option-profitability claim.
6. A separate explicit human approval; no automatic promotion from paper to live trading.

No present result satisfies all six gates.

# First-hour pivot/VWAP pullback

`FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1` is implemented as an experimental,
paper-only research evaluator in `first_hour_strategy.py`. It uses completed
five-minute underlying candles, previous-session floor pivots, session VWAP,
a 38.2%-61.8% pullback zone, a continuation candle, an exhaustion filter and
the next pivot as its target reference.

It is **not validated for profitability**, is not admitted to automatic paper
entries yet, and cannot place broker orders. Admission requires independent
intraday replay plus observed historical option bid/ask validation after costs.
