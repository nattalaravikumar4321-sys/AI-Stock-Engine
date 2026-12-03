"""Read-only presentation of research records. Never changes selection or trial rules."""

from __future__ import annotations

import math
import json
import re
from datetime import date, timedelta
from html import escape
from numbers import Real
from pathlib import Path

import pandas as pd

from contracts import IST, required_timestamp, timestamp

MISSING = "Not available"
LABELS = {
    "brokerage_per_order": "Brokerage per order (₹)", "exchange_rate": "Exchange charge rate (fraction)",
    "sebi_rate": "SEBI charge rate (fraction)", "gst_rate": "GST rate (fraction)",
    "stamp_buy_rate": "Stamp duty on buys (fraction)", "stt_sell_rate": "STT on sells (fraction)",
    "slippage_bps": "Slippage allowance (basis points)",
    "sample_size": "Completed trades", "daily_observations": "Checks recorded today",
    "daily_quote_observations": "Paper quotes recorded today", "daily_data_failures": "Paper data issues today",
    "daily_exit_count": "Exit events today", "daily_closed_net_pnl": "Realized profit / loss today",
    "net_realized_pnl": "Realized profit / loss", "current_equity_estimate": "Estimated account value",
    "cash": "Available virtual cash", "capital_in_use": "Virtual capital in use",
    "open_positions": "Open positions", "hit_rate": "Winning trade rate",
    "hit_rate_wilson_95": "95% interval for winning trade rate", "expectancy": "Average profit / loss per trade",
    "profit_factor": "Profit factor", "max_drawdown_pct": "Largest account decline (%)",
    "as_of_utc": "Data as of", "checked_at_utc": "Last checked", "at_utc": "Recorded at",
    "quote_timestamp": "Quote time", "baseline_matches": "Trading rules verified",
    "provenance": "Data origin", "closed_trade_sample": "Completed trades to date",
    "marks_complete": "All positions have a saved price", "app_version": "Engine version",
    "trade_id": "Position reference", "tradingsymbol": "Contract", "remaining": "Quantity remaining",
    "realized_pnl": "Realized profit / loss", "unrealized_pnl": "Unrealized profit / loss",
    "entry_fee": "Entry charges", "exit_fees": "Exit charges", "price": "Price",
    "oi": "Open interest", "ltp": "Last traded price", "iv_pct": "Implied volatility (%)",
    "token_saved": "Bot token saved", "chat_id_saved": "Telegram chat saved",
    "token_valid": "Bot token verified", "http_status": "Connection response",
    "pnl": "Profit / loss", "net_pnl": "Net profit / loss", "stop": "Stop premium",
    "target": "Target premium", "entry_ask_reference": "Entry premium reference",
    "target_bid_reference": "Target premium reference", "premium_stop_reference": "Stop premium reference",
    "required_premium_move_pct": "Required premium move (%)",
    "conditional_break_even_win_rate_pct": "Break-even winning rate (%)",
    "estimated_net_target_pnl": "Estimated target profit after costs",
    "estimated_stop_loss": "Estimated loss at the stop",
    "premium_stop_fraction": "Premium stop", "premium_target_fraction": "Premium target",
    "SHORT_COVERING_PROXY": "Possible short covering", "LONG_BUILDUP_PROXY": "Possible long build-up",
    "PAPER_TRIAL_ONLY": "Paper simulation only", "WAIT": "Waiting for confirmation",
    "NOT_STARTED": "Not started", "NOT_CONFIGURED": "Not configured",
    "ZERODHA_LOGIN_OR_CONNECTION_REQUIRED": "Zerodha login or connection needed",
    "OFFICIAL_CALENDAR_REQUIRED": "Official trading calendar needed",
    "STOPPED_OR_PC_ASLEEP": "Automation is not responding",
    "WATCHING_SCHEDULE": "Waiting for the next scheduled check",
    "NO_SOURCE_REFRESH": "Source has not been refreshed",
    "NO_BASELINE": "No comparison available yet", "UNKNOWN": "Not confirmed",
    "NULL": MISSING, "NONE": MISSING, "UNAVAILABLE": MISSING,
    "RUNNING": "Running", "COMPLETED": "Completed", "IDLE": "Not running a manual scan",
    "PASS": "Passed", "FAIL": "Failed", "FAILED": "Failed", "BLOCKED": "Needs attention",
    "SENT": "Delivered", "SENDING": "Delivery not yet confirmed", "REJECTED": "Rejected",
    "RETRY_LATER": "Waiting to retry", "SUCCESS": "Completed", "PARTIAL": "Partially complete",
    "LIVE_READ_ONLY": "Live data · read-only", "OFFLINE_DEMO": "Demo data",
    "STATUS_UNAVAILABLE": "Status could not be verified",
    "TRADE WATCH": "Qualified for review", "ACKNOWLEDGED": "Reviewed; risk remains",
    "BLOCK": "Block this stock", "CLEARED_ROUTINE": "Reviewed as routine",
    "today": "Today", "tomorrow": "Tomorrow", "next7": "Next 7 days", "next30": "Next 30 days", "undated": "Date not confirmed",
    "CE": "Call (CE)", "PE": "Put (PE)", "STOPPED": "Not running",
    "CONNECTED": "Connected", "CONNECTING": "Connecting", "RECONNECTING": "Reconnecting",
    "FRESH": "Fresh", "STALE": "Out of date", "STALE_OR_MISSING": "Out of date or missing",
    "INSUFFICIENT_EVIDENCE": "Not enough evidence", "NO_DIRECTIONAL_PRICE_CONFIRMATION": "Price direction is not confirmed",
    "NOT_ATTEMPTED": "Not collected in this cycle", "NO_QUOTES_RETURNED": "Collection returned no quotes",
    "COLLECTED_COMPLETE": "Chart data collected", "COLLECTED_INCOMPLETE": "Chart data incomplete",
    "LATEST_COMPLETED_SESSION": "Previous completed session collected", "OBSERVED_QUOTES": "Option quotes collected",
    "QUALIFIED": "Fully qualified", "EXPLORATORY": "Exploratory paper test",
    "QUALIFIED_ONLY": "Fully qualified stocks only", "QUALIFIED_THEN_EXPLORATORY": "Qualified first, then labelled exploratory tests",
    "TARGET_REACHED": "Three entry fills recorded", "TARGET_SHORTFALL": "Daily target missed — review required",
    "MINIMUM_REACHED": "Daily minimum met — continue toward three",
    "MINIMUM_MISSED": "Daily minimum missed — review required",
    "SEARCHING": "Searching for usable entries", "UNFILLED": "No entry fill",
}
HIDDEN = {"strategy_fingerprint", "trial_id", "password", "api_secret", "access_token", "token", "bot_token"}


