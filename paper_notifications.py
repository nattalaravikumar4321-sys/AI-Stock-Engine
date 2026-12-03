"""Opt-in, durable PAPER event/summary messages; never real executions or new signals."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from contracts import BASE, IST, timestamp
from notifications import TelegramNotifier
from paper_simulator import PaperLedger


def database(directory=None):
    root = Path(directory or BASE / "data")
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "paper_notifications.sqlite3", timeout=15)
    db.execute("CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY, text TEXT, status TEXT, updated TEXT)")
    db.commit()
    return db


def enqueue(key, message, directory=None, now=None):
    with database(directory) as db:
        db.execute(
            "INSERT OR IGNORE INTO outbox VALUES(?,?,?,?)",
            (key, message, "PENDING", timestamp(now).isoformat()),
        )


def queue_events(trial_directory, directory=None, now=None):
    root = Path(trial_directory)
    if not (root / "paper.sqlite3").exists() or not (root / "trial.json").exists():
        return
    trial = json.loads((root / "trial.json").read_text())
    ledger = PaperLedger(root / "paper.sqlite3")
    positions = {p["trade_id"]: p for p in ledger.positions().to_dict("records")}
    for event in ledger.events():
        if event["kind"] not in ("FILLED", "CLOSED", "CANCELLED"):
            continue
        p = positions.get(event["trade_id"], {})
        d = event["payload"]
        lines = [
            "AI Stock Engine · PAPER " + event["kind"],
            str(p.get("tradingsymbol", event["trade_id"])),
            "Paper admission: " + str(p.get("paper_classification") or "LEGACY_QUALIFIED"),
            "Recorded: " + timestamp(event["at"]).tz_convert(IST).isoformat(),
        ]
        if event["kind"] == "FILLED":
            lines += [
                f"Simulated fill ₹{d['price']:.2f} · virtual quantity {d['quantity']}",
                f"Premium stop ₹{d['stop']:.2f} · target ₹{d['target']:.2f}",
            ]
        elif event["kind"] == "CLOSED":
            lines += [
                f"Simulated exit ₹{d['price']:.2f} · virtual quantity {d['quantity']}",
                f"Net realized P&L for this exit ₹{d['net_pnl']:.2f} · {d['reason']}",
            ]
        else:
            lines += ["Pending simulation cancelled; no new executed position implied."]
        lines += ["Simulation from observed quotes. No broker order. Stops are not guaranteed fills."]
        enqueue(trial["trial_id"] + ":" + event["event_id"], "\n".join(lines), directory, now)


def queue_summary(report, directory=None, now=None):
    enqueue(
        report["trial_id"] + ":DAILY:" + report["review_date_ist"],
        "\n".join(
            [
                "AI Stock Engine · DAILY PAPER REVIEW · " + report["review_date_ist"],
                f"Daily entry progress: {report.get('daily_plan', {}).get('filled_stocks', 0)} filled · minimum 1 / target 3 · {report.get('daily_plan', {}).get('objective_status', 'UNAVAILABLE')}",
                f"Exits today: {report['daily_exit_count']} · net realized P&L ₹{report['daily_closed_net_pnl']:.2f}",
                f"Unresolved positions: {len(report['unresolved_trade_ids'])}",
                f"Recorded data failures: {report['daily_data_failures']}",
                f"Baseline matches: {report['baseline_matches']}",
                "Learning review saved locally; observations do not automatically change trading rules.",
                "Review ZIP saved locally under data/paper_trial. No broker executions or guaranteed returns.",
            ]
        ),
        directory,
        now,
    )


def deliver(enabled=False, notifier=None, directory=None, now=None):
    if not enabled:
        return []
    notifier = notifier or TelegramNotifier()
    if not notifier.configured:
        return []
    current = timestamp(now)
    outcomes = []
    with database(directory) as db:
        rows = db.execute(
            "SELECT id,text,status,updated FROM outbox WHERE status IN ('PENDING','RETRY_LATER') ORDER BY rowid LIMIT 5"
        ).fetchall()
    for key, message, status, updated in rows:
        if status == "RETRY_LATER" and (current - timestamp(updated)).total_seconds() < 60:
            continue
        with database(directory) as db:
            db.execute("BEGIN IMMEDIATE")
            claimed = db.execute(
                "UPDATE outbox SET status='SENDING',updated=? WHERE id=? AND status IN ('PENDING','RETRY_LATER')",
                (current.isoformat(), key),
            ).rowcount
        if not claimed:
            continue
        try:
            result = notifier.send_text(message)
            outcome = result["status"]
        except Exception:
            outcome = "UNKNOWN"
        # Acknowledgement failures are not automatically retried: avoid duplicate results.
        with database(directory) as db:
            db.execute("UPDATE outbox SET status=?,updated=? WHERE id=?", (outcome, current.isoformat(), key))
        outcomes.append({"id": key, "status": outcome})
    return outcomes
