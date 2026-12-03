"""Local five-session supervisor. One process; research and observed-quote paper jobs only."""

from __future__ import annotations

import json
import os
import sqlite3
import time as clock
from concurrent.futures import ThreadPoolExecutor
from datetime import time
from pathlib import Path

from contracts import BASE, IST, Calendar, safe_error, timestamp
from locking import local_lock


def due_jobs(now, sessions, calendar, has_positions=False):
    t = timestamp(now).tz_convert(IST)
    day = t.date().isoformat()
    if not calendar.verified(t.date()) or not calendar.trading_day(t.date()):
        return []
    active = day in sessions
    jobs = []
    if (active or has_positions) and time(9, 20) <= t.time() < time(15, 26):
        jobs.append((day + ":paper:" + t.strftime("%H%M"), "paper"))
    if not active:
        if time(7, 50) <= t.time() < time(9, 15):
            key = ":premarket" if t.time() < time(9, 5) else ":open_refresh"
            jobs.append((day + key, "premarket"))
        return jobs
    if time(7, 30) <= t.time() < time(15, 25):
        jobs.append((day + ":readiness", "readiness"))
    if time(7, 50) <= t.time() < time(9, 5):
        jobs.append((day + ":premarket", "premarket"))
    elif time(9, 5) <= t.time() < time(9, 15):
        jobs.append((day + ":open_refresh", "premarket"))
    elif time(9, 35) <= t.time() < time(15, 25):
        bucket = (t.hour * 60 + t.minute - 575) // 5
        jobs.append((day + ":intraday:" + str(bucket), "intraday"))
    if time(14, 45) <= t.time() < time(15, 30):
        jobs.append((day + ":btst", "btst"))
    if t.time() >= time(16):
        jobs.append((day + ":review", "review"))
    return jobs


