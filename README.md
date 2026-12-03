# Current release: 4.0.8 — simplified morning dashboard

The primary application now has three clear areas: Dashboard, Paper Trading and Settings. The Dashboard combines verified morning-analysis progress, the fresh session Top Three and automatic paper-trading status. Telegram remains the default Settings screen, while specialist research and backtesting tools remain available under Settings → Technical tools. Credentials, Telegram settings, paper history and broker read-only safeguards are preserved.

For the 23 November 2026 implementation review, remaining gaps and December roadmap, read [STRATEGY_REVIEW_2026_11_23.md](STRATEGY_REVIEW_2026_11_23.md). Install with the one-click learning-week updater and follow [LEARNING_WEEK.md](LEARNING_WEEK.md). Current market monitoring and paper simulation remain local; actual-money broker orders are disabled. Native Windows acceptance and actual forward results still require verification.

# Three-stock paper-trading learning week — engine 4.0.4

## Project goal

Each trading day, actively find and track three different stock-option paper entries, record their outcomes after charges, and update a learning journal. The daily objective is three observed entry fills, rather than simply listing three research candidates. The configured week's dates and existing history are retained.

The workflow ranks the eligible daily stock universe, collects charts and derivatives for one shared candidate list, and keeps ten leading candidates plus a rotating research sample within a 20-stock deep-research budget. This keeps looking beyond the same initially ranked names. Stocks outside a cycle's collection list are not claimed to have received full deep checks in that cycle.

## Admission policy

The default is **fully qualifying stocks only**. They must pass the existing setup, source, event, price, liquidity and risk checks. If fewer than three entries become possible, the dashboard flags the missed daily target and records the blockers. It does not fabricate prices or label failed checks as passed.

**Qualified first, then exploratory** is a separate option under Trial controls. It requires an explicit acknowledgement and a recorded new phase while the account has no open or pending positions. After 10:15 IST it may fill remaining paper slots with clearly labelled exploratory tests. Those are not called qualifying stock recommendations. Source freshness, live quote, liquidity, event, price-extension, virtual-cash and risk-level checks still apply. Qualified and exploratory outcomes are reported separately.

## Daily execution and learning

1. Complete the local Zerodha login. Keep the PC awake and online.
2. Automatic research keeps searching. The dashboard shows three slots, admission status and progress toward three actual entry fills.
3. Entries use a subsequent valid observed ask; exits use valid observed bids. A failed/cancelled attempt is not counted as a trade. A bounded retry or another candidate may use the remaining slot.
4. One whole lot per position, three different filled stocks per day. Pending entries reserve slots and virtual cash. Earlier-session unresolved exposure blocks new entries until it resolves.
5. The existing 20% premium stop, 40% target, stock-level exits, 15:10 entry cutoff and 15:20 flatten attempts remain. The daily cap does not allow a fourth trade after an early loss or win.
6. After 16:00 IST, save results and readable learning notes. Telegram summary delivery is attempted when opted in. Download the daily review to inspect/export the evidence.
7. The learning journal records losses, wins, data gaps, unfinished exits and missed targets. Findings and questions remain separate from trading-rule changes. Later revisions retain earlier review records.

At week end, compare charges, completed outcomes, drawdowns, data reliability, unfinished exits, and qualified versus exploratory performance. Results support a separate decision about further paper testing and real investing. The app never enables real broker orders automatically.

## Install this one consolidated behavior update

1. Download and extract **AI-Stock-Engine-4.0.4-Learning-Week.zip** to a separate folder.
2. Open the extracted folder and double-click **INSTALL_LEARNING_WEEK.cmd**. It updates the existing **C:\AI-Stock-Engine** installation; no commands need to be pasted.
3. Wait for the success message, then refresh the dashboard. Confirm **engine 4.0.4 · Learning week** in the sidebar.

The update requires the known 4.0.3 release or the identical 4.0.4 release and an existing trial ledger. If there are open or pending positions, it refuses installation and leaves the old automation in place to manage them. It pauses new automatic jobs, waits for active jobs to finish, rechecks positions, backs up code and configuration, then restarts only this project's supervisor/dashboard. Windows startup, credentials, ledger events, dates and paused/enabled state are preserved. Earlier trades are retained as their original phase; no past fills are added or relabelled.

If installation refuses, keep the message and the existing project. Do not reset or remove the paper account. The installer checks compatibility locally; ChatGPT does not access or operate your PC.

Windows installer execution needs verification on the user's PC. Automated offline tests verify paper entry/exit paths, accounting, daily targets, shortfalls, policy labels, learning revisions and migration guards. Test fixtures are not evidence that the user's live PC has already traded.
