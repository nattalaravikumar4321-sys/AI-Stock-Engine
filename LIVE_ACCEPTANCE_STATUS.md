# Latest acceptance supplement — 16 November 2026 IST

Engine 4.0.3 adds the historical-date/official-membership repair and an optional local automatic-paper supervisor. Read ACCEPTANCE_4_0_3.md and AUTOMATIC_PAPER_TRIAL.md. Full project acceptance remains pending; no reliable profitability is established.

The user confirmed Monday 8/8 initial readiness, an enabled 16–20 November trial, and a manual 218-stock daily scan with zero scan failures. This did not imply complete downstream evidence: uploaded diagnostics showed ten futures and ten intraday InputException failures. A real-SDK serialization regression was reproduced and repaired offline. The old membership source returned 404 here and was replaced with validated official CSV routes. A supervisor/launcher and opt-in PAPER event/P&L notifications are implemented and tested; new local Windows/Kite/Telegram operation remains unverified until installed and observed.

The old OpenRefresh task had never run (267011). Its battery/missed-start restrictions were corrected by the user. The new optional supervisor replaces the old six jobs after the once-only setup; future ordinary operation requires local login and an awake/online PC, without daily shell commands. Desktop/Startup behavior must be verified locally. Existing entry/exit rules are unchanged.

The historical 15 November ledger below is retained as prior evidence; it does not certify the new native Windows workflow. Its 93 grouped checks cover the earlier audit scope and do not establish completion of all 16 master phases.

---

# Latest acceptance status — 15 November 2026, IST

Engine 4.0.2; UI build 4.0.2-ui1. This supplement incorporates the user's local setup evidence received AFTER release packaging. It supersedes older statements that no local Windows/Zerodha/Telegram setup evidence existed. The packaged acceptance report remains a record of its validation time.

**Final project acceptance: NOT YET MET.** The consolidated app is installed and initial data/notification setup is working. Final paper-trial validation can begin once the enabled trial and five session dates are confirmed. This is not a claim of reliable alerts or profitable real-money readiness.

## Current evidence

| Criterion | Status | Evidence / limitation |
|---|---|---|
| Automated suite | PASS in development/clean extracted environment | 185 tests; validation/ui1/pytest.txt and extracted-tests.txt. Full local Windows pytest output has not been observed |
| UI navigation / package | PASS in development | All 17 workspaces, desktop/laptop/mobile checks, fonts, manifest and strategy-preservation verification |
| Windows UI installation / launch | CONFIRMED BY USER SCREENSHOT | New design runs locally at 127.0.0.1:8502 |
| Official calendar loaded / accepted | CONFIRMED BY USER SCREENSHOT | Readiness calendar check PASS; full calendar contents not independently inspected here |
| Broker setup / tested endpoints | CONFIRMED BY USER SCREENSHOT | LIVE_READ_ONLY: calendar, profile, index LTP, F&O stock-option master, NSE equity master, historical candles, cash quote and option quote all PASS on Sunday 15 Nov. Response structure is separate from market-session freshness |
| Telegram token / settings | CONFIRMED BY USER SCREENSHOTS | Authentication succeeded, saved settings shown Ready |
| Telegram setup-message delivery | USER REPORTED WORKING | User stated “Its working now”; continuous delivery during the market session unverified |
| Windows scheduler registration | CONFIRMED BY USER SCREENSHOT | Six Installed messages: Premarket, OpenRefresh, Intraday, BTST, PaperQuotes, PaperReview. Registration does not establish actual unattended execution |
| Trial creation / enabled flag / session dates | NOT YET CONFIRMED | Latest overview showed Paper trial Pending; no subsequent trial settings screenshot or report was supplied |
| Fresh live end-to-end scan and qualified alerts | NOT YET VERIFIED | Must test valid-session data, complete source/indicator/option gates, timestamps, dedup, daily cap and delivery; zero qualified alerts may be valid |
| Paper lifecycle and daily export using actual observations | NOT YET VERIFIED LOCALLY | Need actual queued/fill/mark/stop/target/flatten records, costs and an exported review. Never force trades merely to test the pipeline; controlled fixture tests already cover mechanics |
| Complete corporate/earnings/macro coverage | PARTIAL | Supported official adapters and sourced imports work in tested paths; no exhaustive BSE/IR/call/PDF/consensus/calendar coverage claim |
| Full-strategy out-of-sample accuracy / profitability | BLOCKED BY DATA / UNVALIDATED | Framework and forward capture exist; actual sufficient point-in-time options/source datasets and empirical evaluation not supplied |
| Historical personal trading-journey analysis | BLOCKED BY UNAVAILABLE RECORDS | No unavailable earlier conversations or actual personal journals were invented |

## Requirement ledger

The same 93 grouped checks now contain **68 PASS, 20 PARTIAL, 5 BLOCKED**. V2 moved from BLOCKED to PARTIAL because local setup evidence is now available; fresh-session and unattended execution evidence remains outstanding. Counts are not a completion percentage. Other partially implemented coverage and data-dependent requirements have not been relabelled PASS merely because connection checks succeeded.

## Next acceptance work

1. Confirm the trial exists, enabled=true, five verified regular-session dates, matching baseline and virtual account. Task installation alone does not create a trial.
2. On the next verified NSE session, renew local Zerodha login, run readiness, verify scheduled task history and report timestamps. Verify quote freshness after open.
3. Inspect full research-cycle source coverage, weekly/sector/FUT/options/intraday evidence and legitimate WAIT/alert decisions. Missing data must remain visible.
4. Review observed paper fills/exits, fees, capital usage and unresolved positions; verify the daily-review export. Preserve all outcomes and version records.
5. Use the first five sessions for operational validation and evidence collection. At most 15 signal attempts is a small sample and does not establish reliable expectancy or justify an automatic move to real money.

No real orders are enabled. No user credentials were accessed or included in this report. This update changes documentation/evidence only; no application reinstall is required to read it.
