"""Atomic maximum THREE unique-stock research alerts per IST session, with durable outbox."""

from __future__ import annotations

import json
import sqlite3
from hashlib import sha256
from pathlib import Path

import pandas as pd

from contracts import BASE, IST, Calendar, required_timestamp, timestamp
from risk import validate_option_candidate


def _database(directory):
    directory = Path(directory or BASE / "data")
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "alerts.sqlite3", timeout=15)
    db.execute("CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS alert_outbox(id TEXT PRIMARY KEY,session_date TEXT NOT NULL,symbol TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,delivery_note TEXT,UNIQUE(session_date,symbol))"
    )
    # Preserve older local records and count them toward the day budget.
    for ident, raw in db.execute("SELECT id,payload FROM alerts").fetchall():
        try:
            row = json.loads(raw)
            at = row.get("timestamp_ist") or row.get("as_of_utc")
            day = str(required_timestamp(at).tz_convert(IST).date())
            db.execute(
                "INSERT OR IGNORE INTO alert_outbox VALUES(?,?,?,?,?,?)",
                (ident, day, row["symbol"], raw, "LEGACY_RECORDED", "Migrated local record; not resent"),
            )
        except (ValueError, TypeError, KeyError):
            continue
    db.commit()
    return db


def emit_local_alerts(candidates, enabled=False, now=None, calendar=None, directory=None):
    if not enabled:
        return 0
    candidates = json.loads(pd.DataFrame(candidates).to_json(orient="records", date_format="iso"))
    current = timestamp(now).tz_convert(IST)
    cal = calendar or Calendar.load()
    if not cal.session_open(current):
        return 0
    db = _database(directory)
    count = 0
    day = str(current.date())
    try:
        db.execute("BEGIN IMMEDIATE")
        used = db.execute("SELECT COUNT(*) FROM alert_outbox WHERE session_date=?", (day,)).fetchone()[0]
        for r in candidates:
            if used >= 3:
                break
            if r.get("decision") != "TRADE WATCH" or r.get("alert_eligible") is not True:
                continue
            try:
                if not 0 <= (current - required_timestamp(r["as_of_utc"])).total_seconds() <= 120:
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            option = r.get("option_evidence")
            if str(r.get("symbol", "")).replace(" ", "").upper() in {
                "NIFTY",
                "NIFTY50",
                "BANKNIFTY",
                "NIFTYBANK",
                "FINNIFTY",
                "MIDCPNIFTY",
                "NIFTYNXT50",
                "SENSEX",
                "BANKEX",
            }:
                continue
            if option and (
                str(option.get("underlying", "")).upper() != str(r["symbol"]).upper()
                or option.get("option_type")
                != (
                    "CE"
                    if r.get("direction") == "BULLISH"
                    else "PE"
                    if r.get("direction") == "BEARISH"
                    else None
                )
            ):
                continue
            if not option or validate_option_candidate(option, current, cal):
                continue
            ident = sha256((day + ":" + str(r["symbol"]).upper()).encode()).hexdigest()
            payload = {
                **r,
                "timestamp_ist": current.isoformat(),
                "source": "Seven-factor stock research pipeline",
                "capital_mode": "USER_MANAGES_CAPITAL_AND_ORDERS",
                "quantity_recommended": None,
            }
            raw = json.dumps(payload, default=str, allow_nan=False)
            inserted = db.execute(
                "INSERT OR IGNORE INTO alert_outbox VALUES(?,?,?,?,?,?)",
                (ident, day, r["symbol"], raw, "PENDING", None),
            ).rowcount
            if inserted:
                db.execute("INSERT OR IGNORE INTO alerts VALUES(?,?)", (ident, raw))
                used += 1
                count += 1
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
    return count


def alert_records(directory=None):
    with _database(directory) as db:
        return [
            dict(
                id=r[0],
                session_date=r[1],
                symbol=r[2],
                payload=json.loads(r[3]),
                status=r[4],
                delivery_note=r[5],
            )
            for r in db.execute("SELECT * FROM alert_outbox ORDER BY rowid DESC")
        ]


def deliver_pending(notifier, directory=None, now=None, calendar=None):
    current = timestamp(now).tz_convert(IST)
    cal = calendar or Calendar.load()
    db = _database(directory)
    results = []
    try:
        for ident, day, raw in db.execute(
            "SELECT id,session_date,payload FROM alert_outbox WHERE status='PENDING'"
        ).fetchall():
            payload = json.loads(raw)
            age = (current - required_timestamp(payload.get("timestamp_ist"))).total_seconds()
            if day != str(current.date()) or not 0 <= age <= 120 or not cal.session_open(current):
                db.execute(
                    "UPDATE alert_outbox SET status='EXPIRED',delivery_note='Session closed or alert expired; not sent late' WHERE id=?",
                    (ident,),
                )
                continue
            db.execute("BEGIN IMMEDIATE") if not db.in_transaction else None
            claimed = db.execute(
                "UPDATE alert_outbox SET status='SENDING' WHERE id=? AND status='PENDING'", (ident,)
            ).rowcount
            db.commit()
            if not claimed:
                continue
            result = notifier.send(json.loads(raw))
            status = result["status"]
            db.execute(
                "UPDATE alert_outbox SET status=?,delivery_note=? WHERE id=?",
                (status, json.dumps(result), ident),
            )
            db.commit()
            results.append(result)
        db.commit()
        return results
    finally:
        db.close()
