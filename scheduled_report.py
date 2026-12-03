"""One-shot scheduled workflow, usable by the provided local Windows Task Scheduler installer."""

from __future__ import annotations

import argparse
import sqlite3
import json
from datetime import time

from alerts import deliver_pending, emit_local_alerts
from collection_plan import prepare_collection
from contracts import BASE, IST, Calendar, InputError, log_event, safe_error, timestamp
from locking import exclusive_workflow
from notifications import TelegramNotifier
from research_service import (
    load_state,
    refresh_confirmations,
    refresh_context,
    refresh_filings,
    run_scan,
    save_state,
    shortlist,
)
from research_workflow import (
    build_report,
    capture_point_in_time,
    refresh_derivatives,
    refresh_earnings,
    refresh_environment,
    refresh_event_calendar,
    refresh_models,
    refresh_quote_batch,
    refresh_relatives,
)


@exclusive_workflow
def run(workflow, alerts=False, telegram=False, progress=None):
    if workflow not in ("premarket", "intraday", "btst"):
        raise InputError("Unknown scheduled workflow")
    now = timestamp().tz_convert(IST)
    cal = Calendar.load()
    if not cal.verified(now.date()) or not cal.trading_day(now.date()):
        raise InputError("Official calendar unavailable or non-trading day; no scheduled report")
    if workflow == "premarket" and not time(7, 50) <= now.time() < time(9, 15):
        raise InputError("Premarket report window: 07:50–09:15 IST")
    if workflow == "btst" and not time(14, 45) <= now.time() < time(15, 30):
        raise InputError("BTST report window: 14:45–15:30 IST")
    if workflow == "intraday" and not cal.session_open(now):
        raise InputError("Intraday report requires regular session")
    from premarket_intelligence import Run
    tracker = Run(BASE / "data", now, cal) if workflow == "premarket" else None
    try:
        report = _collect(workflow, alerts, telegram, progress, now, cal, tracker)
    except Exception as exc:
        if tracker:
            tracker.fail(safe_error(exc))
        raise
    if tracker:
        stages = tracker.data["stages"]
        tracker.data["retry_needed"] = (not tracker.data.get("shortlist") or
            not any(i["status"]=="Completed" for i in stages["indices"]["items"]) or
            not any(i["status"]=="Completed" for i in stages["contracts"]["items"][:2]))
        tracker.data["finished"] = timestamp().tz_convert(IST).isoformat()
        tracker.save()
    return report


def _collect(workflow, alerts, telegram, progress, now, cal, tracker):
    state = load_state()
    def begin(key):
        if tracker:
            tracker.begin(key)

    def finish(key):
        if tracker:
            tracker.finish(key, state)


    def stage(label):
        if progress:
            progress(label)

    date = now.date().isoformat()
    begin("scan")
    if state.get("mode") != "LIVE_READ_ONLY" or state.get("scan_session") != date:
        stage("Scanning current NSE stock-options universe")
        def scan_progress(done, total, symbol, success, failed):
            stage(f"Stock scan {done}/{total} · {symbol} · {failed} failures")
            if tracker and (done % 10 == 0 or done == total):
                tracker.data["scan_progress"] = {"checked": done, "universe": total, "failed": failed}
                tracker.save()
        state = run_scan(
            mode="LIVE_READ_ONLY",
            all_symbols=True,
            progress=scan_progress if tracker or progress else None,
        )
        state["scan_session"] = date
    finish("scan")
    begin("indices")
    stage("Market indices and sector membership")
    state = refresh_context(state)
    state = refresh_relatives(state)
    finish("indices")
    begin("filings")
    stage("Official company announcements")
    state = refresh_filings(state)
    finish("filings")
    begin("world")
    stage("Global and Indian environment")
    state = refresh_environment(state)
    if tracker:
        from premarket_intelligence import auction_observations
        observed = timestamp().tz_convert(IST)
        state["auction_rows"] = []
        state["auction_status"] = "Awaiting market opening"
        if time(9) <= observed.time() < time(9,15):
            try:
                state["auction_rows"] = auction_observations(observed, {r["symbol"] for r in state.get("analyses",[])})
                state["auction_status"] = "Completed" if state["auction_rows"] else "Data unavailable"
            except Exception as exc:
                state["auction_status"] = "Failed"
                state["auction_error"] = safe_error(exc)
    finish("world")
    begin("events")
    stage("Corporate event calendar")
    state = refresh_event_calendar(state)
    finish("events")
    begin("earnings")
    stage("Earnings research")
    state = refresh_earnings(state)
    finish("earnings")
    begin("plan")
    stage("Choosing one shared stock list for chart and derivatives collection")
    prepare_collection(state)
    selected = state["collection_plan"]["symbols"]
    budget = state["collection_plan"]["budget"]
    finish("plan")
    begin("contracts")
    stage("Futures and option contracts")
    state = refresh_derivatives(state, preliminary=workflow == "premarket", symbols=selected, limit=budget)
    if tracker:
        from premarket_intelligence import previous_option_books
        try:
            state["previous_option_books"] = previous_option_books(BASE / "data/option_snapshots.sqlite3", cal.previous_session(now.date()), set(selected))
        except (ValueError, OSError, sqlite3.Error) as exc:
            state["previous_option_books"] = []
            tracker.data["option_history_issue"] = safe_error(exc)
    finish("contracts")
    state.pop("previous_option_books", None)
    if workflow != "premarket":
        stage("Completed chart and entry confirmations")
        state = refresh_confirmations(state, max_symbols=budget, symbols=selected)
        stage("Optional local model research")
        state = refresh_models(state)
        stage("Final fresh stock and option quotes")
        state = refresh_quote_batch(state)
        capture_point_in_time(state)
    save_state(state)
    begin("rank")
    ranked, _ = shortlist(state)
    if tracker:
        tracker.finish("rank", state, ranked)
    current = timestamp().tz_convert(IST)
    report = build_report(state, workflow, current)
    if workflow == "intraday":
        from premarket_intelligence import save_confirmation
        save_confirmation(BASE / "data", current, state, ranked)
    directory = BASE / "data/reports"
    directory.mkdir(parents=True, exist_ok=True)
    stem = current.strftime("%Y%m%d_%H%M%S") + "_" + workflow
    (directory / (stem + ".json")).write_text(
        json.dumps(report, indent=2, default=str, allow_nan=False), encoding="utf-8"
    )
    ranked.to_csv(directory / (stem + ".csv"), index=False)
    preferences = BASE / "data/notification_settings.json"
    if preferences.exists():
        local_settings = json.loads(preferences.read_text())
        alerts = local_settings.get("alerts_enabled", False)
        telegram = local_settings.get("telegram_enabled", False)
    count = emit_local_alerts(ranked.to_dict("records"), alerts, current, cal)
    delivered = deliver_pending(TelegramNotifier(), now=current) if telegram else []
    log_event(
        "scheduled_report_completed", workflow=workflow, new_alerts=count, delivery_count=len(delivered)
    )
    stage("Research finished; inspect decisions and source coverage")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workflow", choices=["premarket", "intraday", "btst"])
    parser.add_argument("--alerts", action="store_true")
    parser.add_argument("--telegram", action="store_true")
    args = parser.parse_args()
    try:
        run(args.workflow, args.alerts, args.telegram)
    except Exception as exc:
        log_event("scheduled_report_failed", workflow=args.workflow, error_type=type(exc).__name__)
        print(safe_error(exc))
        raise SystemExit(1)
