Historical release report: see ACCEPTANCE_4_0_3.md for the current repair/automation release and its unverified Windows/Kite/Telegram boundaries.

# UI1 design update acceptance

Presentation build: **4.0.2-ui1**. Research engine: **4.0.2**. Validated 15 November 2026. This is a complete application release, preserving the protected engine/Telegram/paper/scheduler files byte-for-byte.

- Full suite: **185 tests passed**; validation/ui1/pytest.txt.
- Browser: all 17 workspaces, synthetic scan and three WAIT cards, Telegram password fields, demo paper-trial gating, bundled fonts and 1440/1366/390-pixel layouts; validation/ui1/browser.json. No browser errors or external font-service requests.
- Protected strategy fingerprint and 15 engine/service/scheduler files match the pre-design 4.0.2 baseline; validation/ui1/engine-preservation.json. No new broker requests/messages were made in design QA.
- Compilation, Ruff and dependency checks: PASS; validation/ui1/.
- Clean extracted UI release: **185 tests passed in 21.71s**, compilation/dependency checks passed; validation/ui1/extracted-tests.txt. ZIP integrity, SHA-256 file manifest, font/config presence and engine preservation checks passed; validation/ui1/package.json.
- Windows theme installation and your actual post-upgrade live session: unverified here. Existing 4.0.2 trial state remains valid because engine VERSION and strategy code are unchanged.

The engine acceptance report below documents functional scope and empirical/live limits. Prior user screenshots showed eight readiness PASS checks and the user reported Telegram delivery working; fresh market-session performance and this UI upgrade on their PC are not established by offline design tests.

---

# Acceptance report — AI Stock Engine 4.0.2

Validated 15 November 2026 in managed Linux, Python 3.12.14. This is a consolidated local application, preserving supplied working code and tests. It is not a certification of profitable trading or live production readiness.

## Requirement reconciliation

The supplied v0.6 Mission and Phases 1–9 were reviewed alongside the Codex Master Handoff. The current ledger, REQUIREMENTS_STATUS.csv, covers the same 93 grouped checks used to audit 3.0.1: **68 PASS, 19 PARTIAL, 6 BLOCKED**. Grouped counts are not a completion percentage. PASS refers to implemented/inspected offline behavior, not proof of live data availability. The detailed rows identify partial source coverage and empirical validation explicitly. There are no remaining checks labeled MISSING; PARTIAL is not represented as fully complete.

User clarifications override earlier documents: capital/position size and real trades are user-managed; no capital input is required for alerts. Sources are free/public plus the user's existing authorized Zerodha subscription. Optional Telegram is the phone-notification channel; no external message was sent during development.

## Automated and application checks

| Gate | Result | Evidence and practical scope |
|---|---|---|
| Original functionality preserved | PASS | Original 66-test baseline retained with compatibility APIs, advanced tools and legacy journal; intentional expanded interface assertions updated |
| Full automated suite | PASS | 183 tests; validation/pytest-402.txt; unit, mock-provider, integration and Streamlit AppTest checks |
| Coverage | PASS with limits | About 70% statement coverage; validation/coverage-402.json; live HTTP/error paths are not comprehensively exercised |
| Python compilation | PASS | compileall on application/tests, excluding runtime data/work |
| Ruff | PASS | Formatting/check commands; validation/lint-402.txt |
| Dependency consistency | PASS | pip check; pinned application dependencies; no new paid-provider/LLM dependency |
| Actual browser navigation | PASS | Chromium/Playwright, all 17 workspaces, offline scan/WAIT shortlist and password-field checks; validation/browser-401.json and screenshots; no page errors |
| Read-only broker boundary | PASS | Allowlisted broker proxy plus repository AST test rejecting broker order method calls; mocked provider tests only |
| Modes and source failure | PASS | Explicit demo/live/replay/paper, no silent synthetic fallback; stale/missing/future bars and critical evidence fail closed |
| Dynamic universe and weekly scan | PASS | EQ/active stock-option intersection, index exclusion, dated five-session features, progress/resume and future/missing-session tests |
| Multi-timeframe confirmation | PASS | Exact completed 5/15/60-minute grouping, warmup, early-session hourly handling, MACD/EMA/RSI/ATR and freshness tests |
| Events and earnings workflows | PASS with partial source coverage | Calendar/version/review store, quarterly comparisons, dated estimates, conservative XML/inline-XBRL, four financial/price cases and event-study guards; unsupported documents unavailable |
| Derivatives and anti-chasing | PASS | Same-contract FUT OI, option baseline history, volatility heuristics, correct directional CE/PE, spot/option timestamp checks, remaining RR and independent liquidity gates |
| Seven-factor consistency | PASS | Shared primary API and configured weights for UI/reports/alerts; full replay explicitly freezes weights |
| Daily three-stock cap | PASS | Atomic SQLite across refreshes, restarts and concurrent writers; validated option bundle required; no recommended quantity |
| Telegram integration | PASS, mocked only | sendMessage request/outbox, sanitized failures, dedup and expiry tests; local credential/chat helper and explicit setup-test UI |
| In-app alerts | PASS implementation | Ten-second fragment while dashboard is open; persisted alert detail and daily count. No claim of mobile web push while PC is off |
| Scheduled twelve-section reports | PASS, simulated invocation | Premarket/intraday/BTST time/calendar guards, shared source refreshes and twelve sections; actual Windows tasks unverified |
| Underlying/options replay | PASS, fixtures only | Next tradable timestamp, actual quote schema/depth/lot/cost checks, no fake option history, unresolved exits retained, artifacts saved |
| Full-model/train-test evaluation | PASS framework | Point-in-time snapshots, captured universe, shared cash, subsequent quotes, future-evidence rejection, train-only selection and default comparator; empirical validation BLOCKED |
| Local experimental ML/journals | PASS framework | Purged labels, chronological evaluation, majority comparator and synthetic-model live rejection; journal analysis excludes invented/manual hypothetical outcomes |
| Paper lifecycle | PASS | Immutable event log, pending/open/partial/closed/cancelled, whole lots, fees, balances, stops, restart and double-close tests |
| Workspace concurrency | PASS | Cross-process OS lock and atomic writes; concurrent full workflows excluded; Windows lock branch not executed here |
| Returns Wealth public comparison | PARTIAL research | Public-source feature comparison completed; inaccessible/proprietary internals, audited performance and registration cannot be certified |
| Clean extracted release | PASS | Independent clean venv: 183 tests passed in 19.10s from extracted 4.0.2 ZIP; compilation and pip check passed; validation/extracted-tests-402.txt |
| ZIP integrity / manifest / exclusions | PASS | ZipFile.testzip; per-file SHA-256 manifest; final artifact verification and private source/data exclusions; validation/package-402.json |

