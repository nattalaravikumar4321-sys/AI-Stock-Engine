# Automatic five-session paper trial — 4.0.3

## Daily routine after the one-time installation

1. Open your PC and sign into your normal Windows account. Startup opens AI Stock Engine automatically. If Windows was already logged in or startup did not run, double-click the **AI Stock Engine** desktop shortcut. No PowerShell commands are needed daily.
2. When the local Zerodha login tab appears, complete authentication. The token is stored only on your PC. The supervisor checks for the saved login within approximately one minute. A successful broker login/endpoint check is separate from complete source coverage and trade qualification.
3. Keep the PC online and logged in. The supervisor requests that Windows stay awake during 07:30–16:15 IST while it is running. Keep the laptop plugged in and do not close its lid or shut it down; lid/administrator power policies may still suspend the PC.
4. Read the **Automatic paper trial** panel in the dashboard. It shows heartbeat, authentication requirement, current research stage, last research/paper/review activity and baseline status. Stale heartbeats are explicitly marked stopped/asleep. Inspect WAIT/source failures; zero trades can be valid.

## What is automatic

- Early premarket research from 08:00, and the 09:05 refresh. Starting late within a permitted window catches up that applicable job; it does not invent a missed historical report.
- Intraday research every five minutes from 09:35 through 15:20. Heavy research runs separately from quote polling; overlapping research jobs are prevented. The existing seven-factor rules and critical-data rejections remain in force.
- Observed-quote paper checks every minute from 09:20 through 15:25, with at most one quote job in flight. Missed intraminute touches cannot be reconstructed. Existing engine cutoffs, one-lot trial, three-stock daily cap and valid-quote rules are unchanged.
- One additional afternoon research job from 14:45, subject to workload and regular-session bounds.
- At/after 16:00, a daily review ZIP under data/paper_trial, including failures and unresolved exposure. The review does not require a functioning broker login after close.
- If opted in and the saved Telegram credentials work: stock research alerts, recorded PAPER fills/cancellations/exits, and a daily PAPER realized-P&L/unresolved-position summary. Messages label simulation and recorded timestamps. They do not represent real broker orders. Telegram timeouts/uncertain acknowledgements are not automatically resent; explicit rate-limit responses are retried after a delay. Delivery is not guaranteed during network/API failures.
- Restart recovery uses durable job keys and notification outboxes. Completed jobs are not routinely repeated; interrupted/failed jobs can retry in their current applicable window. Telegram/event deduplication remains durable.

## One week and preserved risk rules

The supervisor reads the existing five verified trial session dates. For the user's current configuration those are 16–20 November 2026. It does not create a second trial or change the virtual balance. After the five-session window, no new research entries are scheduled; existing unresolved positions can still receive paper quote/exit management during valid sessions. No real-money transition is implemented.

The preserved experiment uses a **20% premium stop and 40% target**, plus the existing stock-level/session exits. It has NOT silently changed to a +10-premium-point experiment. The ten-point research calculator remains available. No AI automatically rewrites weights/rules from this small sample.

## One-time upgrade and activation

Stop the old dashboard with Ctrl+C, extract the complete 4.0.3 ZIP separately, and open PowerShell in its inner folder. The revised updater pauses future legacy launches and waits for active scheduled jobs to finish before copying code; it does not forcibly stop a job. A timeout restores the previous enabled tasks. Run this one line:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\apply_market_data_repair.ps1" -Target "C:\AI-Stock-Engine" -EnableAutopilot -EnableTelegram
```

The repair creates a source backup, preserves credentials/environment/data, checks repaired modules, and performs an audited baseline update only for a recognized old trial with no trade events. Populated or unknown trial baselines are preserved for review; do not assume new entries are allowed if the updater reports that case.

The automation installer creates a desktop shortcut and Windows Startup shortcut, enables the local PAPER-only supervisor, and disables the old six scheduled jobs to avoid duplicate scheduling. Their XML definitions are backed up. With -EnableTelegram the existing local notification preferences are backed up and research/Telegram delivery is enabled; the bot token/chat ID are never changed or uploaded. No absent credentials are fabricated.

The launcher opens the local dashboard/login server and starts a single hidden supervisor. You do not need to keep the old console window open after this installation. Closing the browser alone does not stop the background processes; logging off/shutting down stops them. Use the shortcut to reopen the dashboard. A running process is not proof that all required data loaded or that a signal qualifies.

## Verification boundaries

Automated tests cover real-SDK timestamp serialization without broker requests, CSV fallback/validation, login gating, catch-up windows, job recovery, separate quote/research groups, paper event accounting/messages, notification deduplication and dashboard rendering. Actual Windows startup/lid behavior, fresh Kite histories and Telegram phone delivery from this release require local verification. Existing source/earnings/macro coverage and strategy-performance gaps remain open. ChatGPT does not independently monitor this PC between conversations. Daily review ZIPs can be shared in chat for analysis.
