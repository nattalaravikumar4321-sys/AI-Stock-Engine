# Paper-trading learning week — minimum one, target three — engine 4.0.8

## Project goal

Each trading day, actively aim for at least one filled stock-option paper trade, continue searching toward three different stocks, record outcomes after charges, and update a learning journal. One or two fills meet the daily minimum; three fills meet the preferred target. Pending or cancelled attempts do not count as fills. The same account and history are retained. An expired, flat campaign can be renewed for the current forward week; weekdays and official holidays are handled explicitly.

The workflow ranks the eligible daily stock universe, collects charts and derivatives for one shared candidate list, and keeps ten leading candidates plus a rotating research sample within a 20-stock deep-research budget. This keeps looking beyond the same initially ranked names. Stocks outside a cycle's collection list are not claimed to have received full deep checks in that cycle.

## Admission policy

The default is **fully qualifying stocks only**. They must pass the existing setup, source, event, price, liquidity and risk checks. If no qualifying entry fills before the cutoff, the dashboard flags the missed minimum and records the blockers. One or two fills are shown as minimum met, while the system continues searching toward three until the cutoff. It does not fabricate prices or label failed checks as passed.

**Qualified first, then exploratory** is a separate option under Trial controls. It requires an explicit acknowledgement and a recorded new phase while the account has no open or pending positions. After 10:15 IST it may fill remaining paper slots with clearly labelled exploratory tests. Those are not called qualifying stock recommendations. Source freshness, live quote, liquidity, event, price-extension, virtual-cash and risk-level checks still apply. Qualified and exploratory outcomes are reported separately.

## Daily execution and learning

1. Complete the local Zerodha login. Keep the PC awake and online.
2. Automatic research keeps searching. The dashboard shows three slots, admission status and progress toward the one-fill minimum and three-fill preferred target.
3. Entries use a subsequent valid observed ask; exits use valid observed bids. A failed/cancelled attempt is not counted as a trade. A bounded retry or another candidate may use the remaining slot.
4. One whole lot per position, three different filled stocks per day. Pending entries reserve slots and virtual cash. Earlier-session unresolved exposure blocks new entries until it resolves.
5. The existing 20% premium stop, 40% target, stock-level exits, 15:10 entry cutoff and 15:20 flatten attempts remain. The daily cap does not allow a fourth trade after an early loss or win.
6. After 16:00 IST, save results and readable learning notes. Telegram summary delivery is attempted when opted in. Download the daily review to inspect/export the evidence.
7. The learning journal records losses, wins, data gaps, unfinished exits and missed targets. Findings and questions remain separate from trading-rule changes. Later revisions retain earlier review records.

At week end, compare charges, completed outcomes, drawdowns, data reliability, unfinished exits, and qualified versus exploratory performance. Results support a separate decision about further paper testing and real investing. The app never enables real broker orders automatically.

## Install this one consolidated behavior update

1. Download and extract the **AI-Stock-Engine-4.0.8** update to a separate folder.
2. Open the extracted folder and double-click **INSTALL_LEARNING_WEEK.cmd**. It updates the existing **C:\AI-Stock-Engine** installation; no commands need to be pasted.
3. Run `INSTALL_UPDATE_4_0_8.cmd`, wait for the success message, then refresh the dashboard. Confirm **engine 4.0.8 · Learning week** in the sidebar.

The 4.0.8 updater preserves the existing local ledger, credentials and data. It migrates a recognized 4.0.7 baseline and schedules the next verified campaign only after the prior campaign has ended and all paper positions are resolved. Existing trade history is never rewritten, and real broker orders remain disabled.

If installation refuses, keep the message and the existing project. Do not reset or remove the paper account. The installer checks compatibility locally; ChatGPT does not access or operate your PC.

Windows installer execution needs verification on the user's PC. Automated offline tests verify paper entry/exit paths, accounting, daily targets, shortfalls, policy labels, learning revisions and migration guards. Test fixtures are not evidence that the user's live PC has already traded.

## This policy update

The prior admission choice is preserved, including a previously acknowledged exploratory policy. The daily minimum does not relax qualification, freshness, liquidity, risk or virtual-cash checks. An entry fill meets the activity minimum even if its outcome later loses money; daily participation and profitability are separate measurements.