def label(key):
    key = str(key)
    if key in LABELS:
        return LABELS[key]
    value = re.sub(r"[_\s]+", " ", key).replace(" pct", " (%)").strip()
    value = re.sub(r"\b(utc|ist)\b", lambda m: m[0].upper(), value, flags=re.I)
    return value[:1].upper() + value[1:]


def read_display_file(path, expected=dict, default=None):
    """Tolerate absent files; report damaged ones without writing a replacement."""
    path = Path(path)
    fallback = expected() if default is None else default
    if not path.exists():
        return fallback, None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, expected):
            raise ValueError("Unexpected record shape")
        return data, None
    except (OSError, ValueError, TypeError):
        return fallback, "The saved information could not be read. Existing files are preserved; do not treat missing results as zero."


def friendly_error(exc):
    """Fixed messages keep provider payloads and Python exception names out of the UI."""
    from contracts import InputError
    if isinstance(exc, InputError):
        return str(exc)[:350]
    name = type(exc).__name__
    if name in ("TokenException", "PermissionException"):
        return "Sign in to Zerodha using the local login, then check your market-data access."
    if name in ("Timeout", "ReadTimeout", "ConnectionError", "NetworkException"):
        return "The data source did not respond. Check your connection and retry shortly."
    if name in ("JSONDecodeError", "ParserError", "UnicodeDecodeError", "EmptyDataError"):
        return "This file could not be read. Check the file type and required columns, then import it again."
    if name in ("FileNotFoundError", "PermissionError"):
        return "A required local file could not be opened. Check the installed project folder and its access permissions."
    return "This action could not be completed. Check the inputs and source status, then try again. Review the activity records if the issue continues."


def symbols_from_text(value, *, maximum=2500):
    """Reject malformed user input before sending a request; allow valid NSE punctuation."""
    from contracts import InputError
    result = list(dict.fromkeys(v.strip().upper() for v in str(value).split(",") if v.strip()))
    if len(result) > maximum or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9&.\-]{0,39}", v) for v in result):
        raise InputError(f"Enter up to {maximum} valid NSE symbols separated by commas, for example RELIANCE, INFY, M&M.")
    return result


