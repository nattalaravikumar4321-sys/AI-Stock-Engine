# Daily routine — three-stock learning week

## Every morning

1. Turn on your PC and connect to the internet. Keep Windows logged in, awake and online during the trading session.
2. Open the **AI Stock Engine** desktop shortcut if the dashboard did not open at Windows login.
3. Complete the local Zerodha login. Logging into the mobile broker app alone does not renew this project’s access token.
4. Open **Overview / Readiness**. Check that the automatic panel has a recent update and shows no login or connection issue. Live display is selected automatically when the installed automatic mode is enabled.

**No daily PowerShell commands or repeated ZIP installations are needed after setup.** The working installation is **C:\AI-Stock-Engine**. Downloads contains release files; it is not the working data folder. The dashboard is **http://127.0.0.1:8502**.

Connection checks confirm access. Quote freshness and trade eligibility are separate checks. Before the regular market opens, the “Market closed” label can be normal. A saved “Configured” trial does not prove that its process is currently running; use the automation timestamp.

## During the day

- **Automatic paper trial** shows current activity, positions and the saved trading rules.
- **Top Three** shows ranked research candidates. “Waiting” means entry checks have not all passed. Scores are evidence scores, not win probabilities. The daily minimum is one actual paper entry fill, with a preferred target of three. A missed minimum is flagged for review with qualification, data and execution blockers. Unqualified entries are not labelled qualified.
- **Live Scanner** is optional manual research. The automatic supervisor performs scheduled scans after login.
- **Paper Trading** is a separate manual practice account. Manual examples do not appear in the automatic trial balance. **Performance & Logs** lets you select the account you want to review.

Keep the PC running and online. Closing a browser tab alone does not stop the background supervisor. Shutting down or logging out stops local processes. Sleep and network loss can interrupt checks and leave exits unresolved.

## Schedule (IST)

| Time | Local automatic task |
| --- | --- |
| 08:00–09:05 | Provisional pre-market research |
| 09:05–09:15 | Opening research refresh |
| From 09:35 | Regular research checks, subject to data availability |
| From 09:20 | Regular paper-position quote checks |
| 14:45 | Later-session / overnight-risk research |
| 15:10 | New-entry cutoff |
| From 15:20 | Attempts to close at valid observed quotes |
| After 16:00 | Save the daily paper review and attempt opted-in notifications |

Scheduled windows depend on the official trading calendar, configured trial dates, a valid local token and available data. A missed run is not proof that research or an exit occurred. Do not re-enable the old six scheduled jobs after automatic supervisor setup; that can duplicate work.

## After 16:00

Open **Paper Trial & Daily Review** or choose **Automatic paper trial** under **Performance & Logs**. Review open positions, pending entries, completed trades, data issues and realized profit/loss after estimated charges. A partial exit is an exit event but may not be a completed trade.

Use **Download daily review** to export the evidence for review in chat. Telegram paper messages and the daily summary are attempted only when delivery is enabled and the connection is working. Saved Telegram credentials are separate from confirmed phone delivery.

## If something needs attention

- **Login needed:** complete the local Zerodha login and wait for the next permitted check.
- **Old or unavailable automation update:** open the desktop shortcut; check internet and Windows sleep settings.
- **Missing or unreadable information:** the dashboard shows “Not available” and an explanation. Do not reset the paper account to make the message disappear.
- **Waiting candidates:** expand their explanation. No trade should be forced through missing checks.
- **Unresolved positions:** keep the local automation running while valid regular-session quotes are available. Exit times are attempts, not guaranteed fills.

Each session has a minimum of one filled stock and a preferred target of three different stocks. The engine keeps searching after the first fill until the cutoff. Results and learning notes are saved after the session, including missed targets and losses. A five-session experiment with virtual money is not proof of profitability. The rules remain frozen for comparable results: one whole lot per entry, up to three different stocks per day, a 20% premium stop and a 40% target, with the existing stock-level checks and exit rules. It does not automatically switch to real-money trading.

## Results and learnings

Use the three-slot daily plan and the weekly progress panel. The readable learning review records the setup, admission class, observed entry/exit, costs, result and issues for review. It saves a revisioned local learning journal; it does not rewrite thresholds automatically. Review the week's qualified and exploratory results separately before deciding the next step for real investing.
