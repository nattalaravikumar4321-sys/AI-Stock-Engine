"""Unified local Streamlit application; no broker order execution."""

from __future__ import annotations

import json
import runpy
from datetime import time
from pathlib import Path

import pandas as pd
import streamlit as st

from autopilot_ui import render as render_autopilot
from backtest import BacktestConfig, run_option_backtest, run_underlying_backtest, save_artifact, walk_forward
from contracts import BASE, IST, Calendar, InputError, Mode, safe_error, timestamp
from engine import get_kite, sample_candles
from options_intelligence import build_options_snapshot, scenario_analysis
from paper_simulator import PaperLedger
from readiness import check_readiness
from research_service import (
    load_state,
    records,
    refresh_confirmations,
    refresh_context,
    refresh_filings,
    run_scan,
    save_state,
    shortlist as engine_shortlist,
)
from risk import Costs, size_option
from ui_theme import (
    apply_theme,
    brand,
    daily_flow,
    masthead,
    opportunity_card,
    overview_stats,
    setup_checklist,
    sidebar_status,
)
from version import VERSION
from user_ui import (details, label, readable_frame, render_daily_objective, render_scan, render_trial, value_text,
                     read_display_file, friendly_error, symbols_from_text, data_table, render_performance, page_help, paper_entry_issues, render_collection_coverage)

st.set_page_config(
    page_title="AI Stock Engine", page_icon="📈", layout="wide", initial_sidebar_state="expanded"
)
apply_theme(st)
brand(st, VERSION)
ADVANCED_PAGES = [
    "Overview / Readiness",
    "Pre-Market",
    "Live Scanner",
    "Top Three",
    "Option Contract & Risk",
    "Events & News",
    "Backtest",
    "Paper Trading",
    "Strategy Review & Readiness",
    "Performance & Logs",
    "Weekly Momentum",
    "Corporate Calendar",
    "Earnings Research",
    "Market Environment",
    "Model & Journal Research",
    "Advanced Data Sources",
]
PRIMARY_PAGES = ["Dashboard", "Paper Trading", "Settings"]
display_settings, display_settings_problem = read_display_file(BASE / "data/autopilot_settings.json")
if "enabled" in display_settings and not isinstance(display_settings["enabled"], bool):
    display_settings_problem = "Automatic-mode preferences could not be verified."
automatic_display = display_settings.get("enabled") is True and not display_settings_problem
mode = st.sidebar.selectbox(
    "Research data mode", [Mode.OFFLINE_DEMO.value, Mode.LIVE_READ_ONLY.value],
    index=1 if automatic_display else 0, key="app_mode", format_func=value_text,
)
if automatic_display:
    st.sidebar.caption("This selects the displayed data. The automatic paper trial follows its saved live settings.")
now = timestamp().tz_convert(IST)
try:
    calendar = Calendar.load()
    calendar_problem = False
except (OSError, ValueError, TypeError, KeyError, AttributeError):
    calendar = Calendar()
    calendar_problem = True

sidebar_status(st, calendar, now, mode)
if st.session_state.get("workspace") not in PRIMARY_PAGES:
    st.session_state["workspace"] = "Dashboard"
primary_page = st.sidebar.radio("Workspace", PRIMARY_PAGES, key="workspace")
if primary_page == "Dashboard":
    page = "Dashboard"
elif primary_page == "Paper Trading":
    page = "Paper Trial & Daily Review"
else:
    settings_section = st.sidebar.radio(
        "Settings section",
        ["Notifications & Telegram", "Technical tools"],
        key="settings_section",
    )
    page = (
        "Settings & Alerts"
        if settings_section == "Notifications & Telegram"
        else st.sidebar.selectbox("Technical tool", ADVANCED_PAGES, key="advanced_workspace")
    )
st.sidebar.caption("Research and paper simulation only. Broker orders are disabled.")

def open_workspace(destination):
    mapping = {
        "Paper Trial & Daily Review": "Paper Trading",
        "Settings & Alerts": "Settings",
    }
    if destination in mapping:
        st.session_state["workspace"] = mapping[destination]
    elif destination in ADVANCED_PAGES:
        st.session_state["workspace"] = "Settings"
        st.session_state["settings_section"] = "Technical tools"
        st.session_state["advanced_workspace"] = destination
    else:
        st.session_state["workspace"] = "Dashboard"
masthead(st, primary_page if not (primary_page == "Settings" and settings_section == "Technical tools") else page, VERSION, mode, calendar, now)
if primary_page == "Settings" and settings_section == "Technical tools":
    page_help(st, page)
if display_settings_problem:
    st.warning("Saved automatic-mode preferences could not be verified. Check the automation status panel before relying on scheduled activity.")
if calendar_problem:
    st.warning("The saved trading calendar could not be verified. Refresh the official calendar from Overview / Readiness. Trading-session status cannot be confirmed until it is repaired.")
try:
    state = load_state()
    if not isinstance(state, dict) or not isinstance(state.get("analyses", []), list) or not isinstance(state.get("health", {}), dict):
        raise ValueError("Invalid research record")
    research_problem = False
except (OSError, ValueError, TypeError):
    state = {"analyses": [], "health": {}, "mode": mode}
    research_problem = True
    st.warning("The saved research could not be read. Your file is preserved. Research results and new manual scans are unavailable until the saved data is repaired.")
if state.get("mode") != mode:
    state = {"analyses": [], "health": {}, "mode": mode}


@st.fragment(run_every="10s")
def notification_indicator():
    preferences = BASE / "data/notification_settings.json"
    notification_preferences, preference_problem = read_display_file(preferences)
    if preference_problem or not notification_preferences.get("alerts_enabled"):
        return
    from alerts import alert_records

    day = timestamp().tz_convert(IST).date().isoformat()
    items = [r for r in alert_records() if r["session_date"] == day]
    seen = set(st.session_state.get("seen_alert_ids", []))
    for item in items:
        if item["id"] not in seen:
            st.toast(f"Stock research alert: {item['symbol']} · review Settings & Alerts", icon="🔔")
    st.session_state["seen_alert_ids"] = list(seen | {r["id"] for r in items})
    if items:
        st.caption(f"🔔 {len(items)} stock alert(s) today · details in Settings & Alerts")


notification_indicator()

if research_problem and page not in ("Dashboard", "Overview / Readiness", "Paper Trial & Daily Review", "Performance & Logs", "Settings & Alerts", "Strategy Review & Readiness"):
    st.error("Research actions are unavailable while the saved research file cannot be verified. Your automatic trial records remain separate; inspect them in Paper Trial & Daily Review.")
    st.stop()


def show_error(exc):
    st.error(friendly_error(exc))


def shortlist(source):
    try:
        return engine_shortlist(source)
    except (OSError, ValueError, TypeError, KeyError):
        st.warning("Candidate ranking could not be verified. Check the saved calendar, weights and source records before relying on a shortlist.")
        return pd.DataFrame(), {"score_note": "Ranking is unavailable until the saved inputs are repaired.", "unavailable": True}


def table(data, title=None, empty="No records available yet."):
    if title:
        st.subheader(title)
    try:
        frame = pd.DataFrame(data)
    except (ValueError, TypeError):
        st.warning("This saved table could not be read. Its records are preserved.")
        return
    if frame.empty:
        st.info(empty)
    else:
        display = readable_frame(frame)
        st.dataframe(
            display,
            hide_index=True,
            width="stretch",
            column_config={
                **{
                    c: st.column_config.Column(label(c))
                    for c in display
                },
                **{
                    c: st.column_config.LinkColumn(label(c))
                    for c in display
                    if c.endswith("_url") or c == "source_link"
                },
                **{
                    c: st.column_config.NumberColumn(
                        label(c), format="%.2f"
                    )
                    for c in display
                    if c
                    in (
                        "score",
                        "return5_pct",
                        "relative5_nifty_pct",
                        "relative5_sector_pct",
                        "net_pnl",
                        "realized_pnl",
                        "unrealized_pnl",
                        "spread_pct",
                        "iv_pct",
                    )
                },
            },
        )


def costs_controls(prefix):
    with st.expander("Estimated charges and slippage assumptions"):
        st.caption(
            "Editable model inputs, not a verified current tariff. Taxes vary by side, product and settlement; no exercise settlement model."
        )
        st.caption("Fraction rates: 0.18 means 18%. One basis point is 0.01%. These assumptions affect this calculation only.")
        default = Costs()
        values = {}
        for name, value in default.__dict__.items():
            values[name] = st.number_input(
                label(name), min_value=0.0, value=float(value), format="%.6f", key=prefix + name
            )
        return Costs(**values)


