# Architecture — 4.0.8

## Preserved foundation

`contracts.py` defines modes, UTC/IST handling, completed candles, verified regular-session calendar, read-only broker allowlist, retry boundary and redacted errors. `login.py` keeps authentication loopback-only with nonce expiry/one-use and profile verification before local token persistence. `engine.py` supplies dynamic eligible stock-option underlyings, deterministic fixtures, paced/resumable daily scans and cached provenance. Existing source modules and advanced workspaces remain available.

## One research path

`research_service.py` persists the workspace and provides shared scan/context/confirmation/shortlist APIs. `weekly_intelligence.py` computes five completed sessions plus benchmark-relative features. `timeframe_intelligence.py` aggregates exact 5-minute data into complete 15/60-minute groups; indicator warmup crosses previous sessions. Before the first complete hour, the last previous-session completed hour is the expected hourly input.

`research_workflow.py` enriches the workspace with official events, financials, global/macro context, futures and option research, confirmation and a final batched cash/option quote refresh. Slower public feeds run before final quote validation. `scan_worker.py` runs this in an in-process background thread with persisted progress/cancellation. `scheduled_report.py` invokes the same service APIs; `install_scheduler.ps1` creates optional local Windows tasks.

`opportunity_engine.py` is the primary seven-factor scoring and rejection engine. `research_service.shortlist` loads configured weights for both UI and reports/alerts. The old `unified_intelligence.py` API is retained for compatibility with prior clients/tests; its output is not the primary alert source. Replay explicitly supplies frozen weights to avoid local configuration contaminating an experiment.

Seven factors sum to 100: momentum/relative 20, technical structure 15, participation 15, derivatives 15, events 15, market/sector 10, execution 10. Missing factors add no favorable points and reduce coverage. Known absence of a catalyst contributes zero event points. An otherwise attractive setup still waits if critical data, directional contract, freshness, session, trigger or remaining reward/risk fails. No model interprets the score as a profit probability. Capital is not an alert gate.

## Events and earnings

`event_intelligence.py` maintains SQLite versions/first-seen timestamps and independent review records; announcement publication is distinct from scheduled event time. NSE board/action schedules are automatic. Issuer announcements remain undated unless an explicit event date exists. Additional official/company IR sources are configured via `source_registry.py`; unknown dates/bases/taxonomies remain unavailable.

`earnings_intelligence.py` imports structured dated actuals/estimates and conservatively extracts supported standard/inline-XBRL facts. A source URL alone does not certify imported figures. Official fetched XML or explicitly user-reviewed originals establish financial-source provenance. Surprise comparison requires matching period/basis/currency and estimates available before results. Intraday event detection uses pre-release known bars and wholly post-release completed bars; an intraday release cannot be studied as an overnight gap from daily data.

## Derivatives and forward evidence

`derivatives_intelligence.py` compares six consecutive same-contract futures sessions with OI, refusing rollover splices. OptionHistory stores actual quote observations; OI change requires an older capture and reports its exact horizon. IV/realized-volatility comparison is a configurable research heuristic, not an option-pricing edge. Event option reactions use actual pre/post same-contract captures only.

Live full workflows save gzip source-state snapshots and the contemporaneous eligible-universe master under `data/forward_snapshots`. Quote history is in `data/option_snapshots.sqlite3`. Both can be exported in Settings & Alerts for future point-in-time evaluation. They do not create unavailable past history.

## Evaluation and paper ledger

`backtest.py` separates next-open underlying signal simulation from subsequent actual option-quote fills. `evaluation.py` replays seven-factor snapshots against actual multi-contract quotes, one cash account, fixed hypothetical one-lot purchases, observed depth, fees and adverse slippage. Pending signals time out; missing exits remain unresolved. Training-only hypothesis selection freezes weights before the untouched test and compares default weights. This framework is implemented; actual full-strategy validation is blocked without appropriate data.

`learning_intelligence.py` offers a local NumPy logistic classifier, purged folds and a majority comparator. It labels model margins as uncalibrated; synthetic-trained artifacts cannot serve as live evidence. Journal lessons require verified records and remain observational hypotheses until independently tested.

`paper_simulator.py` uses an immutable SQLite event log and explicit provenance. Whole lots, balances, fees, open/partial/closed/cancelled states and double-close protection persist across restarts. Legacy journals are preserved/importable.

## Notifications and persistence

`alerts.py` transactionally enforces three distinct stocks per IST day across concurrent processes and migrates earlier local records without resending. Freshness/session/underlying/CE-PE gates run again before creation. A persistent outbox atomically claims Telegram deliveries, expires late alerts and suppresses ambiguous retries. `notifications.py` never exposes raw token-bearing errors.

`locking.py` uses OS-released local locks for full workflow exclusion and cross-process atomic workspace writes. SQLite handles ledgers/outbox concurrency. Local application files are single-user; do not place the data folder on a network filesystem or expose the dashboard publicly.

## Supported boundaries

Explicit OFFLINE_DEMO, LIVE_READ_ONLY, REPLAY_BACKTEST and PAPER_SIM provenance; no silent synthetic fallback. No live broker order APIs, index-option recommendations, paid LLM dependencies, claimed institutional identity, guaranteed accuracy or regulatory registration. Regular NSE sessions only; special sessions and exercise/physical-settlement accounting are not modeled.

## Five-session live-observation paper trial

`paper_trial.py` adds an opt-in separate virtual account and version/fingerprint/weight baseline. The minute task reads the saved live research workspace, queues up to three distinct stocks/session, waits for a subsequent validated quote, rechecks trigger/remaining reward-risk and simulates one lot with fees/slippage. Premium fractions are applied atomically to the actual simulated fill; stock invalidation/target and session flatten are additional exits. Failed/stale observations never invent fills or exits. Outages, decisions and quotes are captured for review. The original paper account is preserved.

The scheduler's optional `-EnablePaperTrial` installs a quote task from 09:20 to 15:25 and a 16:00 review export. Polling is not tick-by-tick; missed intermediate touches cannot be reconstructed. No new entries from 15:10; flatten is attempted from 15:20 with a valid observed bid. Missing exits stay unresolved. Dates are five verified sessions; source/version changes block new entries while exit management continues. A pause control stops entries and attempts to flatten. Review exports include configuration, immutable events, positions, signal evidence and observations, not credentials. They support user-initiated daily chat review, not autonomous ChatGPT operation.

## Forward campaigns and performance comparison

`paper_campaign.py` renews an ended, flat campaign over an explicit verified date range without resetting the account. It archives prior campaign results, preserves pause/admission choices and records a prospective STT cost phase in the immutable ledger. `paper_benchmark.py` reports actual entry cohorts, net results and CALL/PUT/regime/setup groups separated by admission and phase. Observation candidates are display-only. Two-target exits and new strategy thresholds are not activated. See STRATEGY_REVIEW_2026_11_23.md for the audit and remaining acceptance gates.