class Supervisor:
    def __init__(self, directory=None, workers=True):
        self.root = Path(directory or BASE / "data")
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "autopilot.sqlite3"
        with self.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,status TEXT,updated TEXT,note TEXT)"
            )
            db.execute("UPDATE jobs SET status='INTERRUPTED' WHERE status='RUNNING'")
        self.pool = ThreadPoolExecutor(max_workers=3) if workers else None
        self.running = {}
        self.auth_at = None
        self.auth_ok = False
        self.status = {"pid": os.getpid(), "state": "STARTING", "research_stage": None}

    def db(self):
        return sqlite3.connect(self.path, timeout=15)

    def save(self, now=None):
        self.status["heartbeat_utc"] = timestamp(now).tz_convert("UTC").isoformat()
        self.status["running"] = dict(self.running)
        with local_lock(self.root / "autopilot_status.lock"):
            temp = self.root / "autopilot_status.tmp"
            temp.write_text(json.dumps(dict(self.status), default=str, indent=2), encoding="utf-8")
            temp.replace(self.root / "autopilot_status.json")

    def claim(self, key, kind, now):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT status,updated FROM jobs WHERE id=?", (key,)).fetchone()
            if old and (
                old[0] in ("SUCCESS", "RUNNING") or (timestamp(now) - timestamp(old[1])).total_seconds() < 60
            ):
                return False
            db.execute(
                "INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?)",
                (key, kind, "RUNNING", timestamp(now).isoformat(), "Started"),
            )
        return True

    def stage(self, value):
        self.status["research_stage"] = value
        self.save()

    def execute(self, key, kind):
        current_stage = None

        def record_stage(value):
            nonlocal current_stage
            current_stage = value
            self.stage(value)

        try:
            from paper_notifications import queue_events, queue_summary
            from paper_trial import export_review, review, tick
            from paper_learning import save_learning_review
            from scheduled_report import run

            if kind == "readiness":
                from readiness import check_readiness

                rows = json.loads(check_readiness(live=True).to_json(orient="records"))
                at = timestamp().tz_convert("UTC").isoformat()
                payload = {"at_utc": at, "rows": rows}
                temp = self.root / "auto_readiness.tmp"
                temp.write_text(json.dumps(payload), encoding="utf-8")
                temp.replace(self.root / "auto_readiness.json")
                self.status["readiness"] = rows
                self.status["readiness_at"] = at
            elif kind == "paper":
                result = tick(directory=self.root / "paper_trial")
                self.status["last_paper"] = {"status": result["status"], "at_utc": timestamp().isoformat()}
                if result.get("daily_plan"):
                    self.status["daily_trade_progress"] = result["daily_plan"]
                queue_events(self.root / "paper_trial", self.root)
            elif kind == "review":
                report = review(self.root / "paper_trial")
                if report["status"] == "NOT_CONFIGURED":
                    raise ValueError("Trial not configured")
                save_learning_review(self.root / "paper_trial", report["learning_review"])
                payload = export_review(self.root / "paper_trial")
                (
                    self.root
                    / "paper_trial"
                    / ("daily_review_" + report["review_date_ist"].replace("-", "") + ".zip")
                ).write_bytes(payload)
                queue_events(self.root / "paper_trial", self.root)
                queue_summary(report, self.root)
                self.status["last_review"] = {
                    "date": report["review_date_ist"],
                    "net_pnl": report["daily_closed_net_pnl"],
                    "unresolved": len(report["unresolved_trade_ids"]),
                }
            else:
                report = run(kind, alerts=True, telegram=True, progress=record_stage)
                self.status["last_research"] = {
                    "at_ist": report["generated_at_ist"],
                    "workflow": kind,
                    "candidates": [
                        {
                            k: r.get(k)
                            for k in ("symbol", "decision", "score", "evidence_coverage_pct", "wait_reasons")
                        }
                        for r in report["shortlist"]
                    ],
                }
            status, note = "SUCCESS", "Completed; inspect source health and decisions"
        except Exception as exc:
            status, note = "FAILED", safe_error(exc)
            if current_stage:
                note = f"{current_stage} — {note}"
            self.status["last_error"] = {"job": kind, "note": note, "at_utc": timestamp().isoformat()}
        finally:
            with self.db() as db:
                db.execute(
                    "UPDATE jobs SET status=?,updated=?,note=? WHERE id=?",
                    (status, timestamp().isoformat(), note, key),
                )
            self.running.pop(
                "paper" if kind == "paper" else "review" if kind == "review" else "research", None
            )
            self.save()

    def step(self, now=None, calendar=None, authenticate=None, submit=None):
        from engine import get_kite
        from paper_trial import load_trial

        current = timestamp(now).tz_convert(IST)
        config = self.root / "autopilot_settings.json"
        if not config.exists() or not json.loads(config.read_text(encoding="utf-8-sig")).get("enabled"):
            self.status["state"] = "DISABLED"
            self.save(current)
            return
        cal = calendar or Calendar.load()
        trial = load_trial(self.root / "paper_trial")
        morning = time(7, 50) <= current.time() < time(9, 15)
        if not trial and not morning:
            self.status["state"] = "TRIAL_NOT_CONFIGURED"
            self.save(current)
            return
        trial = trial or {}
        sessions = trial.get("sessions", [])
        from paper_trial import strategy_fingerprint
        from version import VERSION

        self.status["paper_entries_enabled"] = bool(trial.get("enabled"))
        self.status["baseline_matches"] = (
            trial["app_version"] == VERSION and trial["strategy_fingerprint"] == strategy_fingerprint()
        )
        if not cal.verified(current.date()):
            self.status["state"] = "OFFICIAL_CALENDAR_REQUIRED"
            self.save(current)
            return
        if not cal.trading_day(current.date()):
            self.status["state"] = "NON_TRADING_DAY"
            self.save(current)
            return
        # Account creation creates one event; inspect actual positions without changing rules.
        from paper_simulator import PaperLedger

        positions = PaperLedger(self.root / "paper_trial/paper.sqlite3").positions() if trial else None
        exposure = positions is not None and not positions.empty and positions.status.isin(["pending", "open", "partial"]).any()
        if sessions and current.date().isoformat() > sessions[-1] and not exposure and not morning:
            self.status["state"] = "FIVE_SESSION_TRIAL_FINISHED"
            self.status["note"] = "Saved paper dates have ended. Open Paper Trial & Daily Review and schedule the next paper week. History is preserved."
            self.save(current)
            return
        self.status.pop("note", None)
        jobs = due_jobs(current, sessions, cal, exposure)
        from premarket_intelligence import retry_due
        if retry_due(self.root,current):
            jobs.append((current.date().isoformat()+":premarket_retry","premarket"))
        needs_broker = any(kind not in ("review",) for _, kind in jobs) or (
            current.date().isoformat() in sessions and time(7, 30) <= current.time() < time(15, 25)
        )
        if needs_broker and (self.auth_at is None or (current - self.auth_at).total_seconds() >= 60):
            try:
                self.auth_ok = bool((authenticate or (lambda: get_kite().profile()))())
            except Exception:
                self.auth_ok = False
            self.auth_at = current
        if needs_broker and not self.auth_ok:
            self.status["state"] = "ZERODHA_LOGIN_OR_CONNECTION_REQUIRED"
            self.save(current)
            return
        self.status["state"] = "RUNNING" if self.running else "WATCHING_SCHEDULE"
        for key, kind in jobs:
            group = "paper" if kind == "paper" else "review" if kind == "review" else "research"
            if group in self.running:
                continue
            if not self.claim(key, kind, current):
                continue
            self.running[group] = kind
            (submit or self.pool.submit)(self.execute, key, kind)
        self.save(current)

    def messages(self):
        from paper_notifications import database, deliver

        settings = self.root / "notification_settings.json"
        enabled = settings.exists() and json.loads(settings.read_text(encoding="utf-8-sig")).get(
            "telegram_enabled", False
        )
        result = deliver(enabled=enabled, directory=self.root)
        with database(self.root) as db:
            self.status["paper_message_counts"] = dict(
                db.execute("SELECT status,COUNT(*) FROM outbox GROUP BY status")
            )
        if result:
            self.status["last_paper_notifications"] = result


