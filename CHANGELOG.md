# 4.0.7 — 29 November 2026

Adds historical strategy-governance status, current-session-only Top Three cards, non-trading-day handling, a loss-to-stop paper risk budget, and a real-data morning intelligence control centre. The full historical audit remains a failed profitability gate; strategies stay experimental paper-only and real broker orders remain disabled.

# 4.0.6 — 23 November 2026

Forward campaign renewal with calendar-aware dates and retained history; sourced 2026 holidays; prospective 0.15% option-sale STT cost phase; observation-only candidate; campaign comparisons, detailed journal and readable exports; strategy review and December readiness milestones. Existing selection thresholds, premium stop/target and paper-only broker boundary remain.

# Changelog

## 4.0.2 UI1 — presentation update

Adds the approved interface and bundled fonts, dashboard/setup cards, overview shortcuts, shortlist cards, readable tables and responsive styles. Separates closed-market/calendar-needed labels and keeps readiness summaries aligned with data mode. No protected research/Telegram/paper/scheduler implementation changed; engine VERSION and strategy fingerprint remain 4.0.2-compatible. Upgrade now copies static assets and the presentation-only Streamlit config, preserving local secrets/data. See DESIGN_UPDATE.md.

## 4.0.2 — actionable Telegram setup diagnostics

Fixes chat discovery swallowing token/network/API errors as an empty chat list. Adds explicit saved-field indicators, getMe identity validation, webhook/conflicting-poller checks, HTTP/network/timeout/empty-update statuses, a link to the verified bot, and a secret-safe local diagnose_telegram.py command. Saved local Telegram values take precedence over stale inherited environment values. Credentials are validated, trimmed and cleared from input fields after saving. No raw provider errors, webhook URLs, message text or bot tokens appear in diagnostics. No webhook is changed or message sent by a connection check. Setup-send failures now show a fixed safe explanation and HTTP status. The actual user-PC connection still requires local verification.

## 4.0.1 — five-session local paper trial

Adds a separate opt-in paper trial, one-minute scheduled quote polling, subsequent-observation fills, stock/premium/time exits, three-stock/day cap and restart dedup, live-quote provenance, immutable event records and a daily review ZIP. Freezes the trial baseline/weights; changed versions block new entries while valid exits remain managed. Adds a pause/flatten control and DAILY_ROUTINE.md. Daily review exports contain source observations, failures, costs and unresolved positions; no credentials. The system never activates real orders or treats a one-week sample as validated profitability. Windows registration, local Zerodha access and actual market operation remain unverified.

## 4.0.0 — consolidated requirements implementation

Adds the missing five-session/relative-strength engine; completed hourly/MACD/four-timeframe analysis; corporate event calendar and version/review store; quarterly actuals/estimates/XBRL and results/price cases; futures OI, option history/realized volatility and forward dataset capture; global/macro/breadth/FINNIFTY context; the requested seven-factor pipeline; transactional three-stock/day alerts with Telegram and in-app polling; twelve-section reports and Windows task installer; experimental local ML/journal research; full-model quote replay and training-only weight evaluation. Preserves existing modules, legacy journal, optional capital tools and read-only execution boundary.

Corrects stale-alert expiry persistence, cross-process workspace writes, quote refresh ordering and primary score-configuration consistency. Adds source-failure, event availability, future leakage, option-direction, hourly freshness, daily-cap concurrency and integration regressions. Documents remaining local-data/live verification blockers individually. No profitable performance or complete public-feed coverage is asserted.

## 3.0.1

Consolidated earlier foundations, read-only options/risk/paper/replay workflows and initial release validation. Subsequent v0.6 requirements audit identified substantive missing capabilities; 4.0.0 implements those achievable additions. The earlier audit is retained in AUDIT.md as historical evidence, not the current acceptance report.
# 4.0.8 — 29 November 2026

- Replaces the crowded primary menu with Dashboard, Paper Trading, Telegram Settings and Advanced Tools.
- Makes the morning intelligence control centre the default screen and keeps the fresh Top Three and paper status on that screen.
- Preserves all specialist research and backtesting pages under Advanced Tools.
- Adds a one-step Windows updater with Python 3.12 verification, offline tests, recognized 4.0.7 trial migration and next-campaign scheduling.
- Keeps Telegram configuration, credentials, paper ledger/history and broker read-only protections intact.

