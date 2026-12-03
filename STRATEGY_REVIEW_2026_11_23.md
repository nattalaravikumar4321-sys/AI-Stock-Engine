# Implementation review and December delivery roadmap

Reviewed 23 November 2026 against the supplied requirements, two reference photos,
and engine 4.0.5 with its color refresh. This is a source-level audit and tested
development update; it is not a verification of the user's Windows installation,
Zerodha credentials, last week's paper trades, or profitability.

## Reference application: evidence and limits

The photos show a NIFTY PUT labelled I1-ORB-PE and a TATASTEEL PUT labelled
R1-EARLY-PE. Visible clues include the first 15-minute range, VWAP, downside
momentum, yesterday's low, volume, OI, VIX, breadth and option Greeks. A volatility
filter suppresses later index alerts; the stock is shown qualifying on a retry.
PUT premium can rise in a falling underlying, so bearish markets can produce
long-option opportunities. That does not mean every PUT is attractive: IV,
spreads, decay and entry timing still matter.

The displayed gross exits are approximately Rs 8,057.50 and Rs 6,324.50 per lot
from the visible entry/exit premiums and quantities. They are explicitly before
costs. Actual executable exit bids, losing trades, exact rule definitions,
complete decision logs and historical results are not supplied. We cannot
reproduce the full strategy, calculate its win rate or rank it against ours.
An evidence score or an 8.4-times volume reading is not a winning probability.

The stock example warns that one lot exceeds its stated Rs 5,000 limit. Do not
copy that discretionary override, the numeric limit, 18% stop, 25% target or
5% VIX filter as established rules. Index-option recommendations remain outside
this stock-option project's scope. A dedicated index strategy would require a
separate design, data and validation process.

## Existing implementation reused

| Requirement | Implementation / evidence | Remaining limit |
| --- | --- | --- |
| Current eligible NSE stock-option universe | Daily master and broad scan; shared deep-collection plan, top candidates plus rotation | Deep charts/derivatives are bounded to a rotating 20-stock budget per cycle; no claim of full deep coverage every minute |
| Bullish CALL and bearish PUT selection | Seven-factor ranking, weekly relative momentum, completed charts, sector/market and directional contracts | Current daily/60m/15m/5m alignment is conservative; threshold changes need independent evaluation |
| Events and announcements | Official filing/event health, dated risk gates and earnings provenance | Coverage depends on external feeds; missing evidence remains missing |
| Paper execution | Subsequent observed ask entry, bid exits, whole lots, depth, cash, fees and adverse slippage | One-minute observation can miss intraminute touches; no fill is reconstructed from a screenshot or last price |
| Stops and targets | 20% premium stop, one active 40% premium target, stock-level exits, 15:10 entry cutoff and flatten attempts from 15:20 | Separate Target 1/Target 2 execution and configurable rupee/daily loss budgets remain pending; one lot can carry substantial risk |
| Automated operation | Local supervisor, daily token login gate, bounded job claims, notifications and daily review | PC must remain awake/online; delivery counts are not trade fills |
| Immutable learning | Event ledger, versioned phases, qualified/exploratory separation and journal revisions | Actual forward results must be exported from the user's PC |
| Historical evaluation | Point-in-time replay, cost assumptions, frozen training/test split and baseline comparator | Valid historical option quotes/eligible universe are not supplied; no historical edge established |

## Changes delivered in 4.0.6

1. **Forward campaign renewal:** last week's saved five dates otherwise stop new
   research/entries. A completed, flat trial can now schedule an explicit date
   range with the same account, balance, admission choice and paused/enabled
   state. Prior configuration and campaign results are archived; ledger events
   are retained. No backdated entries or automatic perpetual rollover.
2. **Holiday-aware November window:** the official NSE circular lists November
   24 as a holiday. November 23–27 therefore contains four regular sessions:
   **23, 25, 26 and 27 November**. A renewal after the 15:10 IST entry cutoff omits the elapsed current date; applying after market close on 23 November schedules 25–27 November. It cannot backfill the 23 November session. The sourced 2026 calendar snapshot is bundled;
   existing newer closures are retained and replaced calendars are backed up.
