# Review of the user's trader screenshots — 15 November 2026

These are observations of supplied images, not verified exchange records or a complete trader history. No listed symbol is a current recommendation. Dates, complete expiries, original message histories, quotes, fills and lot specifications are mostly absent. The screenshots cannot establish the trader's selection algorithm, earnings thesis, institutional access or actual performance.

## What the material supports

The visible messages combine positional trades, results-event speculation, bullish calls, bearish puts, entry zones, premium stops, target ladders and later profit updates. TVSMOTOR explicitly says results are expected and the trade is high risk. The DIVISLAB card shows creation on 6 November 2026 at 15:18. Other clock times do not establish the original entry date or holding period. An update at 09:19 or 09:22 may concern an earlier position. Positional returns cannot be evaluated as same-morning intraday returns without the original timestamps.

An independently testable selection hypothesis is: sourced corporate-event calendar; five completed sessions of relative price/volume analysis; sector alignment; then completed intraday price confirmation and a fresh liquid option. These components already exist in the engine with documented source limits. We cannot attribute this hypothesis to the trader as a fact. Buying ahead of a pending result and trading a confirmed post-result reaction are different experiments. The engine's existing event-risk rejection is retained.

## Entry cards transcribed

Premium figures below are from the images. Midpoint entry is an analytical assumption, not a verified fill. First-target reward/risk excludes costs and assumes the displayed stop can be filled exactly.

| Label / contract as displayed | Entry zone | Stop | First target | First-target reward/risk at midpoint |
|---|---:|---:|---:|---:|
| HINDALCO 940 CE, November | 14–15 | 5 | 17 | 0.26 |
| DIVISLAB 11200 CE, November | 140–150 | 100 | 160 | 0.33 |
| COLPAL 1680 PE, October | 23–25 | 10 | 30 | 0.43 |
| PAYTM 1840 CE, November | 17–18 | 10 | 22 | 0.60 |
| BSE 3900 CE, November | 55–60 | 35 | 70 | 0.56 |
| SIEMENS 3500 CE, November | 70–80 | 45 | 90 | 0.50 |
| M&M 3250 CE, November | 75–80 | 50 | 90 | 0.45 |
| PIINED 2140 PE, November; later corrected to PIIND | 50–54 | 30 | 65 | 0.59 |

These early targets offer less than one unit of reward per unit of displayed stop risk. That does not establish a losing strategy: later exits, partials, hit rates and fills matter. It does mean that taking only a small target while retaining a wide stop needs separate validation.

## Follow-up claims and identification problems

| Label | Visible premium claim | Evidence limit |
|---|---|---|
| HINDALCO 940 CE | 14 to 26+ | Original date, intratrade low and executions absent |
| BANKBARODA 255 CE | 4 to 8.8+ | Full original entry/stop/expiry absent |
| COLPAL 1680 PE | 23 to 80+ | Full chronology absent; 80/23 is about 3.48, not literally 4 times |
| NAMINDIA 960 PE | 16 to 80+ | Original entry/stop/expiry absent; multiple terminology unclear |
| ATHERENERGY 1400 CE | 21 to 43+ | Original entry/stop/expiry absent |
| BAJAJAUTO 10900 CE | 90 to 250+ | Original entry/stop/expiry absent |
| TVSMOTOR 4300 CE | 60 to 103+ | Explicit pre-results expectation; original chronology absent |
| WAAREEENG 2200 PE | 85 to 115+ | Original chronology absent; shown update at 09:19 |
| HINDZINC 530 CE | 10 to 50+ | Original entry/stop/expiry absent |
| LTF 265 CE, November | 5 to 17+ | Separately appears as a loss in a summary; dates/identity must be reconciled |
| NYKAA 380 CE | 3.2 to 6+ | Original entry/stop/expiry absent; +10 points would be a very different objective |
| ETERNAL 355 CE | 4 to 11.5+ | Original entry/stop/expiry absent |
| BSE 4900 CE | 52 to 95+ | Quoted original says 3900 CE; cannot join these contracts |
| TITAN 5600 CE | 50 to 105 | Quoted original says 5000 CE; cannot join these contracts |
| SIEMENS 3500 CE | 75 to 106+ | Duplicate image is not a second trade |
| M&M 3285 CE | 78 to 104+ | Quoted original says 3250 CE; cannot join these contracts |
| PIIND 2140 PE | 50 to 410+ | Original ticker correction/edited message; duplicate image is not a second trade |

Exact symbol, strike, option type, full expiry and market lot must match before comparing any original call with a follow-up. Different strikes are not interchangeable. An edited message is not proof of misconduct; its original publication and revision history are needed for evaluation. A screenshot's price high does not establish that an entry filled, that the stop was not touched first, or that the high was an executable bid for the full quantity. Profit-per-lot figures cannot be certified without the applicable lot sizes, executions, fees and partial-exit records.

The first summary shows 7 green entries and 1 loss: 87.5% by its own displayed classifications. The second shows 12 green entries and 3 losses: 80%. Both carry a 100% banner. These are overlapping, selected summaries, not independent datasets, and neither establishes a verified hit rate. The meanings of 1X/2X/etc. are not defined consistently enough to use as measurements. This does not establish the trader's overall accuracy or intent.

## Applying the user's actual objective

An absolute 10-point objective means a 20% premium increase at 50, 250% at 4 and about 6.67% at 150. A cheap premium alone does not make that objective easier. Direction, delta, IV changes, theta, spread, depth, stop distance and elapsed time all matter. A rising stock can still have a falling call premium after an IV contraction.

If profit is 10 points and the loss is 20 points, break-even requires 66.67% wins before costs. Costs increase the requirement. The research calculator estimates the two outcome amounts using ask entry, bid-exit reference, adverse slippage and editable charges. Its break-even rate is arithmetic, not a forecast. A stop is not a guaranteed loss cap.

For our engine the research objective is: identify up to three eligible, explainable stock-option opportunities; collect actual observations; measure whether an executable bid reaches entry ask +10 before the predefined stop or exit deadline. Record time to target, adverse excursion, costs, failed fills and unresolved periods. Never infer this sequence from a later promotional screenshot or interpolate through an outage. Full outcome tracking for this objective remains development/evaluation work; the new calculator alone does not implement it.

## Implemented in 4.0.2-ui2

The Option Contract & Risk workspace now includes a read-only premium-objective calculator, defaulting to a user-editable 10 points. It reports required percentage move, hypothetical quantity, fees/slippage, target/stop P&L, reward/risk, conditional break-even rate and full-premium exposure. A stop must be supplied to calculate stop-based statistics. Manual inputs are explicitly hypothetical. Quote-backed calculations repeat freshness, spot, session and liquidity checks and cannot turn a stale contract into a current research scenario. Cached contracts from another entered stock are hidden pending refresh.

This addition does not alter scoring weights, primary alert rules, existing paper exits or the strategy fingerprint. The five-session paper baseline remains the original experiment, with its 20% stop / 40% target and existing entry gates. It has NOT silently become a +10-point strategy. No real orders are added. No improvement over this trader or profitable expectancy is established.

## Evidence needed for historical replication

The original unedited call history with full dates/timezones, full contract identities, all losing/cancelled/untouched calls and all amendments would allow reconciliation. Dated underlying/sector charts and original company disclosures can test the stock-selection hypothesis. Actual contemporaneous options bid/ask and depth are needed for executable premium outcomes; underlying charts alone cannot supply them. Existing source access and future observations can build our own dataset without buying another service.