def paper_entry_issues(symbol, contract, ask, lot_size, lots, cash, costs, stop=0, target=0):
    """Check form values before creating a persistent manual pending entry."""
    issues = []
    try:
        if len(symbols_from_text(symbol, maximum=1)) != 1:
            issues.append("Enter one NSE stock symbol.")
    except ValueError:
        issues.append("Enter one valid NSE stock symbol.")
    if not str(contract).strip():
        issues.append("Enter a contract name.")
    values = [numeric(v) for v in (ask, lot_size, lots, cash, stop, target)]
    if any(v is None for v in values) or ask <= 0 or lot_size < 1 or lots < 1 or int(lot_size) != lot_size or int(lots) != lots:
        return issues + ["Use a positive premium, whole lot quantities and a verified virtual balance."]
    if stop < 0 or target < 0:
        issues.append("Stop and target cannot be negative.")
    fill = ask * (1 + costs.slippage_bps / 10000)
    if stop and stop >= fill:
        issues.append("The stop premium must be below the estimated entry fill.")
    if target and target <= fill:
        issues.append("The target premium must be above the estimated entry fill.")
    turnover = fill * lot_size * lots
    if not math.isfinite(turnover):
        issues.append("The requested position value is too large.")
    elif turnover + costs.fee(turnover, "BUY") > cash:
        issues.append("The position and entry charges exceed the available virtual cash. Reduce the number of lots.")
    return issues


def numeric(value, *, count=False):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        return None
    if count and (value < 0 or int(value) != value):
        return None
    return int(value) if count else float(value)


def money(value):
    number = numeric(value)
    return MISSING if number is None else ("−" if number < 0 else "") + f"₹{abs(number):,.2f}"


def date_text(value):
    try:
        return date.fromisoformat(str(value)).strftime("%d %b %Y")
    except (ValueError, TypeError):
        return MISSING


def time_text(value):
    if not value:
        return MISSING
    try:
        result = timestamp(value)
        if pd.isna(result):
            return MISSING
        return result.tz_convert(IST).strftime("%d %b %Y · %I:%M %p IST")
    except (ValueError, TypeError, OverflowError):
        return MISSING