def main():
    try:
        with local_lock(BASE / "data/autopilot_process.lock", timeout=0):
            service = Supervisor()
            last_messages = 0
            login_day = None
            while True:
                try:
                    if os.name == "nt":
                        import ctypes

                        local = timestamp().tz_convert(IST)
                        cal = Calendar.load()
                        awake = (
                            cal.verified(local.date())
                            and cal.trading_day(local.date())
                            and time(7, 30) <= local.time() < time(16, 15)
                            and service.status.get("state") != "FIVE_SESSION_TRIAL_FINISHED"
                        )
                        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if awake else 0x80000000)
                    service.step()
                    if service.status["state"] == "ZERODHA_LOGIN_OR_CONNECTION_REQUIRED":
                        day = timestamp().tz_convert(IST).date().isoformat()
                        if login_day != day:
                            from paper_notifications import enqueue

                            enqueue(
                                "LOGIN:" + day,
                                "AI Stock Engine · PAPER automation needs today's local Zerodha login or a working broker connection. Open the local dashboard. No broker orders are placed.",
                            )
                            from morning_launcher import ensure_login

                            ensure_login(open_browser=True)
                            login_day = day
                    if clock.monotonic() - last_messages >= 30:
                        service.messages()
                        last_messages = clock.monotonic()
                except Exception as exc:
                    service.status["last_error"] = {"note": safe_error(exc)}
                    service.save()
                clock.sleep(5)
    except Exception:
        # A second launcher must not create another supervisor or duplicate jobs.
        return


if __name__ == "__main__":
    main()