3. **Prospective charge correction:** option-sale STT is 0.15% from April 1,
   2026. New accounts use that assumption. Renewing an expired flat campaign
   records an append-only cost phase; old executed fees and P&L remain intact.
   Other brokerage/exchange/slippage assumptions stay as saved estimates and
   need broker-tariff reconciliation. No exercise/physical-settlement modeling.
4. **Clear no-entry behavior:** the highest-scoring candidate from the latest
   paper check is available as OBSERVATION ONLY when no fill exists. It never
   becomes a qualifying signal or a fill merely to meet the daily target.
   An already acknowledged exploratory admission choice remains separate.
5. **Campaign comparisons:** filled-stock/session counts, closed-trade win rate,
   mean wins/losses, expectancy, profit factor, realized-exit drawdown, and
   CALL/PUT, recorded regime, setup, admission and phase groups. Unknown regimes
   remain unknown; future sessions are not reported as zero-trade failures.
6. **Usable evidence:** a detailed entry/exit journal includes exact contract,
   timestamps, score, stop, active target, exit reason, gross realized P&L,
   recorded charges, net result and incomplete status. Readable summaries and
   CSV accompany the support ZIP. Rejection counts are saved-check counts,
   not unique missed trades or measured lost profits.
7. **Strategy Review & Readiness:** a plain-language comparison and milestones
   appear in the dashboard. Existing shared colors and local launcher remain.

No strategy threshold was loosened to create activity. Qualified, exploratory
and observation states have different meanings. The score is a transparent
heuristic evidence score, not calibrated confidence. Actual broker orders remain
disabled, including after a profitable week.

## Delivery milestones and acceptance gates

| Window | Deliverable | Gate |
| --- | --- | --- |
| 23–27 Nov | Apply 4.0.6, verify local login/heartbeat, collect forward fills/rejections/quotes, review each actual session | Install only with no unresolved/pending positions; respect 24 Nov holiday; report a missed minimum rather than fabricate a fill |
| 30 Nov–4 Dec | Reconcile daily exported events and broker-tariff assumptions; obtain point-in-time historical option data; compare frozen hypotheses with baseline | Separate training and untouched testing; compare CALL/PUT and regimes; no tuning based only on this small week |
| 7–11 Dec | Windows restart, duplicate-launch, token expiry, outage, bad-data and missing-exit drills; operational documentation | No duplicate fills, no unknown price fallback, continued exit management, understandable recovery |
| December release review | Decide on stable local live-monitoring and paper deployment | Reproducible tests, local acceptance and actual forward evidence; date is a target, not proof of readiness |

Two-target exits, explicit configurable loss budgets, independent false-signal
labels and any new opening-range hypothesis must be designed/tested as separate
versioned work. They are not silently activated by the reference photos.
Actual-money automated trading needs separate strategy, execution, risk and
applicable regulatory validation and remains disabled.

## Inputs still needed for validation

- Exported daily review ZIPs from the installed Windows project: local source
  freshness, fills, exits, costs, missing data and missed minima cannot be
  verified from this cloud workspace.
- For a reproducible friend-strategy comparison: full rule definitions,
  contemporaneous entry/exit bid/ask records and **all** trades and rejected
  decisions across multiple sessions, including losses. Credentials are not
  needed and should not be shared.
- Historical option quote/depth and point-in-time universe data for a fair
  replay. Underlying candles alone cannot establish option P&L.

## Current official references

- NSE regular-session holiday circular, NSE/CMTR/71775:
  https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf
- NSE option-sale STT table, rate effective 1 April 2026:
  https://www.nseindia.com/static/products-services/equity-derivatives-securities-transaction-tax

Native Windows installer execution and current live paper operation require
verification on the user's PC. Automated fixtures prove behavior under their
inputs, not live profitability or production acceptance.
