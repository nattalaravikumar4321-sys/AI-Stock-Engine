# Windows setup and upgrade

No GitHub account is required. This release is a complete source tree, not individual replacement patches.

## Preserve your current installation

Stop Streamlit and the login server. Keep a private backup of `C:\AI-Stock-Engine`. Keep `.env`, `.access_token`, `.venv`, `certs/` and `data/` on your PC; do not send them to chat.

Extract the ZIP to a separate temporary folder. Open PowerShell there:

```powershell
powershell -ExecutionPolicy Bypass -File .\upgrade_windows.ps1 -Target C:\AI-Stock-Engine
cd C:\AI-Stock-Engine
powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1
```

`ExecutionPolicy Bypass` applies only to that PowerShell process. Inspect scripts first. The upgrade backs up existing source/tests, copies the consolidated release, and does not delete local runtime directories or credentials. It does not automatically install anything until you run setup. Existing extra files are retained.

Setup creates a Python 3.12 environment **only if none exists**. Install Python 3.12 with its `py` launcher first for a new installation. An existing environment is preserved; dependency compatibility in a different Python version is not certified. If it cannot resolve the pinned requirements, create a separate Python 3.12 environment and keep the old one as a backup.

## Offline first

Visit `http://localhost:8501`. In OFFLINE_DEMO run Live Scanner, then Top Three. You should see up to three synthetic candidates with WAIT and explicit reasons. Run a synthetic underlying backtest using its checkbox. Paper Trading records are hypothetical; the new account screen lets you choose its simulated capital before creating it; ₹10,000 is only the initial form value. An existing account keeps its original balance/cost configuration. The Python `PaperLedger(path, initial_capital=...)` constructor can initialize a different new account; changing a constructor value never resets an existing account.

## Zerodha connection — local only

Keep the existing `.env`. For a new installation, copy `.env.example` to `.env` and edit keys **locally**. Tokens must never be shared. Configure the exact redirect URL in the Kite developer app and `.env`:

- Existing trusted certificates: keep `certs/localhost+1.pem` and `certs/localhost+1-key.pem`; default callback is `https://localhost:7180/`.
- Without certificates, the loopback HTTPS server uses an ephemeral self-signed certificate. The browser may require local certificate acceptance. A trusted local certificate is preferable.
- Plain HTTP is allowed only on loopback if your Kite app configuration accepts the matching `http://127.0.0.1:7180/` callback. Never expose this server publicly or disable TLS validation for outbound data requests.

```powershell
.\.venv\Scripts\python.exe login.py
# Open https://localhost:7180/login using your configured scheme/host.
# The callback is handled locally. Do not paste its URL into chat.
```

After login, run in another PowerShell window:

```powershell
cd C:\AI-Stock-Engine
.\.venv\Scripts\python.exe diagnose_zerodha.py
```

This separately checks profile, index LTP, equity/F&O masters, historical candles and cash/option quotes. It never prints profile identity, tokens or raw provider errors. A successful profile does not establish endpoint permissions or quote freshness.

In the dashboard select LIVE_READ_ONLY, run readiness, and fetch the official regular-session calendar. If NSE is unavailable, import the complete official holiday list using the documented JSON schema. Never treat the format example as a full calendar. Sector membership is fetched automatically from official free index constituents when missing; an official CSV import can override this mapping; unknown memberships remain gaps. Refresh the scanner, context, filings and completed intraday confirmations, then inspect option risk.

## Historical data

Underlying CSV: `date,open,high,low,close,volume`. Daily adjusted prices and historical universe selection must be checked against your authorized dataset. Use complete calendar coverage; an unverified calendar is explicitly reported as an approximation.

Options CSV: `timestamp,tradingsymbol,underlying,expiry,strike,option_type,lot_size,bid,ask,bid_qty,ask_qty,volume,oi,source`. The basic signal replay uses one contract; full seven-factor snapshot replay supports multiple contracts in one shared simulated cash account. Signals CSV: `available_at,tradingsymbol,direction` (BULLISH for CE, BEARISH for PE). Do not backdate a publication timestamp or use a revised chain as if it were available earlier. Historical quotes are not included in this release.