def value_text(value, key="", depth=0):
    if value is None or (isinstance(value, Real) and not math.isfinite(value)):
        return MISSING
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        if depth > 3:
            return "Detailed evidence available in the support export"
        return "; ".join(f"{label(k)}: {value_text(v, str(k), depth + 1)}" for k, v in value.items() if str(k).lower() not in HIDDEN) or MISSING
    if isinstance(value, (list, tuple)):
        return "; ".join(value_text(v, key, depth + 1) for v in value) or "None recorded"
    if isinstance(value, Real):
        if any(part in key.lower() for part in ("pnl", "capital", "cash", "equity", "fees", "turnover")):
            return money(value)
        if key == "hit_rate":
            return f"{value * 100:.1f}%"
        if key.endswith("_fraction"):
            return f"{value * 100:.1f}%"
        return f"{value:,}" if isinstance(value, int) else f"{value:,.4f}".rstrip("0").rstrip(".")
    if isinstance(value, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date_text(value)
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            return time_text(value)
        if value in LABELS:
            return LABELS[value]
        if re.fullmatch(r"[A-Z][A-Z0-9_]+", value) and "_" in value:
            return label(value)
        return value
    return str(value)


def readable_frame(data):
    """Keep original columns for filters/exports; format cells and headings for people."""
    frame = pd.DataFrame(data).copy()
    frame = frame.drop(columns=[c for c in frame if str(c).lower() in HIDDEN], errors="ignore")
    for col in frame:
        if frame[col].map(lambda v: isinstance(v, (dict, list, tuple))).any():
            frame[col] = frame[col].map(lambda v: value_text(v, str(col)))
        elif col.endswith(("_utc", "_ist", "_timestamp")) or col in ("at", "quote_timestamp", "created_at"):
            frame[col] = frame[col].map(time_text)
    return frame


def data_table(st, data, *, title=None, empty="No records available yet.", width="stretch", hide_index=True):
    if title:
        st.subheader(title)
    try:
        frame = readable_frame(data)
    except (ValueError, TypeError):
        st.warning("This saved table could not be read. The records have been preserved.")
        return
    if frame.empty:
        st.info(empty)
        return
    st.dataframe(frame, hide_index=True, width="stretch", column_config={c: st.column_config.Column(label(c)) for c in frame})


def render_performance(st, account, *, title="Account results"):
    account = account if isinstance(account, dict) else {}
    st.subheader(title)
    stat_cards(st, [
        ("Completed trades", count_text(numeric(account.get("sample_size"), count=True)), "Fully closed positions"),
        ("Open positions", count_text(numeric(account.get("open_positions"), count=True)), "Currently held positions"),
        ("Realized profit / loss", money(account.get("net_realized_pnl")), "Includes recorded partial exits and charges"),
        ("Estimated account value", money(account.get("current_equity_estimate")), "Uses saved prices, which may be stale"),
    ])
    if numeric(account.get("sample_size"), count=True) == 0:
        st.info("No completed trades in this account yet. A check or a pending entry is not a completed trade.")
    with st.expander("Detailed results & calculation notes"):
        details(st, account)


PAGE_HELP = {
    "Overview / Readiness": "Start here. Complete the local Zerodha login, check the automation panel, and keep Windows awake and online. Passing connection checks does not prove that quotes are fresh.",
    "Pre-Market": "Review market context before the session. These are research notes from completed data; they do not predict the opening price. Scheduled research is shown in the automation panel.",
    "Live Scanner": "Automatic scans do not require this manual button. Use a manual scan only when needed; completed results appear in Top Three. Missing inputs can leave every candidate waiting.",
    "Top Three": "These are ranked candidates. Waiting means the entry checks have not all passed. The evidence score measures the recorded research, not the chance of making a profit.",
    "Option Contract & Risk": "Choose a stock and refresh its option quotes. Review expiry, spread, available quantity and risk. The premium calculator is a hypothetical study; it does not change trial targets.",
    "Events & News": "Read the original company filing for material events. News headlines and aggregate institutional flows alone do not confirm a stock trade.",
    "Backtest": "Test historical data that you are authorized to use. Demo data explains the workflow; it cannot establish trading performance. Import instructions are available beside each upload.",
    "Paper Trading": "This is your separate manual practice account. Automatic five-session trades and results are under Paper Trial & Daily Review.",
    "Paper Trial & Daily Review": "Check positions, activity and results here. Keep the PC online through the scheduled review at 4 PM IST. Download the daily review when you want to share the evidence.",
    "Performance & Logs": "Choose which account to review. The automatic trial and manual practice account have separate balances and histories; their results are never combined.",
    "Weekly Momentum": "Compare five completed trading sessions. Strong or weak momentum is research context and does not by itself qualify a trade.",
    "Corporate Calendar": "Review dated company events. Acknowledging an event records that you read it; it does not remove earnings or gap risk.",
    "Earnings Research": "Compare sourced results and estimates. Missing estimates remain unavailable. Fundamental results and the observed share-price reaction can point in different directions.",
    "Market Environment": "Check the dates and availability of market and macro sources. A missing source is not a neutral or positive market signal.",
    "Model & Journal Research": "These are optional research tools. The local model does not automatically change your frozen trial rules. Journal analysis uses only the records you provide.",
    "Settings & Alerts": "Save credentials only on this PC. Check the bot connection, then use the labelled setup-test button if you want a test message. Saved settings alone do not confirm delivery.",
    "Advanced Data Sources": "Optional independent tools for deeper research. Their scans do not replace the unified Top Three entry checks or control the automatic paper trial.",
}


def page_help(st, page):
    with st.expander("How to use this page"):
        st.write(PAGE_HELP.get(page, "Review the data dates and source status before using results."))
        st.caption("Call (CE): option that can benefit from a rise. Put (PE): option that can benefit from a fall. Both can lose their premium. All project trades are simulated.")


def render_collection_coverage(st, state):
    from collection_plan import collection_coverage
    coverage = collection_coverage(state)
    if not coverage["cycle_id"]:
        return
    with st.expander("Which stocks received chart and option checks?"):
        st.write(f"{coverage['planned_candidates']} candidates selected from {coverage['eligible_stock_count']} scanned stocks for this research cycle.")
        st.caption("The same candidate list is used for both chart and derivatives collection. Other daily-scanned stocks are not claimed to have received these deeper checks this cycle.")
        rows = [{"Stock": r["symbol"], "Futures": value_text(r["futures"]), "Options": value_text(r["options"]), "Charts": value_text(r["charts"])} for r in coverage["rows"]]
        data_table(st, rows)
        st.caption("Collected data is separate from trade qualification. A source can be collected successfully while the entry setup remains unconfirmed.")


def details(st, data, title=None, depth=0):
    """Render nested API records as labelled fields, sections and readable tables."""
    if title:
        st.subheader(title)
    if data is None or (isinstance(data, (dict, list, tuple)) and len(data) == 0):
        st.info("No information recorded yet.")
        return
    if isinstance(data, dict):
        fields = [{"Detail": label(k), "Value": value_text(v, str(k))} for k, v in data.items()
                  if str(k).lower() not in HIDDEN and not isinstance(v, (dict, list, tuple))]
        if fields:
            st.dataframe(pd.DataFrame(fields), hide_index=True, width="stretch")
        for key, value in data.items():
            if str(key).lower() in HIDDEN or not isinstance(value, (dict, list, tuple)) or not value:
                continue
            with st.expander(label(key), expanded=depth == 0 and key in ("reasons", "validation_reasons")):
                if depth < 4:
                    details(st, value, depth=depth + 1)
                else:
                    st.write(value_text(value, str(key)))
    elif isinstance(data, (list, tuple)):
        if all(isinstance(item, dict) for item in data):
            frame = readable_frame(data)
            frame.columns = [label(c) for c in frame]
            st.dataframe(frame, hide_index=True, width="stretch")
        else:
            for item in data:
                st.markdown("• " + escape(value_text(item)))
    else:
        st.write(value_text(data))


def stat_cards(st, items):
    for column, (title, value, note) in zip(st.columns(len(items)), items):
        with column:
            with st.container(border=True):
                st.metric(title, value)
                if note:
                    st.caption(note)


def trial_summary(trial, report, today):
    """Validate display inputs without inferring fills or altering stored records."""
    trial = trial if isinstance(trial, dict) else {}
    report = report if isinstance(report, dict) else {}
    issues = []
    raw_sessions = trial.get("sessions")
    sessions = []
    if isinstance(raw_sessions, list):
        try:
            sessions = [date.fromisoformat(s) for s in raw_sessions]
        except (ValueError, TypeError):
            sessions = []
    count_valid = 1 <= len(sessions) <= 32 if trial.get("campaign_id") else len(sessions) == 5
    if not count_valid or sessions != sorted(set(sessions)):
        issues.append("Trial dates are missing or inconsistent. Review the saved configuration before relying on the schedule.")
        sessions = []
    if numeric(trial.get("virtual_capital")) is None or trial.get("virtual_capital", 0) <= 0:
        issues.append("The starting virtual balance is unavailable or invalid.")
    positions = report.get("positions")
    valid_positions = isinstance(positions, list) and all(isinstance(p, dict) and p.get("status") in ("open", "partial", "pending", "closed", "cancelled") for p in positions)
    if not valid_positions:
        issues.append("Position records are unavailable or incomplete. The number of open positions cannot be confirmed.")
    account = report.get("account_to_date")
    account = account if isinstance(account, dict) else {}
    open_count = sum(p["status"] in ("open", "partial") for p in positions) if valid_positions else None
    closed_count = numeric(account.get("sample_size"), count=True)
    account_open = numeric(account.get("open_positions"), count=True)
    if valid_positions and account_open is not None and account_open != open_count:
        issues.append("The account and position records disagree about open positions. Review the saved account before relying on this count.")
        open_count = None
    if valid_positions and closed_count is not None and closed_count != sum(p["status"] == "closed" for p in positions):
        issues.append("The completed-trade count does not match the position records. Results need review.")
        closed_count = None
    if not isinstance(trial.get("enabled"), bool):
        issues.append("The saved entry setting could not be verified.")
    def count(key):
        return numeric(report.get(key), count=True)
    for key in ("daily_observations", "daily_data_failures", "daily_quote_observations", "daily_exit_count"):
        if report.get(key) is not None and count(key) is None:
            issues.append(f"{label(key)} could not be verified.")
    return dict(
        sessions=sessions, enabled=trial.get("enabled") is True,
        dates_passed=bool(sessions and timestamp(today).date() > sessions[-1]),
        baseline=report.get("baseline_matches") if isinstance(report.get("baseline_matches"), bool) else None,
        open_count=open_count,
        pending_count=sum(p["status"] == "pending" for p in positions) if valid_positions else None,
        closed_count=closed_count,
        today_closed=numeric(report.get("daily_exit_count"), count=True),
        today_pnl=numeric(report.get("daily_closed_net_pnl")),
        checks=count("daily_observations"), quotes=count("daily_quote_observations"),
        failures=count("daily_data_failures"), issues=issues,
        positions=positions if valid_positions else [], account=account,
    )


def count_text(value):
    return MISSING if value is None else f"{value:,}"


def render_campaign_analysis(st, report):
    with st.expander("Campaign performance & trade journal"):
        summary = report["summary"]
        stat_cards(st, [
            ("Completed trades", str(summary["closed_trades"]), "This campaign's fully closed entry cohort"),
            ("Win rate", f"{summary['win_rate']:.0%}" if summary["win_rate"] is not None else MISSING, "Not a forecast; small samples can mislead"),
            ("Average net result", money(summary["expectancy"]), "Per fully closed trade, after recorded charges"),
            ("Realized drawdown", money(report["realized_drawdown_rupees"]), "Decline from recorded realized-exit peaks; excludes floating P&L"),
        ])
        st.write("Profit factor: " + (f"{summary['profit_factor']:.2f}" if summary["profit_factor"] is not None else "Not available: no losing closed trades"))
        st.caption("Compare like-for-like rows below. Policy phases and qualified/exploratory outcomes are kept separate.")
        groups = [{**r, "win_rate": f"{r['win_rate']:.1%}" if r["win_rate"] is not None else MISSING,
                   "net_pnl": money(r["net_pnl"]), "expectancy": money(r["expectancy"]),
                   "average_win": money(r["average_win"]), "average_loss": money(r["average_loss"]),
                   "recorded_charges": money(r["recorded_charges"])} for r in report["groups"]]
        data_table(st, groups, empty="No completed outcomes to compare yet.")
        st.subheader("Entry and exit journal")
        data_table(st, report["trade_journal"], empty="No actual paper entry fills recorded for these campaign dates.")
        st.caption("There is one active premium target in the current engine. Two-target exit behavior remains a separate validation task.")
        st.subheader("Recorded rejection checks")
        data_table(st, report["rejection_checks"], empty="No rejection checks available in today's saved observations.")
        st.caption(report["limits"])


def thirty_day_tracker(positions, trial, today):
    """Group actual automatic fills by IST entry date across the saved account."""
    start = today - timedelta(days=29)
    by_day = {}
    journal = []
    if not isinstance(positions, list):
        raise ValueError("Missing position history")
    for campaign in [trial, *trial.get("campaign_history", [])]:
        for session in campaign["sessions"]:
            day = date.fromisoformat(session)
            if start <= day <= today:
                by_day.setdefault(day, [])
    for p in positions:
        if p["mode"] != "SIMULATED FROM LIVE QUOTES" or p["status"] in ("created", "pending", "cancelled"):
            continue
        opened = required_timestamp(p["opened_at"]).tz_convert(IST)
        day = opened.date()
        if not start <= day <= today:
            continue
        status = p["status"]
        if status not in ("open", "partial", "closed"):
            raise ValueError("Unrecognized position state")
        net = numeric(p.get("realized_pnl")) if status == "closed" else None
        if status == "closed" and net is None:
            raise ValueError("Missing final result")
        outcome = {"open": "Open", "partial": "Partially closed"}.get(status)
        if status == "closed":
            outcome = "Win" if net > 0 else "Loss" if net < 0 else "Break-even"
        closed_at = required_timestamp(p["closed_at"]).tz_convert(IST) if status == "closed" else None
        row = {
            "Entry date": day.isoformat(), "Entry time (IST)": opened.strftime("%H:%M:%S"),
            "Stock": p["underlying"], "Contract": p["tradingsymbol"],
            "Entry type": value_text(p.get("paper_classification") or "LEGACY_QUALIFIED"),
            "Outcome": outcome, "Final exit (IST)": closed_at.strftime("%Y-%m-%d %H:%M:%S") if closed_at is not None else None,
            "Net P&L (₹)": net, "Strategy version": p.get("strategy_version"),
            "Policy phase": p.get("phase_id") or "Original baseline",
        }
        by_day.setdefault(day, []).append(row)
        journal.append(row)

    def results(trades):
        closed = [r["Net P&L (₹)"] for r in trades if r["Net P&L (₹)"] is not None]
        wins = sum(v > 0 for v in closed)
        return {"Filled": len(trades), "Open": len(trades) - len(closed), "Closed": len(closed),
                "Wins": wins, "Losses": sum(v < 0 for v in closed), "Break-even": closed.count(0),
                "Win rate (%)": 100 * wins / len(closed) if closed else None,
                "Net P&L (₹)": sum(closed) if closed else None}

    days = [{"Entry date": day.isoformat(),
             "Stocks entered": ", ".join(sorted({r["Stock"] for r in rows})) or "No fills recorded",
             **results(rows)} for day, rows in sorted(by_day.items(), reverse=True)]
    journal.sort(key=lambda r: (r["Entry date"], r["Entry time (IST)"]), reverse=True)
    return start, results(journal), days, journal


def render_thirty_day_tracker(st, trial, positions, today):
    with st.expander("30-day paper trade tracker"):
        try:
            start, total, days, trades = thirty_day_tracker(positions, trial, today)
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
            st.warning("The saved trade history could not be verified for this period.")
            return
        st.caption(f"{date_text(start)} – {date_text(today)} · Entries in the last 30 calendar days, grouped by date in India.")
        rate = total["Win rate (%)"]
        stat_cards(st, [
            ("Paper trades filled", str(total["Filled"]), f"{total['Open']} awaiting a final exit"),
            ("Winning trades", str(total["Wins"]), f"{total['Losses']} losses · {total['Break-even']} break-even"),
            ("30-day win rate", f"{rate:.1f}%" if rate is not None else MISSING, f"Based on {total['Closed']} fully closed trades"),
            ("Closed net P&L", money(total["Net P&L (₹)"]), "After recorded costs"),
        ])
        st.subheader("Stocks by entry date")
        if days:
            st.dataframe(pd.DataFrame(days), hide_index=True, width="stretch", column_config={
                "Win rate (%)": st.column_config.NumberColumn(format="%.1f"),
                "Net P&L (₹)": st.column_config.NumberColumn(format="%.2f")})
        else:
            st.info("No saved sessions or paper fills in this period.")
        st.caption("Each closed trade counts once. Open and partially closed positions enter the win rate after their final exit.")
        if trades:
            st.subheader("Trades and outcomes")
            frame = pd.DataFrame(trades)
            st.dataframe(frame.drop(columns=["Policy phase"]), hide_index=True, width="stretch",
                         column_config={"Net P&L (₹)": st.column_config.NumberColumn(format="%.2f")})
            st.download_button("Download 30-day trade history", frame.to_csv(index=False).encode("utf-8-sig"),
                               f"paper_trade_history_{today.isoformat()}.csv", "text/csv")


def render_trial(st, trial, report, now=None):
    today = timestamp(now).tz_convert(IST).date()
    view = trial_summary(trial, report, today)
    st.subheader("Your paper trial")
    if view["sessions"]:
        first, last = view["sessions"][0], view["sessions"][-1]
        st.caption(f"{date_text(first)} – {date_text(last)} · {len(view['sessions'])} trading sessions · virtual money")
    if view["dates_passed"]:
        st.info("The saved campaign dates have ended. Use Schedule next paper week below to continue. Any open positions still need valid exit checks.")
    elif view["sessions"] and today < view["sessions"][0]:
        st.info("Your next scheduled paper session is " + date_text(view["sessions"][0]) + ". Earlier dates are not backfilled.")
    elif view["enabled"]:
        st.info("Paper entries are enabled. The automation panel shows whether local checks are running. The daily minimum is one observed entry fill, with a preferred target of three, under the admission policy shown below.")
    else:
        st.warning("New paper entries are paused. Keep automation running while any existing positions await an exit.")
    if view["baseline"] is True:
        st.success("Trading rules match the saved trial settings.")
    elif view["baseline"] is False:
        st.error("Trading rules have changed. New trial entries are blocked; existing positions still need exit checks.")
    else:
        st.warning("Trading-rule verification is not available yet. Entry eligibility cannot be confirmed here.")
    for issue in view["issues"]:
        st.warning(issue)
    if report.get("daily_plan"):
        render_daily_objective(st, report["daily_plan"], report.get("learning_review"))
    render_thirty_day_tracker(st, trial, report.get("positions"), today)
    if report.get("week_learning"):
        with st.expander("This week's progress & results"):
            data_table(st, report["week_learning"]["days"])
            data_table(st, report["week_learning"]["results_by_phase_and_admission"], empty="No fully closed outcomes have been recorded yet.")
            st.caption(report["week_learning"]["note"])
    if report.get("campaign_analysis"):
        render_campaign_analysis(st, report["campaign_analysis"])
    if report.get("past_campaigns"):
        with st.expander("Previous campaigns · preserved results"):
            data_table(st, report["past_campaigns"])
            st.caption("Saved snapshots of earlier campaigns. The full event ledger and policy history remain in the daily review export.")
    stat_cards(st, [
        ("Open positions", count_text(view["open_count"]), "Positions currently held in this trial"),
        ("Pending entries", count_text(view["pending_count"]), "Waiting for a valid simulated fill"),
        ("Completed trades", count_text(view["closed_count"]), "Fully closed trades across this trial"),
        ("Today's realized P&L", money(view["today_pnl"]), "Exit proceeds after costs; includes partial exits"),
    ])
    st.subheader("Today's activity")
    stat_cards(st, [
        ("Checks recorded", count_text(view["checks"]), "Checks are observations, not trades"),
        ("Paper quotes recorded", count_text(view["quotes"]), "Separate from the research scanner's quotes"),
        ("Paper data issues", count_text(view["failures"]), "Does not measure every research source"),
        ("Exit events", count_text(view["today_closed"]), "Can include partial exits"),
    ])
    if view["closed_count"] == 0:
        st.info("No completed paper trades yet. Win rate and average trade results appear after positions close. The daily entry objective above shows progress and flags missed targets for review.")
    if view["quotes"] == 0:
        st.caption("No paper quote observations have been saved today. This alone does not confirm whether research quotes are available.")
    st.subheader("Positions")
    if view["positions"]:
        tabs = st.tabs(["Open & pending", "Closed & cancelled"])
        for tab, states in zip(tabs, [("open", "partial", "pending"), ("closed", "cancelled")]):
            with tab:
                rows = [p for p in view["positions"] if p["status"] in states]
                if not rows:
                    st.info("No positions in this group.")
                else:
                    columns = ("underlying", "tradingsymbol", "status", "quantity", "remaining", "price", "stop", "target", "realized_pnl")
                    frame = readable_frame([{k: p[k] for k in columns if k in p} for p in rows])
                    frame.columns = [label(k) for k in frame]
                    st.dataframe(frame, hide_index=True, width="stretch")
    elif view["open_count"] == 0:
        st.info("No paper positions recorded in this trial.")
    else:
        st.warning("Position information could not be verified.")
    with st.expander("Trial settings & session dates"):
        details(st, {
            "Starting virtual balance": money(trial.get("virtual_capital")),
            "Lots per trade": trial.get("lots_per_trade"),
            "Maximum different stocks per day": trial.get("daily_unique_stock_cap"),
            "Premium stop": value_text(trial.get("premium_stop_fraction"), "premium_stop_fraction"),
            "Premium target": value_text(trial.get("premium_target_fraction"), "premium_target_fraction"),
            "Last entry time (IST)": trial.get("entry_cutoff_ist"),
            "Begin closing positions (IST)": trial.get("flatten_from_ist"),
        })
        if view["sessions"]:
            st.dataframe(pd.DataFrame([{"Session": i + 1, "Date": date_text(d), "Schedule": "Today" if d == today else "Date passed" if d < today else "Upcoming"} for i, d in enumerate(view["sessions"])]), hide_index=True, width="stretch")
        st.caption("These are saved trial settings. This screen does not edit the strategy or enable broker orders.")
    with st.expander("Account results & data quality"):
        st.caption("Saved option-sale STT assumption: " + f"{float((trial.get('costs') or {}).get('stt_sell_rate', 0)):.2%}" + ". New campaigns use 0.15%; earlier recorded charges are retained.")
        details(st, view["account"])
        st.caption("Unavailable statistics are shown as 'Not available', never as a zero result. Estimated account values use saved price observations and may be stale.")
        if trial.get("baseline_changes"):
            st.caption("This account preserves results from earlier recorded phases. Use the learning export to separate trades by their saved strategy version and admission policy.")
    return view


def render_daily_objective(st, plan, learning=None):
    st.subheader("Today's paper objective · minimum 1, target 3")
    observation = plan.get("observation_candidate")
    if observation:
        with st.expander("Observation candidate · no paper entry yet"):
            st.write(str(observation.get("symbol") or "Candidate") + " · " + str(observation.get("option_bias") or "Direction unavailable"))
            st.caption(observation["note"])
            st.write("Evidence score: " + str(observation.get("score")) + "/100 · not a winning probability")
            st.warning(str(observation.get("wait_reasons") or "Waiting for an executable subsequent quote and entry checks"))
    filled = numeric(plan.get("filled_stocks"), count=True)
    st.progress(min((filled or 0) / 3, 1), text=f"{count_text(filled)} of 3 stocks have an observed entry fill")
    st.caption(value_text(plan.get("objective_status")) + " · " + value_text(plan.get("policy")))
    if plan.get("minimum_met") is True:
        st.success("The daily minimum of one filled stock is met. Research continues toward three until the entry cutoff; position management and learning review continue afterward.")
    for col, slot in zip(st.columns(3), plan.get("slots", [])):
        with col:
            with st.container(border=True):
                st.caption("Paper slot " + str(slot.get("slot", "")))
                st.subheader(slot.get("symbol") or "Searching")
                st.write(value_text(slot.get("status")))
                if slot.get("paper_classification"):
                    st.caption(value_text(slot["paper_classification"]))
                if slot.get("contract"):
                    st.caption(slot["contract"])
                if slot.get("filled"):
                    st.write("Entry " + money(slot.get("entry_premium")))
                    st.caption("Stop " + money(slot.get("stop_premium")) + " · target " + money(slot.get("target_premium")))
    if plan.get("objective_status") == "MINIMUM_MISSED":
        st.warning("No entry fill was recorded before the cutoff, so the daily minimum of one stock was missed. Review the qualification, data and execution blockers below. Pending orders have not been counted as fills.")
    if plan.get("candidate_blockers"):
        with st.expander("What is blocking the remaining entries?"):
            data_table(st, plan["candidate_blockers"])
    if learning:
        with st.expander("Today's results & learning journal"):
            data_table(st, learning.get("trade_observations", []), empty="No filled trade outcomes are available yet.")
            for item in learning.get("review_proposals", []):
                st.write("• " + item["question"])
            for finding in learning.get("observed_findings", []):
                st.write("• " + finding)
            st.caption("Findings are recorded for review. Trading rules are not automatically changed after each result.")
            from paper_learning import learning_markdown
            st.download_button("Download readable learning review", learning_markdown(learning), "learning_" + learning["date"] + ".md", "text/markdown")


def render_scan(st, job):
    job = job if isinstance(job, dict) else {}
    st.subheader("Manual scan progress")
    st.write(label(job.get("status", "IDLE")))
    done, total = numeric(job.get("done"), count=True), numeric(job.get("total"), count=True)
    if done is not None and total:
        st.progress(min(done / total, 1.0), text=f"Current stage: {done:,} of {total:,}")
    stat_cards(st, [("Stocks scanned", count_text(numeric(job.get("scanned"), count=True)), "Across the saved scan"), ("Failed stocks", count_text(numeric(job.get("failed"), count=True)), "Review issues before relying on results")])
    if job.get("note"):
        st.caption(value_text(job["note"]))
    if job.get("finished_at_utc"):
        st.caption("Finished: " + time_text(job["finished_at_utc"]))