def paper_ledger():
    from paper_simulator import DEFAULT_DB

    if not DEFAULT_DB.exists():
        st.subheader("Create your local paper account")
        st.caption(
            "Choose the simulated capital before recording any positions. This is an independent paper balance, not your broker balance. Existing accounts are never reset."
        )
        initial = st.number_input(
            "Initial paper capital ₹", min_value=1.0, value=10000.0, key="paper_initial_capital"
        )
        costs = costs_controls("paper_initial_")
        if st.button("Create paper account"):
            return PaperLedger(DEFAULT_DB, initial_capital=initial, costs=costs)
        st.stop()
    return PaperLedger(DEFAULT_DB)


def render_top(show_coverage=True):
    if show_coverage:
        render_collection_coverage(st, state)
    ranked, meta = shortlist(state)
    st.caption(meta["score_note"])
    if mode == "LIVE_READ_ONLY" and not meta.get("active_shortlist"):
        messages = {
            "NON_TRADING_DAY": "Today is not a regular NSE trading session. The previous shortlist is preserved in history, but there are no active Top Three candidates today.",
            "SESSION_CLOSED": "Today's session has closed. Its shortlist is preserved in history; active cards will return after the next trading day's pre-market scan.",
            "AWAITING_TODAYS_SCAN": "Waiting for today's pre-market scan. Previous-session stocks are not reused as fresh candidates.",
            "CALENDAR_UNVERIFIED": "The active shortlist is hidden until today's official NSE calendar status is verified.",
        }
        st.info(messages.get(meta.get("shortlist_status"), "No current-session shortlist is available."))
        return
    if meta.get("strategy_status") == "EXPERIMENTAL_PAPER_ONLY":
        st.warning("Strategy status: experimental paper simulation only. Historical profitability gate has not passed; real-money orders remain disabled.")
    if ranked.empty:
        st.info("Ranked results are not available. Check the saved inputs and source status." if meta.get("unavailable") else "No ranked candidates are saved yet. Wait for automatic research or run an optional manual scan.")
        return
    columns = st.columns(len(ranked))
    for col, (_, r) in zip(columns, ranked.iterrows()):
        with col:
            opportunity_card(st, r.to_dict())
    with st.expander("Full evidence and conditional levels"):
        table(ranked)
    st.download_button("Export unified shortlist", ranked.to_csv(index=False), "shortlist.csv", "text/csv")
    st.caption(
        "Levels are conditional research references based on completed candles; they are not executable prices or predicted option premiums."
    )