Backtest artifacts are saved in `data/backtests/<hash>/` with input, signal data if applicable, calendar, configuration, report and manifest. Reports retain unresolved option positions rather than inventing an expiry fill.

## Free feeds and phone notifications

No paid source beyond your existing authorized Zerodha subscription is required. For phone notifications follow NOTIFICATIONS.md to create a Telegram bot, save its token locally, discover your chat ID and send an explicit local setup test. In-app alerts poll while the dashboard is open. No phone delivery has been verified here.

Actuals CSV: `symbol,period_end,published_at,source_url,currency,basis,revenue,net_profit,eps`; estimates replace `published_at` with `available_at`. Basis/currency/period must match. Templates and optional source/weight JSON are under `examples/`. Only verified original facts can drive results confirmation; unsupported PDFs and missing consensus remain unavailable.

The full scanner uses free official calendars/filings/sector inputs, derives all weekly features, then deeply researches at most ten candidates. Enable the full-research checkbox for the complete workflow. First quote capture has no OI-change baseline; later valid captures can supply it. Historical data can be collected forward automatically; export source snapshots and observed option quotes from Settings & Alerts. No past data is fabricated.

## Optional scheduler

Nothing runs in the background by default. After local login/calendar/setup, configure Settings & Alerts and install tasks explicitly:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_scheduler.ps1 -EnableTelegram
# Omit -EnableTelegram for local alerts only. Saved app preferences take precedence.
# To remove:
powershell -ExecutionPolicy Bypass -File .\install_scheduler.ps1 -Remove
```

Tasks use 08:00/09:05, five-minute regular-session refreshes from 09:35 and 14:45 BTST, with explicit +05:30 IST offsets. They run only while the installing Windows user is logged in and the PC is awake/online. Job locks prevent overlapping full cycles. Check Task Scheduler Last Run Result/history locally; installation and Windows execution have not been run in this Linux environment. Token renewal still requires local Zerodha login.

One-shot commands remain available: `scheduled_report.py premarket`, `intraday`, `btst`, optionally `--alerts --telegram`. They refuse invalid workflow windows, unknown calendars and non-trading days. Reports are stored under `data/reports/`. A full report and alerts use the same configured primary ranking API as the UI. No real orders are possible.

## First five-session paper trial

Upgrade to 4.0.1 and follow DAILY_ROUTINE.md. Create the separate trial in **Paper Trial & Daily Review**, select the verified first session, then install tasks with `-EnablePaperTrial`, optionally `-EnableTelegram`. The trial account uses virtual money and does not replace the original paper journal. Each morning renew the project token and run readiness before 08:00; each evening export/share the review. No live trading is enabled after the trial.

## 4.0.2 Telegram repair

Upgrade from the newly extracted 4.0.2 source folder using upgrade_windows.ps1 with your existing project folder as Target. Stop/restart Streamlit around the upgrade; local .env, tokens, data and environment are preserved. Requirements are unchanged. Settings & Alerts now has **Check Telegram connection (no messages sent)**, distinct saved-field indicators and safe diagnostic statuses. See NOTIFICATIONS.md; the old generic “No chat IDs” did not identify a root cause.

Version changes deliberately invalidate a previously armed paper-trial app baseline. Complete Telegram setup and this update before creating the new trial. Existing trial records are preserved; do not erase or backdate them if a baseline change is reported.

## 4.0.2 UI1 design update

Use DESIGN_UPDATE.md for the complete UI release and exact upgrade command. It includes fonts, assets and .streamlit/config.toml. The engine VERSION and strategy fingerprint stay at the existing 4.0.2 baseline, so this design-only update does not invalidate an armed 4.0.2 paper trial. Broker, Telegram and paper state remain local.