## Telegram diagnostic repair in 4.0.2

Tests cover missing/malformed saved tokens, distinct HTTP errors, timeout/network failures, webhook status without modification, empty versus discovered updates, provider error redaction, .env/environment precedence, safe command-line failures and local UI save/discovery behavior. A focused Chromium test verified secret input clearing and distinct mocked HTTP 401 feedback with no token visible in the page. See validation/browser-402.json and telegram-diagnostics-402.png. No real user bot credentials were accessed or messages sent. The actual user's Windows network, token validity and phone delivery remain BLOCKED until the local connection check/setup test is run.

## Added five-session paper-trial acceptance

The new local live-quote paper runner has mocked tests for five calendar-aware sessions, subsequent-quote entry, restart/day-cap dedup, fresh quotes, premium/stock/session exits, missing-exit handling, pause/flatten, changed-baseline entry blocking, outage redaction and credential-free review exports. The full suite now has 183 tests. The original broker order deny checks include the new module. Paper account provenance now distinguishes manual hypothetical, historical-quote and live-quote simulations. Exact pricing remains simulated and sampled; minute polling does not establish intra-minute touch order or real executed prices.

No trial has been armed or run against actual market data here. The user's PC must configure/enable it, register tasks, renew Zerodha login and share review exports for daily chat analysis. The first five sessions allow at most 15 signal attempts, with no automatic promotion to real money. See DAILY_ROUTINE.md for the morning/evening checklist.

## Source and performance requirements still partial

Automatic NSE schedules, issuer filings and supported structured financial disclosures are integrated. This does not establish complete coverage of every BSE/company IR calendar, conference call, guidance PDF, policy event, analyst estimate or financial taxonomy. Additional official ICS/CSV sources and reviewed structured imports are supported; unsupported documents do not become invented numbers. Macro discovery and free GIFT/global feeds may be delayed or blocked.

All eligible stocks receive first-stage daily/weekly analysis. Expensive futures, option-chain, intraday and financial refreshes are bounded to ten screening candidates per cycle. Broad weekly lists are research products; only fully checked candidates can generate alerts. Fewer than three eligible alerts, including zero, is valid. First quote capture cannot establish option-OI change.

The full seven-factor replay and training-only weight-selection framework is implemented. The starting weights, IV heuristics, extension rules and fixed option-replay stop/target remain unvalidated hypotheses. Underlying backtest results do not establish option profitability. No real historical full-strategy return, hit rate, alpha, early-entry advantage or institutional buying identity is claimed. Forward capture/export is included to build auditable evidence with existing authorized data.

## Blocked live or empirical checks

| Check | Result | Needed to verify |
|---|---|---|
| Current Zerodha login and endpoint permissions | BLOCKED | Local daily login and independent readiness on user's PC; no current credentials available here |
| Real NSE/market-feed completeness and freshness | BLOCKED | Actual authorized session and accessible official/free sources; fixture tests are insufficient |
| Telegram delivery to user's phone | BLOCKED | User-created bot, local token/chat ID, /start, explicit setup test and phone notification permission |
| Windows setup, task registration and unattended execution | BLOCKED | Run supplied setup/installer on Windows, inspect task history with PC awake/online/logged in |
| Actual historical seven-factor options/earnings results and weight refinement | BLOCKED | Authorized point-in-time universe, historical source states/options quotes/events or enough forward captures |
| Prior v0.5/private conversation/trading-journey review | BLOCKED | Unavailable source archive/conversations/real journals; no history was invented |

These are verification/data limitations, not requests for a paid data subscription, capital allocation or GitHub account. No credentials should be pasted into chat. The short unavoidable local setup is documented in SETUP_WINDOWS.md and NOTIFICATIONS.md.

Costs are editable estimates rather than a certified broker tariff. Special exchange sessions, exercise/physical-settlement accounting and broker execution are outside this implementation. The app claims neither SEBI registration nor legal compliance certification.