if page == "Dashboard":
    st.header("Morning trading dashboard")
    st.caption("One screen for data readiness, market analysis, the fresh Top Three and automatic paper trading.")
    render_autopilot(st)

    from premarket_intelligence import STAGES, render_morning_control

    morning_path = BASE / "data/premarket" / (now.date().isoformat() + ".json")
    if morning_path.exists():
        try:
            morning_run = json.loads(morning_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            morning_run = {"stages": {key: {"status": "Pending", "items": []} for key in STAGES}}
            st.warning("Today's saved morning progress could not be read. The automatic worker may retry it.")
    else:
        missed_window = (
            calendar.verified(now.date())
            and calendar.trading_day(now.date())
            and now.time() >= time(9, 15)
        )
        empty_status = "Missed" if missed_window else "Pending"
        morning_run = {"stages": {key: {"status": empty_status, "items": []} for key in STAGES}}
        if calendar.verified(now.date()) and not calendar.trading_day(now.date()):
            st.info("Non-trading day: no fresh market scan is scheduled. Previous results remain in history and are not reused as today's shortlist.")
        elif missed_window:
            st.error("Today's pre-market workflow did not run in its scheduled window. Intraday recovery can still analyse current data, but the missing pre-market checks are not presented as completed.")
        else:
            st.info("Waiting for today's automatic pre-market workflow after local Zerodha login.")
    live_path = BASE / "data/premarket_live" / (now.date().isoformat() + ".json")
    render_morning_control(st, morning_run, live_available=live_path.exists())

    st.subheader("Today's Top Three")
    st.caption("Only current-session candidates appear here. Waiting candidates are not paper entries.")
    render_top(show_coverage=False)

    st.subheader("Automatic paper trading")
    try:
        from paper_trial import load_trial, review

        dashboard_trial = load_trial()
        dashboard_report = review() if dashboard_trial else {}
        if dashboard_trial:
            status = "Enabled" if dashboard_trial.get("enabled") else "Paused"
            left, middle, right = st.columns(3)
            left.metric("Paper engine", status)
            filled_symbols = (dashboard_report.get("daily_plan") or {}).get("filled_symbols", [])
            middle.metric("Today's entry fills", len(filled_symbols) if isinstance(filled_symbols, (list, tuple, set)) else 0)
            right.metric("Open positions", (dashboard_report.get("account_to_date") or {}).get("open_positions", 0))
            if dashboard_report.get("daily_plan"):
                render_daily_objective(st, dashboard_report["daily_plan"], dashboard_report.get("learning_review"))
            st.button("Open full paper-trading review", on_click=open_workspace, args=("Paper Trial & Daily Review",))
        else:
            st.warning("Paper trial is not configured. Open Paper Trading to configure the virtual account.")
    except (OSError, ValueError, TypeError, KeyError):
        st.warning("Paper-trading status could not be verified. Saved records were not changed.")

elif page == "Overview / Readiness":
    st.header("Your market workspace")
    st.caption(
        "A clear view of your data, research and paper-trading setup. Rank everything. Select carefully."
    )
    from notifications import TelegramNotifier
    from paper_trial import load_trial

    def navigate(destination):
        st.session_state["workspace"] = destination

    def run_readiness(selected_mode):
        try:
            st.session_state["readiness"] = records(check_readiness(live=selected_mode == "LIVE_READ_ONLY"))
            st.session_state["readiness_mode"] = selected_mode
        except Exception as exc:
            show_error(exc)

    cached = st.session_state.get("readiness") if st.session_state.get("readiness_mode") == mode else None
    automatic_readiness = BASE / "data/auto_readiness.json"
    if mode == "LIVE_READ_ONLY" and automatic_readiness.exists():
        automatic, automatic_problem = read_display_file(automatic_readiness)
        try:
            latest_manual = max((r.get("checked_at_utc", "") for r in (cached or [])), default="")
            if automatic_problem or not isinstance(automatic.get("rows"), list):
                raise ValueError("Invalid saved checks")
            if timestamp(automatic["at_utc"]).tz_convert(IST).date() == now.date() and (
                not latest_manual or timestamp(automatic["at_utc"]) > timestamp(latest_manual)
            ):
                cached = automatic["rows"]
        except (ValueError, TypeError, KeyError):
            st.warning("The saved automatic connection checks could not be verified. Run the independent checks below.")
    try:
        checks = cached if cached is not None else records(check_readiness())
    except (OSError, ValueError, TypeError, KeyError):
        checks = []
        st.warning("Connection checks are unavailable until the local setup and calendar are repaired.")
    try:
        trial = load_trial()
        if trial is not None and not isinstance(trial, dict):
            raise ValueError("Invalid trial")
    except (OSError, ValueError, TypeError):
        trial = {"enabled": None, "sessions": []}
        st.warning("The saved trial configuration could not be verified. Do not create another trial over existing records.")
    ranked_now, _ = shortlist(state)
    overview_stats(st, checks, state, ranked_now, trial)
    left, middle, right = st.columns([1.35, 1, 1], gap="medium")
    left.button("Open scanner", type="primary", on_click=navigate, args=("Live Scanner",), width="stretch")
    middle.button(
        "Paper trial & review", on_click=navigate, args=("Paper Trial & Daily Review",), width="stretch"
    )
    right.button("Alert settings", on_click=navigate, args=("Settings & Alerts",), width="stretch")
    content, aside = st.columns([1.8, 1], gap="large")
    with content:
        with st.container(border=True, key="ae_connections"):
            st.subheader("Connection checks")
            st.caption(
                "Check each permitted endpoint. A successful response is separate from quote freshness."
            )
            st.button(
                "Run independent readiness checks", type="primary", on_click=run_readiness, args=(mode,)
            )
            table(checks)
            with st.expander("Zerodha login help"):
                st.write(
                    "Complete the local Zerodha login from your desktop launcher, then run these checks. Keep credentials on this PC."
                )
            st.divider()
            st.subheader("Trading calendar")
            st.caption("Official dates keep scans and paper fills aligned with regular NSE sessions.")
            if st.button("Fetch official NSE regular-session calendar"):
                from sources import fetch_official_calendar

                try:
                    raw = fetch_official_calendar()
                    (BASE / "data").mkdir(exist_ok=True)
                    (BASE / "data/calendar.json").write_text(json.dumps(raw), encoding="utf-8")
                    st.success("Official calendar saved. Rerun readiness to check coverage.")
                except Exception as exc:
                    show_error(exc)
        with st.container(border=True, key="ae_sources"):
            st.subheader("Research source health")
            rows = [{"source_key": k, **v} for k, v in state.get("health", {}).items()]
            if rows:
                table(rows)
            else:
                st.caption(
                    "No saved research yet. Automatic mode collects it after login during a scheduled window. Manual scanning is also available."
                )
    with aside:
        with st.container(border=True, key="ae_checklist"):
            st.subheader("Your setup checklist")
            setup_checklist(st, checks, trial, TelegramNotifier())
        with st.container(border=True, key="ae_dayplan"):
            st.subheader("A day at a glance")
            daily_flow(st)
            st.caption(
                "IST · Automatic mode follows these times after one-time setup. Keep the PC awake, online and logged in."
            )
            guide = BASE / "DAILY_ROUTINE.md"
            if guide.exists():
                st.download_button(
                    "Download the daily routine",
                    guide.read_text(encoding="utf-8"),
                    "DAILY_ROUTINE.md",
                    "text/markdown",
                    width="stretch",
                )
    st.subheader("Additional setup")
    with st.expander("Official regular-session calendar import"):
        st.write(
            "Optional advanced import of a prepared official calendar file. It must include complete holiday coverage and its official NSE source. Prefer the automatic official calendar refresh above."
        )
        st.caption("Prefer the official calendar refresh above. A calendar file import must include the full official holiday list for its stated period.")
        upload = st.file_uploader("Prepared official calendar file", type=["json"])
        if upload and st.button("Import official calendar"):
            try:
                raw = json.loads(upload.getvalue())
                Calendar.from_dict(raw)
                (BASE / "data").mkdir(exist_ok=True)
                (BASE / "data/calendar.json").write_text(json.dumps(raw), encoding="utf-8")
                st.success("Calendar imported. Rerun readiness and scan freshness checks.")
            except Exception as exc:
                show_error(exc)
    with st.expander("Sector membership import"):
        st.caption(
            "CSV: symbol,sector,source. Use exact sector names from Advanced Data Sources; source must be an official NSE URL. Unmapped symbols receive no sector confirmation."
        )
        upload = st.file_uploader("Sector CSV", type=["csv"])
        if upload and st.button("Import sector membership"):
            try:
                frame = pd.read_csv(upload)
                if (
                    not {"symbol", "sector", "source"}.issubset(frame)
                    or not frame.source.astype(str).str.startswith("https://www.nseindia.com/").all()
                    or frame.symbol.duplicated().any()
                ):
                    raise InputError("Invalid membership schema/source or duplicate symbol")
                (BASE / "data").mkdir(exist_ok=True)
                frame.to_csv(BASE / "data/sector_membership.csv", index=False)
                st.success("Membership saved; refresh context to apply.")
            except Exception as exc:
                show_error(exc)

    with st.expander("Ranking weight configuration"):
        st.caption(
            "Advanced setup: import a prepared seven-factor weight file. Weights must total 100. Changing strategy settings requires a separately reviewed paper trial."
        )
        weights_upload = st.file_uploader("Prepared ranking-weight file", type=["json"], key="weights_json")
        if weights_upload and st.button("Save ranking weights"):
            try:
                from dataclasses import asdict

                from opportunity_engine import ResearchWeights as Weights

                raw = json.loads(weights_upload.getvalue())
                weights = Weights(**raw)
                (BASE / "data").mkdir(exist_ok=True)
                (BASE / "data/research_weights.json").write_text(
                    json.dumps(asdict(weights)), encoding="utf-8"
                )
                st.success("Weights saved; next shortlist uses this configuration.")
            except Exception as exc:
                show_error(exc)

elif page == "Pre-Market":
    from premarket_intelligence import render_premarket
    render_premarket(st, BASE / "data", now)
    st.subheader("Pre-market and BTST research tools")
    st.write(
        "08:00 IST: inspect previous completed daily candles, official events, lagged global markets and sector context. Pre-open values are not live NSE prices."
    )
    st.write(
        "After open: refresh context and completed five-minute confirmations. At 14:45 IST: review overnight event/gap risk, liquidity, expiry and theta before considering a BTST watch."
    )
    st.warning(
        "BTST option carry can lose premium despite a favorable spot move. Verify physical settlement obligations and next-session events. No overnight price or opening-gap forecast is produced."
    )
    if mode == "LIVE_READ_ONLY":
        if st.button("Refresh market and sector context"):
            try:
                state = refresh_context(state)
            except Exception as exc:
                show_error(exc)
        if st.button("Refresh official filing flags"):
            try:
                state = refresh_filings(state)
            except Exception as exc:
                show_error(exc)
    table(state.get("market_rows", []), "Market context", "Market context has not been collected yet.")
    table(state.get("sectors_rows", []), "Sector context", "Sector context has not been collected yet.")
    render_top()
    st.caption(
        "After the one-time automatic setup, scheduled research runs on this PC while Windows is awake and online. Check the automatic status panel for progress."
    )
    from research_workflow import build_report

    report = build_report(state, "premarket")
    st.subheader("Twelve-section provisional research report")
    for section in report["sections"]:
        with st.expander(section["id"].replace("_", " ").title()):
            details(st, section["data"])
    st.download_button(
        "Download full research report",
        json.dumps(report, default=str, indent=2),
        "premarket_report.json",
        "application/json",
    )


elif page == "Live Scanner":
    st.header("Stock-option scanner")
    st.info("Automatic research runs through the status panel above. This manual scanner is optional.")
    if research_problem:
        st.stop()
    st.caption(
        "Scans NSE shares with active stock-option contracts. Index options are excluded. Progress is saved after each stock."
    )
    symbols_text = st.text_input("Optional symbols, comma separated", "")
    count = st.number_input("Batch size", min_value=1, max_value=2500, value=10)
    all_symbols = st.checkbox("Scan entire eligible universe", value=mode == "LIVE_READ_ONLY")
    resume = st.checkbox("Resume same-session checkpoint")
    complete = st.checkbox(
        "Include context, events, derivatives and all timeframe confirmations", value=mode == "LIVE_READ_ONLY"
    )
    demo_scan_blocked = automatic_display and mode == "OFFLINE_DEMO"
    if demo_scan_blocked:
        st.info("Switch to Live data for a manual scan while automatic mode is enabled. This keeps demo results from replacing your saved live research.")
    if st.button("Run scan", type="primary", disabled=demo_scan_blocked):
        progress = st.progress(0.0)

        def update(done, total, symbol, success, failed):
            progress.progress(
                done / max(total, 1), text=f"{done}/{total}: {symbol} · {success} analysed · {failed} failed"
            )

        try:
            selected_symbols = symbols_from_text(symbols_text) or None
            if mode == "LIVE_READ_ONLY":
                from scan_worker import get_worker

                get_worker().start(
                    mode=mode,
                    limit=int(count),
                    all_symbols=all_symbols,
                    symbols=selected_symbols,
                    resume=resume,
                    full_research=complete,
                )
                st.success("Background scan started. You can navigate; keep the app process running.")
            else:
                state = run_scan(mode, int(count), all_symbols, selected_symbols, resume, update)
                st.success("Scan saved; Top Three uses these same results.")
        except Exception as exc:
            show_error(exc)
    from scan_worker import get_worker

    st.caption(
        "The status below is for manual scans. Automatic research progress appears in the Automatic paper trial panel above."
    )

    @st.fragment(run_every=2)
    def scan_job_status():
        job = get_worker().snapshot()
        render_scan(st, job)
        if job.get("status") == "RUNNING":
            if st.button("Request scan cancellation"):
                get_worker().stop()
        if st.button("Refresh saved scan results"):
            st.rerun()

    scan_job_status()
    with st.expander("Saved scan summary & full results"):
        details(st, state.get("scan_metadata", {}))
        table(state.get("analyses", []), "Stock results", "No completed scan has been saved yet.")
    if state.get("scan_failures"):
        table(state["scan_failures"], "Stocks that could not be checked")

elif page == "Top Three":
    st.header("Top three research candidates")
    st.caption("Waiting candidates are not eligible entries. An evidence score is not a predicted winning rate.")
    if mode == "LIVE_READ_ONLY":
        if st.button("Refresh option/futures evidence before confirmation"):
            from research_workflow import refresh_derivatives

            try:
                state = refresh_derivatives(state)
                save_state(state)
            except Exception as exc:
                show_error(exc)
        if st.button("Refresh completed intraday confirmations for top names"):
            try:
                state = refresh_confirmations(state)
            except Exception as exc:
                show_error(exc)
    render_top()
    with st.expander("Intraday confirmation details"):
        table(state.get("intraday_rows", []), "Latest confirmation", "No intraday confirmation is recorded yet.")
        table(list(state.get("intraday15", {}).values()), "Additional 15-minute context", "No additional 15-minute context is recorded.")

elif page == "Option Contract & Risk":
    st.header("Stock option contracts and premium risk")
    st.caption(
        "Both CE/CALL and PE/PUT. No executable premium is suggested without fresh quotes, depth, a verified session and affordable whole lots."
    )
    symbol = st.text_input("NSE stock symbol", "RELIANCE").strip().upper()
    expiry_offset = st.selectbox("Expiry", ["Near", "Next"])
    wings = st.slider("Strikes either side of ATM", 0, 5, 2)
    if mode == "LIVE_READ_ONLY" and st.button("Refresh option contracts and quotes"):
        try:
            if not symbols_from_text(symbol, maximum=1):
                raise InputError("Enter one NSE stock symbol.")
            frame, meta = build_options_snapshot(
                get_kite(), symbol, wings, expiry_offset=0 if expiry_offset == "Near" else 1
            )
            st.session_state["options"] = records(frame)
            st.session_state["options_meta"] = meta
        except Exception as exc:
            st.session_state.pop("options", None)
            show_error(exc)
    if mode == "OFFLINE_DEMO":
        st.info(
            "Demo does not substitute invented option quotes. Use manual hypothetical inputs in Paper Trading, or import historical quotes in Backtest."
        )
        options = []
    else:
        options = [q for q in st.session_state.get("options", []) if q.get("underlying") == symbol]
        if not options and st.session_state.get("options"):
            st.info("Refresh option quotes for the selected stock before researching its contracts.")
    table(options, "Option contracts", "Choose a stock and refresh its option contracts to see quotes.")
    if options:
        details(st, st.session_state.get("options_meta", {}))
        choices = [q["tradingsymbol"] for q in options]
        selected = st.selectbox("Contract for risk analysis", choices)
        q = next(r for r in options if r["tradingsymbol"] == selected)
        capital = st.number_input("Available capital ₹", min_value=1.0, value=10000.0)
        budget = st.number_input("Maximum full-premium risk budget ₹", min_value=1.0, value=5000.0)
        stop = st.number_input("Optional hypothetical premium stop (0 = unset)", min_value=0.0, value=0.0)
        costs = costs_controls("option_")
        from premium_research_ui import render_premium_research

        render_premium_research(st, costs, quote=q, calendar=calendar)
        from risk import validate_option_candidate

        reasons = validate_option_candidate(q, calendar=calendar)
        if reasons:
            st.warning("WAIT: " + " | ".join(reasons or ["Underlying spot timestamp unavailable/stale"]))
        elif q["assessment"] != "REVIEW":
            st.warning("WAIT: " + q["validation_reasons"])
        else:
            try:
                details(st, 
                    size_option(
                        q["ask"],
                        q["lot_size"],
                        capital,
                        budget,
                        stop or None,
                        costs,
                        max_lots=int(min(q["bid_qty"], q["ask_qty"]) // q["lot_size"]),
                    )
                )
            except Exception as exc:
                show_error(exc)
        if q.get("iv_pct"):
            table(
                scenario_analysis(
                    st.session_state["options_meta"]["spot"],
                    q["strike"],
                    q["expiry"],
                    q["option_type"],
                    q["iv_pct"] / 100,
                )
            )
    else:
        from premium_research_ui import render_premium_research

        with st.expander("Premium research cost assumptions"):
            research_costs = costs_controls("move_manual_")
        render_premium_research(st, research_costs)

elif page == "Events & News":
    st.header("Official filings, cash-market flows and unverified news")
    symbols = st.text_input("Symbols for events and news", "RELIANCE,INFY,TCS")
    names = {r["symbol"]: r.get("company", "") for r in state.get("analyses", [])}
    requested = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if mode == "LIVE_READ_ONLY":
        if st.button("Refresh NSE corporate filings"):
            try:
                state = refresh_filings(state)
            except Exception as exc:
                show_error(exc)
        if st.button("Discover recent RSS news (3 days)"):
            from news_catalysts import fetch_company_news

            try:
                f, m = fetch_company_news(requested, company_names=names)
                state["news"] = records(f)
                state["news_meta"] = m
                save_state(state)
            except Exception as exc:
                show_error(exc)
        if st.button("Fetch official FII/DII cash-market report"):
            from institutional_flows import fetch_institutional_flows

            try:
                f, m = fetch_institutional_flows()
                state["flows"] = records(f)
                state["flows_meta"] = m
                save_state(state)
            except Exception as exc:
                show_error(exc)
    table(state.get("filings", []), "Official company filings", "No company filings are saved for this selection.")
    table(state.get("news", []), "News headlines", "No news headlines have been collected.")
    table(state.get("flows", []), "Institutional cash-market flows", "No institutional flow report has been collected.")
    st.caption(
        "Headline and keyword categories do not establish directional impact. FII/DII are provisional aggregate cash-market flows, never stock-specific buying."
    )
    from institutional_flows import import_official_csv

    upload = st.file_uploader("Optional official FII/DII CSV history", type=["csv"])
    if upload and st.button("Import official flow history"):
        try:
            f, m = import_official_csv(upload)
            state["flows"] = records(f)
            state["flows_meta"] = m
            save_state(state)
            table(f)
        except Exception as exc:
            show_error(exc)

elif page == "Backtest":
    st.header("Historical strategy testing")
    st.caption("Use past observations to evaluate a research method. These results are separate from your live paper trial.")
    kind = st.radio("Dataset", ["Underlying daily OHLCV", "Historical option bid/ask quotes"])
    capital = st.number_input("Initial backtest capital ₹", min_value=1.0, value=10000.0)
    costs = costs_controls("bt_")
    config = BacktestConfig(capital=capital, costs=costs)
    upload = st.file_uploader("Historical dataset CSV", type=["csv"])
    synthetic = st.checkbox(
        "Use fixed synthetic underlying fixture (DEMO only)",
        value=False,
        disabled=kind != "Underlying daily OHLCV",
    )
    signals = None
    if kind == "Historical option bid/ask quotes":
        st.warning(
            "Real options P&L is blocked without authorized historical option quotes. No option history is synthesized from underlying bars."
        )
        st.caption(
            "Quote columns: timestamp,tradingsymbol,underlying,expiry,strike,option_type,lot_size,bid,ask,bid_qty,ask_qty,volume,oi,source. One contract per run. Signal CSV: available_at,tradingsymbol,direction. Provider provenance requires independent verification."
        )
        signals = st.file_uploader("Independent point-in-time signals CSV", type=["csv"])
    else:
        st.caption(
            "Daily CSV: date,open,high,low,close,volume. Fill at the next observed regular-session open. Conservative stop-first OHLC ambiguity, adverse slippage and costs."
        )
    if st.button("Run reproducible backtest"):
        try:
            if upload is None and not synthetic:
                raise InputError("Upload historical data or choose labelled demo")
            data = sample_candles("BACKTEST", 260) if synthetic else pd.read_csv(upload)
            if kind == "Underlying daily OHLCV":
                report = run_underlying_backtest(data, config, calendar)
                report["walk_forward"] = walk_forward(data, config, calendar)
                report["dataset_label"] = (
                    "SYNTHETIC DEMO"
                    if synthetic
                    else "USER-SUPPLIED HISTORY — source/corporate-action adjustments unverified"
                )
            else:
                if signals is None:
                    raise InputError("Independent signals CSV required")
                report = run_option_backtest(data, pd.read_csv(signals), calendar, config)
            path = save_artifact(report, data, BASE / "data/backtests")
            st.session_state["backtest_report"] = report
            st.success("Saved input, config, metrics and versioned manifest locally: " + path.name)
        except Exception as exc:
            show_error(exc)
    report = st.session_state.get("backtest_report")
    if report:
        st.write(report.get("dataset_label", report["kind"]))
        if not report.get("calendar_verified", True):
            st.warning(
                "Calendar unverified: underlying simulation uses weekday approximation; results are provisional, not verified NSE-session performance."
            )
        details(st, report["metrics"])
        table(report["trades"])
        curve = pd.DataFrame(report["equity"])
        st.line_chart(curve["equity"])
        details(st, report.get("walk_forward", []))
        details(st, report.get("assumptions", []), "Assumptions")
        st.download_button(
            "Download backtest report",
            json.dumps(report, default=str, indent=2),
            "backtest_report.json",
            "application/json",
        )

    with st.expander("Replay an automatic paper session"):
        from session_replay import replay_session
        from paper_learning import QUALIFIED, EXPLORATORY
        from research_workflow import export_forward_snapshots

        day = st.date_input("Recorded session date (IST)", value=now.date())
        admission = st.radio("Replay admission", [QUALIFIED, EXPLORATORY], format_func=value_text)
        st.caption("Uses the saved intraday snapshots and the trial's standard risk and charge settings. Sparse snapshots can leave entries unfilled.")
        if st.button("Run saved session replay"):
            try:
                captures = export_forward_snapshots(BASE / "data/forward_snapshots" / day.strftime("%Y%m%d"))
                if not captures:
                    st.info("No research snapshots were saved for this session.")
                else:
                    playback = replay_session(captures, calendar, admission, capital)
                    st.write(f"{playback['captures']} captures · {playback['pending']} pending · {playback['open']} open · {playback['closed']} closed")
                    table(playback["trades"], "Replay trade journal", "No observed entry fills.")
                    table([{"Reason": reason, "Occurrences": count} for reason, count in playback["rejection_counts"].items()], "Recorded entry blockers")
                    st.download_button("Download replay result", json.dumps(playback, indent=2, default=str), "session_replay.json")
            except Exception as exc:
                show_error(exc)

    with st.expander("Full seven-factor point-in-time options evaluation"):
        from evaluation import evaluate_weight_hypotheses, replay_full_model

        snapshots = st.file_uploader(
            "Historical source-state snapshots JSON (verified historical universe)",
            type=["json"],
            key="full_snapshots",
        )
        quotes = st.file_uploader(
            "Authorized historical multi-contract option quote CSV", type=["csv"], key="full_quotes"
        )
        training_snapshots = st.file_uploader(
            "Optional separate training snapshots JSON", type=["json"], key="train_snapshots"
        )
        training_quotes = st.file_uploader(
            "Optional training option quotes CSV ending before test", type=["csv"], key="train_quotes"
        )
        hypotheses = st.file_uploader(
            "Optional seven-weight hypothesis list JSON (training only)",
            type=["json"],
            key="weight_hypotheses",
        )
        if snapshots and quotes and st.button("Replay full frozen research model"):
            try:
                result = replay_full_model(
                    json.loads(snapshots.getvalue()), pd.read_csv(quotes), calendar, config
                )
                details(st, result["metrics"])
                table(result["trades"])
                details(st, result["assumptions"], "Assumptions")
                st.download_button(
                    "Download full-model replay",
                    json.dumps(result, default=str, indent=2),
                    "full_model_replay.json",
                    "application/json",
                )
            except Exception as exc:
                show_error(exc)

        if (
            snapshots
            and quotes
            and training_snapshots
            and training_quotes
            and st.button("Select on training and evaluate untouched test")
        ):
            try:
                from opportunity_engine import ResearchWeights

                candidates = (
                    [ResearchWeights(**r) for r in json.loads(hypotheses.getvalue())] if hypotheses else None
                )
                result = evaluate_weight_hypotheses(
                    json.loads(training_snapshots.getvalue()),
                    pd.read_csv(training_quotes),
                    json.loads(snapshots.getvalue()),
                    pd.read_csv(quotes),
                    calendar,
                    candidates,
                    config,
                )
                details(st, result)
                st.download_button(
                    "Download train/test weight evaluation",
                    json.dumps(result, default=str, indent=2),
                    "weight_evaluation.json",
                    "application/json",
                )
            except Exception as exc:
                show_error(exc)


elif page == "Strategy Review & Readiness":
    from benchmark_ui import render_strategy_review
    render_strategy_review(st)

elif page == "Paper Trial & Daily Review":
    st.header("Paper campaign and daily review")
    from datetime import timedelta

    from paper_trial import create_trial, export_review, load_trial, pause_trial, review, tick

    st.info(
        "This runs on your PC with live quotes and virtual money. I can review the exported results with you in chat; this chat does not independently operate or monitor your local computer."
    )
    st.caption(
        "One whole lot per simulated entry, up to three stocks/day. Premium stop 20%, target 40%, stock invalidation/target exits, and observed-quote flatten from 15:20 IST. Rules are experimental; sampling can miss price touches."
    )
    try:
        trial = load_trial()
        if trial is not None and not isinstance(trial, dict):
            raise ValueError("Invalid trial")
    except (ValueError, OSError, TypeError):
        st.error("The saved trial could not be read. Your existing records have been preserved. Check the support export before changing the trial.")
        st.stop()
    if trial is None:
        monday = now.date() + timedelta(days=(7 - now.weekday()) % 7)
        start = st.date_input("Trial start session (official calendar required)", value=monday)
        balance = st.number_input(
            "Separate virtual trial balance ₹ (not real capital)", min_value=1.0, value=1000000.0
        )
        acknowledged = st.checkbox("Enable automatic paper simulation using observed quotes on this PC")
        if st.button(
            "Create five-session paper trial", disabled=not acknowledged or mode != "LIVE_READ_ONLY"
        ):
            try:
                from opportunity_engine import ResearchWeights

                weights_path = BASE / "data/research_weights.json"
                weights = (
                    ResearchWeights(**json.loads(weights_path.read_text()))
                    if weights_path.exists()
                    else ResearchWeights()
                )
                trial = create_trial(start, balance, calendar, weights=weights)
                st.success(
                    "Paper trial created. Open the desktop shortcut after the one-time automation setup, then check the automation panel above."
                )
            except Exception as exc:
                show_error(exc)
    if trial:
        if now.date().isoformat() > trial["sessions"][-1]:
            from paper_campaign import campaign_sessions, renew_campaign, week_window
            with st.expander("Schedule next paper week", expanded=True):
                st.write("Continue with the same account and complete history. Existing admission and paused/enabled state are preserved.")
                first, last = week_window(now)
                start_day = st.date_input("Campaign start", value=first, min_value=now.date(), key="campaign_start")
                end_day = st.date_input("Campaign end", value=last, min_value=now.date(), key="campaign_end")
                try:
                    proposed = campaign_sessions(start_day, end_day, calendar, now)
                    st.write("Verified sessions: " + ", ".join(proposed))
                    st.caption("Weekends and official holidays are excluded. November 24, 2026 is an NSE holiday.")
                except ValueError as exc:
                    proposed = []
                    st.warning(str(exc))
                agree = st.checkbox("Schedule these paper dates and use 0.15% option-sale STT prospectively; preserve all earlier records")
                if st.button("Schedule paper campaign", disabled=not proposed or not agree or mode != "LIVE_READ_ONLY"):
                    try:
                        renew_campaign(start_day, end_day, calendar=calendar, now=now)
                        st.rerun()
                    except Exception as exc:
                        show_error(exc)
        try:
            report = review()
            render_trial(st, trial, report, now)
            st.download_button(
                "Download daily review",
                export_review(),
                "paper_review_" + now.strftime("%Y%m%d") + ".zip",
                "application/zip",
                help="A support ZIP with results and evidence. It does not include broker credentials.",
            )
        except (ValueError, OSError, TypeError, KeyError) as exc:
            st.error("The saved trial results could not be read completely. Existing records are preserved; results cannot be confirmed until this is resolved.")
        with st.expander("Trial controls"):
            st.caption("Use these only when you need to interrupt the trial or run a manual check. Normal daily checks are automatic after setup.")
            from paper_learning import QUALIFIED, EXPLORATORY
            options = [QUALIFIED, EXPLORATORY]
            selected_policy = st.selectbox("Admission for the three daily paper slots", options,
                                          index=options.index(trial.get("paper_selection_policy", QUALIFIED)), format_func=value_text)
            if selected_policy == EXPLORATORY:
                st.warning("Exploratory entries can fail setup confirmation. They remain clearly labelled paper experiments and still require valid prices, liquidity, risk levels and virtual cash.")
            acknowledge_policy = st.checkbox("Apply this admission policy as a new recorded learning phase when no positions are open or pending")
            if st.button("Apply paper-learning policy", disabled=not acknowledge_policy):
                try:
                    from activate_learning_week import activate_learning_week
                    activate_learning_week(admission=selected_policy)
                    st.rerun()
                except Exception as exc:
                    show_error(exc)
            confirm_pause = st.checkbox("I want to pause new entries and close existing paper positions at the next valid quote")
            if st.button("Pause new paper entries", disabled=not confirm_pause or trial.get("enabled") is not True):
                try:
                    trial = pause_trial()
                    st.success("New paper entries paused. Keep automation running until existing positions close at valid quotes.")
                    st.rerun()
                except Exception as exc:
                    show_error(exc)
            if st.button("Check paper positions now", disabled=mode != "LIVE_READ_ONLY"):
                try:
                    result = tick(state=state, calendar=calendar)
                    details(st, result, "Latest paper check")
                except Exception as exc:
                    show_error(exc)
    st.caption("Each morning: open your PC, complete the local Zerodha login, and keep Windows awake and online. With automatic startup installed, no daily PowerShell commands are needed. The automatic status panel above confirms the latest check.")
    st.warning("This paper campaign uses virtual money. A small sample cannot establish reliable profitability. It never switches to real-money trading automatically.")


elif page == "Paper Trading":
    st.header("Manual practice account")
    st.info("This separate practice account is for manual examples. Automatic trial positions and results are under Paper Trial & Daily Review.")
    st.button("Open automatic paper trial", on_click=open_workspace, args=("Paper Trial & Daily Review",))
    st.warning(
        "These are local simulated records, never broker executions. Manual hypothetical fills may use invented inputs and must not be treated as measured market performance."
    )
    ledger = paper_ledger()
    table(ledger.positions())
    action = st.radio(
        "Paper action",
        [
            "Create and fill manual hypothetical",
            "Use current validated quote",
            "Close position",
            "Cancel pending",
            "Refresh marks / stops",
        ],
    )
    if action == "Create and fill manual hypothetical":
        symbol = st.text_input("Underlying", "RELIANCE", key="paper_symbol").strip().upper()
        contract_name = st.text_input("Contract identifier (manual)", "HYPOTHETICAL-CE")
        expiry = st.date_input("Expiry", value=now.date())
        kind = st.selectbox("Option type", ["CE", "PE"], format_func=value_text)
        strike = st.number_input("Strike", min_value=0.05, value=1000.0)
        lot = st.number_input("Actual contract lot size (verify locally)", min_value=1, value=250)
        lots = st.number_input("Whole lots", min_value=1, value=1)
        ask = st.number_input("Manual hypothetical ask ₹", min_value=0.05, value=10.0)
        stop = st.number_input("Premium stop (0 unset)", min_value=0.0, value=0.0)
        target = st.number_input("Premium target (0 unset)", min_value=0.0, value=0.0)
        confirmed = st.checkbox(
            "I explicitly mark this fill MANUAL HYPOTHETICAL, including outside market hours"
        )
        entry_issues = paper_entry_issues(symbol, contract_name, ask, lot, lots, ledger.performance()["cash"], ledger.costs, stop, target)
        if expiry < now.date():
            entry_issues.append("Choose an expiry date that has not passed.")
        for issue in entry_issues:
            st.warning(issue)
        if st.button("Record hypothetical paper position", disabled=not confirmed or bool(entry_issues)):
            try:
                contract = dict(
                    tradingsymbol=contract_name,
                    underlying=symbol,
                    expiry=str(expiry),
                    option_type=kind,
                    strike=strike,
                    lot_size=int(lot),
                )
                ident = ledger.create(contract, int(lots), stop=stop or None, target=target or None)
                ledger.fill(ident, {"ask": ask}, manual_hypothetical=True)
                st.success("Paper position recorded: " + ident)
            except Exception as exc:
                show_error(exc)
    elif action == "Use current validated quote":
        choices = st.session_state.get("options", []) if mode == "LIVE_READ_ONLY" else []
        if not choices:
            st.info("Refresh options in Option Contract & Risk first.")
        else:
            selected = st.selectbox("Quoted contract", [q["tradingsymbol"] for q in choices])
            q = next(q for q in choices if q["tradingsymbol"] == selected)
            lots = st.number_input("Whole paper lots", min_value=1, value=1)
            if st.button("Validate quote and fill paper position"):
                try:
                    from risk import validate_option_candidate

                    reasons = validate_option_candidate(q, calendar=calendar)
                    if reasons:
                        raise InputError("Option or underlying quote validation failed")
                    issues = paper_entry_issues(q["underlying"], q["tradingsymbol"], q["ask"], q["lot_size"], int(lots), ledger.performance()["cash"], ledger.costs)
                    if issues or q["ask_qty"] < int(lots) * q["lot_size"]:
                        raise InputError("The quote quantity or available virtual cash is insufficient for these lots.")
                    contract = {
                        k: q[k]
                        for k in (
                            "tradingsymbol",
                            "underlying",
                            "expiry",
                            "option_type",
                            "strike",
                            "lot_size",
                        )
                    }
                    ident = ledger.create(contract, int(lots))
                    ledger.fill(ident, q, calendar=calendar)
                    st.success("Paper fill from validated quote: " + ident)
                except Exception as exc:
                    show_error(exc)
    else:
        positions = ledger.positions()
        options = (
            positions[positions.status == "pending"]
            if action == "Cancel pending" and not positions.empty
            else positions[positions.status.isin(["open", "partial"])]
            if not positions.empty
            else positions
        )
        if options.empty:
            st.info("No eligible paper positions.")
        else:
            ident = st.selectbox("Position to manage", options.trade_id, format_func=lambda i: str(options[options.trade_id == i].iloc[0].tradingsymbol) + " · " + str(i)[:8])
            if action == "Close position":
                manual = st.checkbox("Explicit MANUAL HYPOTHETICAL exit")
                bid = st.number_input("Manual exit bid ₹", min_value=0.05, value=10.0)
                position = options[options.trade_id == ident].iloc[0]
                lots = st.number_input("Whole lots to close", min_value=1, max_value=max(1, int(position.remaining // position.lot_size)), value=1)
                if st.button("Close paper lots"):
                    try:
                        q = (
                            {"bid": bid}
                            if manual
                            else next(
                                q
                                for q in st.session_state.get("options", [])
                                if q["tradingsymbol"]
                                == options[options.trade_id == ident].iloc[0].tradingsymbol
                            )
                        )
                        pnl = ledger.close(ident, q, int(lots), calendar=calendar, manual_hypothetical=manual)
                        st.success(f"Hypothetical realized net P&L: ₹{pnl:.2f}")
                    except Exception as exc:
                        show_error(exc)
            elif action == "Cancel pending" and st.button("Cancel pending paper position"):
                try:
                    ledger.cancel(ident)
                    st.success("Cancelled")
                except Exception as exc:
                    show_error(exc)
            elif action == "Refresh marks / stops" and st.button("Apply latest validated quote"):
                try:
                    q = next(
                        q
                        for q in st.session_state.get("options", [])
                        if q["tradingsymbol"] == options[options.trade_id == ident].iloc[0].tradingsymbol
                    )
                    ledger.process_quote(ident, q, calendar=calendar)
                    st.success("Mark / stop / target event processed")
                except Exception as exc:
                    show_error(exc)
    render_performance(st, ledger.performance(), title="Manual practice results")

elif page == "Performance & Logs":
    st.header("Results & activity")
    account_view = st.radio("Results account", ["Automatic paper trial", "Manual practice account"], horizontal=True)
    if account_view == "Automatic paper trial":
        from paper_trial import load_trial, review, export_review
        try:
            trial_config = load_trial()
            if trial_config:
                trial_report = review()
                render_trial(st, trial_config, trial_report, now)
                st.download_button("Download automatic trial review", export_review(), "paper_review_" + now.strftime("%Y%m%d") + ".zip", "application/zip")
            else:
                st.info("No automatic trial is configured. Open Paper Trial & Daily Review to review setup.")
                st.button("Open paper trial setup", on_click=open_workspace, args=("Paper Trial & Daily Review",))
        except (ValueError, OSError, TypeError, KeyError):
            st.error("Automatic trial results could not be verified. Existing trial records are preserved.")
    else:
        from paper_simulator import DEFAULT_DB
        if not DEFAULT_DB.exists():
            st.info("No manual practice account has been created. This does not affect your automatic paper trial.")
            st.button("Open manual practice", on_click=open_workspace, args=("Paper Trading",))
        else:
            ledger = PaperLedger(DEFAULT_DB)
            render_performance(st, ledger.performance(), title="Manual practice results")
            with st.expander("Manual account activity"):
                table(ledger.events())
    with st.expander("Research source status & recent activity"):
        table([{"source_key": k, **v} for k, v in state.get("health", {}).items()], empty="No source checks saved yet.")
        path = BASE / "data/engine.jsonl"
        if path.exists():
            log_rows = []
            for line in path.read_text(encoding="utf-8").splitlines()[-50:]:
                try:
                    log_rows.append(json.loads(line))
                except ValueError:
                    log_rows.append({"status": "Unreadable saved log entry"})
            details(st, log_rows, "Recent activity")
    st.caption("Automatic and manual accounts have separate balances and histories. Results use saved observations; they do not guarantee future performance.")
    with st.expander("Manual alert evaluation"):
        from alerts import emit_local_alerts
        enabled = st.checkbox("Enable local research alerts for this evaluation")
        if st.button("Evaluate local alert rules"):
            r, _ = shortlist(state)
            st.write(f"{emit_local_alerts(r.to_dict('records'), enabled, calendar=calendar)} new local alert(s).")

elif page == "Weekly Momentum":
    st.header("Five completed NSE sessions")
    st.caption(
        "Stock returns, OHLCV, structure, gaps, volume participation, realized volatility and dated benchmark comparisons. Accumulation/distribution labels are proxies, never verified institutional identity."
    )
    from weekly_intelligence import momentum_watchlists

    watch = state.get("watchlists") or momentum_watchlists(state.get("analyses", []))
    for name in ("bullish", "bearish", "emerging"):
        st.subheader(name.title() + " research watchlist")
        table(watch[name])

elif page == "Corporate Calendar":
    st.header("Upcoming company events")
    from event_intelligence import EventStore, import_events
    from research_workflow import refresh_event_calendar

    store = EventStore()
    if mode == "LIVE_READ_ONLY" and st.button("Refresh official board/results/action schedules"):
        try:
            state = refresh_event_calendar(state)
            save_state(state)
        except Exception as exc:
            show_error(exc)
    windows = store.calendar()
    horizon = st.selectbox("Calendar window", ["today", "tomorrow", "next7", "next30", "undated"], format_func=value_text)
    table(windows[horizon])
    details(st, state.get("event_health", {}))
    upload = st.file_uploader("Additional official NSE/BSE/IR event CSV", type=["csv"], key="events_csv")
    if upload and st.button("Import sourced events"):
        try:
            import_events(pd.read_csv(upload), store)
            st.success(
                "Dated events imported. Non-exchange sources remain unconfirmed until reviewed; dates were not inferred from publication."
            )
        except Exception as exc:
            show_error(exc)
    values = store.as_of()
    if values:
        ident = st.selectbox("Filing/event to review", [r["event_id"] for r in values])
        choice = st.selectbox("Review", ["ACKNOWLEDGED", "BLOCK", "CLEARED_ROUTINE"], format_func=value_text)
        note = st.text_input("Evidence/review note")
        if st.button("Record event review"):
            try:
                store.review(ident, choice, note)
                st.success("Review recorded; acknowledging earnings does not remove its gap risk.")
            except Exception as exc:
                show_error(exc)

elif page == "Earnings Research":
    st.header("Quarterly actuals, estimates and post-results confirmation")
    from earnings_intelligence import (
        EarningsStore,
        earnings_surprise,
        event_study,
        financial_comparison,
        reaction_scenario,
    )
    from research_workflow import refresh_earnings

    store = EarningsStore()
    if mode == "LIVE_READ_ONLY" and st.button("Refresh official structured financial results"):
        try:
            state = refresh_earnings(state)
            save_state(state)
        except Exception as exc:
            show_error(exc)
    details(st, state.get("earnings_health", {"status": "NO_SOURCE_REFRESH"}))
    upload = st.file_uploader(
        "Financial CSV: symbol,period_end,published_at,source_url,currency,basis,revenue,net_profit,eps",
        type=["csv"],
        key="actuals_csv",
    )
    if upload and st.button("Import financial actuals"):
        try:
            store.import_actuals(pd.read_csv(upload))
            st.success("Actuals imported with availability times and source provenance.")
        except Exception as exc:
            show_error(exc)
    estimate = st.file_uploader(
        "Optional estimates CSV: symbol,period_end,available_at,source_url,currency,basis,revenue,net_profit,eps",
        type=["csv"],
        key="estimates_csv",
    )
    if estimate and st.button("Import dated estimates"):
        try:
            store.import_estimates(pd.read_csv(estimate))
            st.success("Estimates imported; only estimates known before results are comparable.")
        except Exception as exc:
            show_error(exc)
    actuals = store.rows()
    symbols = sorted({r["symbol"] for r in actuals})
    if symbols:
        symbol = st.selectbox("Results company", symbols)
        comparison = financial_comparison(actuals, symbol)
        details(st, comparison)
        from research_workflow import earnings_brief

        st.subheader("Pre/post-results context from the same research workspace")
        details(st, earnings_brief(state, symbol, comparison))
        surprise = earnings_surprise(comparison["actual"], store.rows("estimates"))
        details(st, surprise)
        st.caption(
            "Free/public data may not include analyst consensus. Missing estimates remain unavailable, never inferred from price moves."
        )
        prices = st.file_uploader(
            "Optional authorized daily OHLCV for historical event reaction",
            type=["csv"],
            key="reaction_prices",
        )
        assessment = st.selectbox(
            "Reviewed results assessment (does not imply price direction)",
            ["UNKNOWN", "POSITIVE", "NEGATIVE"],
        )
        if prices and st.button("Analyze observed post-results reaction"):
            try:
                reaction = event_study(
                    {"published_at_utc": comparison["actual"]["published_at"]}, pd.read_csv(prices)
                )
                details(st, reaction)
                st.write(value_text(reaction_scenario(assessment, reaction.get("close_reaction_pct"))))
            except Exception as exc:
                show_error(exc)
    else:
        st.info(
            "No sourced quarterly figures available. Official structured refresh or the financial import is required; headline figures are not invented."
        )

elif page == "Market Environment":
    st.header("Global, Indian and macro-event environment")
    from market_intelligence import parse_ics
    from research_workflow import refresh_environment

    if mode == "LIVE_READ_ONLY" and st.button("Refresh free market environment sources"):
        try:
            state = refresh_environment(state)
            save_state(state)
        except Exception as exc:
            show_error(exc)
    details(st, state.get("regime", {}))
    table(state.get("global_rows", []))
    details(st, state.get("gift", {}))
    details(st, state.get("breadth", {}))
    table(state.get("macro_rows", []))
    table(state.get("macro_news_rows", []))
    details(st, state.get("environment_health", {}))
    table(state.get("official_release_rows", []))
    details(st, state.get("registered_source_health", []))
    calendar_upload = st.file_uploader(
        "Additional official RBI/Fed/ECB/MOSPI/company IR calendar (ICS)", type=["ics"], key="macro_ics"
    )
    calendar_source = st.text_input("Original HTTPS calendar source URL", key="macro_source")
    if calendar_upload and st.button("Import macro/IR calendar"):
        try:
            items = parse_ics(calendar_upload.getvalue(), calendar_source)
            p = BASE / "data/macro_calendar.json"
            p.parent.mkdir(exist_ok=True)
            p.write_text(json.dumps(items), encoding="utf-8")
            st.success("Sourced calendar imported; unverified source domains remain flagged.")
        except Exception as exc:
            show_error(exc)

    with st.expander("Additional free official/company IR sources"):
        st.caption(
            "Advanced setup: import a prepared registry of official public calendars and company sources. Verify company website ownership before adding its feed. Credentials are not accepted in source links."
        )
        source_config = BASE / "data/additional_sources.json"
        if source_config.exists():
            try:
                details(st, json.loads(source_config.read_text()), "Registered sources")
            except (OSError, ValueError):
                st.warning("The source registry could not be read. Existing settings are preserved.")
        source_upload = st.file_uploader("Import a prepared public-source registry file", type=["json"], key="source_registry_file")
        if st.button("Save additional source registry locally", disabled=source_upload is None):
            try:
                from source_registry import validate_source_config

                configured = validate_source_config(json.loads(source_upload.getvalue()))
                source_config.parent.mkdir(exist_ok=True)
                source_config.write_text(json.dumps(configured, indent=2), encoding="utf-8")
                st.success(
                    "Source registry saved; refresh environment then event calendar to load these feeds."
                )
            except Exception as exc:
                show_error(exc)


elif page == "Model & Journal Research":
    st.header("Local AI/ML and trading-journey research")
    from learning_intelligence import journal_lessons, save_model, train_walk_forward

    st.warning(
        "Experimental local model; a directional classifier is not a calibrated profit probability or validated option strategy. Synthetic-trained models cannot be used as live evidence."
    )
    upload = st.file_uploader(
        "Authorized underlying OHLCV history for purged ML evaluation", type=["csv"], key="ml_history"
    )
    source = st.text_input("Dataset provider/provenance", key="ml_source")
    if upload and st.button("Train and evaluate frozen local model"):
        try:
            model = train_walk_forward(pd.read_csv(upload), source)
            path = save_model(model, BASE / "data/models")
            st.success("Model/evaluation saved: " + path.name)
            details(st, model["evaluation"])
        except Exception as exc:
            show_error(exc)
    journal = st.file_uploader(
        "Optional previous-trades CSV with net_pnl,provenance and observed mistake tags",
        type=["csv"],
        key="journey_csv",
    )
    if journal and st.button("Analyze observed trading lessons"):
        try:
            details(st, journal_lessons(pd.read_csv(journal)))
        except Exception as exc:
            show_error(exc)

elif page == "Settings & Alerts":
    st.header("Your stock alerts · maximum three per IST trading day")
    st.caption(
        "Capital, position size and actual trading remain your decision. No quantity is recommended by alerts."
    )
    from alerts import alert_records, deliver_pending
    from notifications import TelegramNotifier, diagnose_telegram, valid_bot_token

    def save_telegram_settings():
        import os
        import re

        from dotenv import set_key

        token = st.session_state.get("telegram_token_input", "").strip().strip("\"'")
        chat = st.session_state.get("telegram_chat_input", "").strip()
        if not token and not chat:
            st.session_state["telegram_save_feedback"] = (
                "error",
                "Enter a token or chat ID to update; existing saved values are retained.",
            )
            return
        if token and not valid_bot_token(token):
            st.session_state["telegram_save_feedback"] = (
                "error",
                "Token format is incomplete or contains extra text. Paste only the full numbers:characters token from BotFather.",
            )
            return
        if chat and not re.fullmatch(r"-?[0-9]+|@[A-Za-z0-9_]{5,64}", chat):
            st.session_state["telegram_save_feedback"] = (
                "error",
                "Enter the numeric chat ID from discovery, including a leading minus sign if present.",
            )
            return
        try:
            for key, value in (("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", chat)):
                if value:
                    set_key(str(BASE / ".env"), key, value)
                    os.environ[key] = value
            st.session_state["telegram_token_input"] = ""
            st.session_state["telegram_chat_input"] = ""
            st.session_state.pop("telegram_setup_diagnostic", None)
            st.session_state["telegram_save_feedback"] = (
                "success",
                "Saved locally. Input fields cleared for privacy; blank fields on the next save retain existing saved values.",
            )
        except Exception:
            st.session_state["telegram_save_feedback"] = (
                "error",
                "Could not save the local settings. Check write access to the project folder; raw error hidden.",
            )

    settings_path = BASE / "data/notification_settings.json"
    settings, settings_problem = read_display_file(settings_path)
    if any(key in settings and not isinstance(settings[key], bool) for key in ("alerts_enabled", "telegram_enabled")):
        settings_problem = "Invalid saved notification preference"
        settings = {}
    if settings_problem:
        st.error("Notification preferences could not be read. Existing settings are preserved; saving is disabled until this is repaired.")
    enabled = st.checkbox("Enable in-app research alerts", value=settings.get("alerts_enabled", False))
    telegram = st.checkbox(
        "Enable Telegram delivery from this local computer", value=settings.get("telegram_enabled", False)
    )
    if st.button("Save notification preferences", disabled=bool(settings_problem)):
        settings_path.parent.mkdir(exist_ok=True)
        settings_path.write_text(json.dumps({"alerts_enabled": enabled, "telegram_enabled": telegram}))
        st.success(
            "Preferences saved. Automatic delivery follows the local supervisor schedule while this PC is awake and online."
        )
    st.caption(
        "Telegram phone notifications require a bot you create with @BotFather, a /start message to that bot, and notifications enabled in Telegram. Enter credentials only in this app on your PC; never paste them into ChatGPT."
    )
    st.text_input("Telegram bot token (local only)", type="password", key="telegram_token_input")
    st.text_input("Telegram chat ID (local only)", type="password", key="telegram_chat_input")
    st.button("Save Telegram settings locally", on_click=save_telegram_settings)
    feedback = st.session_state.get("telegram_save_feedback")
    if feedback:
        getattr(st, feedback[0])(feedback[1])
    notifier = TelegramNotifier()
    details(st, {"Bot token saved": bool(notifier.token), "Telegram chat saved": bool(notifier.chat_id), "Telegram settings complete": notifier.configured})
    st.caption(
        "Configured means both local fields exist. Use the connection check to verify the saved token. Market hours and Zerodha login are not required for this check."
    )
    check = st.button("Check Telegram connection (no messages sent)")
    discover = st.button("Find my bot chat IDs after I send /start")
    if check or discover:
        with st.spinner("Checking the saved Telegram settings securely…"):
            st.session_state["telegram_setup_diagnostic"] = diagnose_telegram(notifier)
    diagnostic = st.session_state.get("telegram_setup_diagnostic")
    if diagnostic:
        if diagnostic.get("token_valid"):
            st.success("Saved token authenticated successfully.")
        if diagnostic.get("bot_username"):
            st.write("Open this exact bot in Telegram:", diagnostic["bot_username"])
            st.link_button(
                "Open my verified bot in Telegram", "https://t.me/" + diagnostic["bot_username"].lstrip("@")
            )
        status = diagnostic["status"]
        if status == "CHAT_FOUND":
            st.success(diagnostic["note"])
            table(diagnostic["chats"])
        elif status == "NO_CHAT_UPDATES":
            st.info(diagnostic["note"])
        else:
            st.error(label(status) + ": " + diagnostic["note"])
        with st.expander("Safe diagnostic details — no token or message contents"):
            details(st, diagnostic)
    ranked, _ = shortlist(state)
    if st.button("Evaluate current qualified alerts"):
        from alerts import emit_local_alerts

        count = emit_local_alerts(ranked.to_dict("records"), enabled, calendar=calendar)
        st.write(f"{count} new qualified alert(s).")
        if telegram:
            details(st, deliver_pending(notifier))
    table(alert_records())
    if notifier.configured and st.button("Send a Telegram setup test to my configured chat"):
        details(st, 
            notifier.send(
                {
                    "symbol": "SETUP TEST",
                    "direction": "NO TRADING SIGNAL",
                    "setup_type": "Phone notification connectivity test",
                    "as_of_utc": timestamp().isoformat(),
                }
            )
        )
    with st.expander("Export locally collected point-in-time evaluation inputs"):
        from derivatives_intelligence import OptionHistory
        from research_workflow import export_forward_snapshots

        if st.button("Prepare collected snapshot and quote exports"):
            st.download_button(
                "Download source snapshots JSON",
                json.dumps(export_forward_snapshots(), default=str),
                "forward_snapshots.json",
                "application/json",
            )
            st.download_button(
                "Download observed option quotes CSV",
                OptionHistory().export().to_csv(index=False),
                "observed_options.csv",
                "text/csv",
            )
    st.caption(
        "Automatic delivery uses the local supervisor installed during setup. Keep Windows awake and online, and check the automation panel for delivery status."
    )

elif page == "Advanced Data Sources":
    st.header("Advanced research tools")
    st.caption(
        "Original daily/intraday/options/context tools are retained below. The primary Top Three workspace applies the unified decision gates."
    )
    runpy.run_path(str(Path(__file__).resolve().parent / "advanced_workspace.py"), run_name="advanced_workspace")
