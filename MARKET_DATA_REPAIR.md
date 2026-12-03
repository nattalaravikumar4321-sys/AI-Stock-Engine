# Engine 4.0.3 — market-data and Windows scheduling repair

The user's 16 November diagnostic export showed 218 daily stock scans, five market-index series and thirteen sector series loaded successfully. All ten attempted futures-history requests and all ten five-minute history requests failed with InputException. Option quote calls worked for the enriched candidates. This is an earlier snapshot, not a current recommendation or a record of subsequent task execution.

## Reproduced and repaired

1. Kite's installed Python SDK formats only exact datetime.datetime values. The application passed pandas Timestamp values to futures/intraday history calls. A no-network capture of the actual SDK showed those values reaching its HTTP parameters with timezone suffixes and fractional seconds. The read-only broker boundary now converts positional and named from/to dates to IST strings in the accepted yyyy-mm-dd HH:MM:SS format. No order methods are exposed. Real broker verification is still required after installation.
2. The old NSE equity-stockIndices membership endpoint returned 404 during investigation. Stock-to-sector associations could remain empty even when all sector price series loaded. Membership collection now uses official NSE archive constituent CSVs with an official Nifty Indices fallback, validates schema/equity series/symbols, records provenance and preserves deterministic overlap priority. All twelve primary CSVs returned valid headers in development. Unmapped stocks retain UNKNOWN. Source health now separates membership coverage from sector price availability.
3. The original task XML omitted battery settings, allowing Windows defaults to block starts/stop tasks on battery, and disabled missed starts. The installer explicitly removes those battery restrictions and allows missed starts, retaining network/login/single-instance/time-window controls. Scheduled jobs use pythonw.exe to suppress future console windows. Helpers update existing conditions/actions while retaining triggers and principals. Actual Windows execution still needs local verification.

## Paper-trial baseline

This release changes version and protected code fingerprints. Scoring weights, thresholds, premium stops/targets, fees and entry/exit timing are unchanged. The current trial does not become a +10-point strategy.

The repair utility updates a recognized 4.0.2 baseline ONLY if its immutable ledger contains no trade events. It backs up the old configuration, records from/to versions and fingerprints, and retains session dates, enabled/paused state, virtual balance, rules and observations. Unknown baselines or any trade event cause refusal without modifying the baseline; new entries remain blocked while existing exit management must continue. No trades or losing records are erased.

## Apply on Windows

1. Let running scans/tasks finish. Stop the dashboard using Ctrl+C in its PowerShell window.
2. Download and extract AI-Stock-Engine-4.0.3.zip into Downloads, separately from the installed project. Open the inner folder containing apply_market_data_repair.ps1; type powershell in File Explorer's address bar.
3. Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\apply_market_data_repair.ps1" -Target "C:\AI-Stock-Engine"
```

The revised updater backs up task definitions, pauses future scheduled launches and checks the running-instance API until active jobs finish (maximum 25 minutes). It does not forcibly stop jobs. On failure/timeout it restores the previous enabled tasks; after successful autopilot installation the legacy jobs remain disabled. It makes the source-code backup, preserves .env/.access_token/.venv/certificates/data, checks module imports, performs the restricted empty-trial migration, and updates existing scheduler conditions/actions. It does not install absent tasks. A populated or unknown trial requires review, not a silent reset.

4. Start the dashboard:

```powershell
cd C:\AI-Stock-Engine
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run .\dashboard.py --server.address 127.0.0.1 --server.port 8502
```

5. Select LIVE_READ_ONLY. Run the full-universe scan with context/events/derivatives/timeframe confirmation enabled. Verify source health, membership coverage, actual intraday bars, futures history and quote timestamps. Insufficient history, disagreement, stale quotes and rejected setups must continue to produce WAIT.
6. Confirm baseline_matches=true before expecting paper entries. Verify scheduled LastRunTime/results and saved report timestamps on Windows. Full-strategy profitability, complete source coverage and other acceptance gaps remain unverified.

## Optional automatic five-session operation

Read AUTOMATIC_PAPER_TRIAL.md. Add -EnableAutopilot -EnableTelegram to the one-time repair command to install Startup/Desktop shortcuts and the local supervisor. This replaces the six separate legacy jobs with one supervised scheduler and adds opt-in PAPER event/daily-summary messages. No daily shell commands are then required.
