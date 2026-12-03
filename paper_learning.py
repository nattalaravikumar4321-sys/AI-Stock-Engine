"""Three-slot daily paper objective and evidence-based learning; never broker orders."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from contracts import IST, InputError, required_timestamp, timestamp
from locking import local_lock
from opportunity_engine import select_option
from risk import validate_option_candidate
from timeframe_intelligence import frame_is_fresh

QUALIFIED = "QUALIFIED_ONLY"
EXPLORATORY = "QUALIFIED_THEN_EXPLORATORY"


def policy(config):
    value = config.get("paper_selection_policy", QUALIFIED)
    if value not in (QUALIFIED, EXPLORATORY):
        raise InputError("Unknown paper-selection policy; new entries blocked")
    if config.get("daily_trade_target", 3) != 3:
        raise InputError("This learning experiment requires a three-stock daily target")
    minimum = config.get("daily_minimum_trades", 1)
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum != 1:
        raise InputError("This learning experiment requires a one-stock daily minimum")
    return value


def objective_status(filled_count, active, enabled, before_cutoff):
    if filled_count >= 3:
        return "TARGET_REACHED"
    if filled_count >= 1:
        return "MINIMUM_REACHED"
    if not active:
        return "OUTSIDE_TRIAL_DATES"
    if not enabled:
        return "ENTRIES_PAUSED"
    return "SEARCHING" if before_cutoff else "MINIMUM_MISSED"


def same_day(value, day):
    try:
        return required_timestamp(value).tz_convert(IST).date().isoformat() == day
    except (TypeError, ValueError):
        return False


def daily_activity(positions, events, now=None):
    day = timestamp(now).tz_convert(IST).date().isoformat()
    by_id = {p["trade_id"]: p for p in positions}
    fills = [e for e in events if e["kind"] == "FILLED" and same_day(e["at"], day)]
    filled_ids = list(dict.fromkeys(e["trade_id"] for e in fills))
    filled = [by_id[i] for i in filled_ids if i in by_id]
    pending = [p for p in positions if p["status"] == "pending" and same_day(p.get("signal_at"), day)]
    return {"day": day, "filled": filled, "pending": pending,
            "filled_symbols": {p["underlying"] for p in filled},
            "reserved_symbols": {p["underlying"] for p in pending}}


def select_paper_candidates(ranked, state, config, now, calendar):
    """Preserve research labels. Exploratory admission is an explicit paper policy only."""
    admission = policy(config)
    qualified, exploratory = [], []
    for raw in ranked:
        row = dict(raw)
        if row.get("alert_eligible") is True:
            qualified.append({**row, "paper_classification": "QUALIFIED"})
            continue
        if admission != EXPLORATORY or timestamp(now).tz_convert(IST).strftime("%H:%M") < config.get("exploratory_after_ist", "10:15"):
            continue
        # Missing fundamentals/context/candles do not become a usable paper example.
        stock = next((r for r in state.get("analyses", []) if r["symbol"] == row["symbol"]), {})
        if (stock.get("freshness") != "FRESH" or stock.get("calendar_verified") is not True
                or not stock.get("weekly_ready") or row.get("direction") not in ("BULLISH", "BEARISH")):
            continue
        frames = state.get("timeframes", {}).get(row["symbol"], {}).get("frames", {})
        if not all(key in frames and frame_is_fresh(frames[key], int(key), now, calendar) for key in ("5", "15", "60")):
            continue
        # A dated event risk, unavailable context, or excess price extension still blocks admission.
        blockers = str(row.get("wait_reasons") or "")
        if any(text in blockers for text in ("Daily source synthetic/stale", "Five-session stock/benchmark/sector evidence incomplete", "Near-term earnings", "Recorded corporate-event review blocks", "coverage missing/stale", "Market/sector confirmation incomplete", "Extended beyond", "extended beyond", "Insufficient remaining")):
            continue
        q = select_option(state.get("options", {}).get(row["symbol"], []), row["direction"], now, calendar)
        if not q or validate_option_candidate(q, now, calendar):
            continue
        if any(row.get(key) is None for key in ("confirmation_trigger", "invalidation", "target_zone_reference")):
            continue
        exploratory.append({**row, "option_evidence": q, "paper_classification": "EXPLORATORY"})
    return qualified + exploratory


def retry_allowed(symbol, positions, now, max_attempts=3, cooldown_seconds=300):
    day = timestamp(now).tz_convert(IST).date().isoformat()
    attempts = [p for p in positions if p["underlying"] == symbol and same_day(p.get("signal_at"), day)]
    if len(attempts) >= max_attempts:
        return False
    cancelled = [p for p in attempts if p["status"] == "cancelled"]
    if cancelled:
        latest = max(required_timestamp(p["last_event_at"]) for p in cancelled)
        if (timestamp(now) - latest).total_seconds() < cooldown_seconds:
            return False
    return True


def daily_plan(positions, events, notes, config, now=None):
    current = timestamp(now).tz_convert(IST)
    activity = daily_activity(positions, events, current)
    day = activity["day"]
    decisions = next((n.get("candidate_decisions", []) for n in reversed(notes) if n.get("candidate_decisions")), [])
    by_symbol = {r["symbol"]: r for r in decisions}
    evidence_failures = Counter()
    for row in decisions:
        for reason in str(row.get("wait_reasons") or "").split(" | "):
            if reason:
                evidence_failures[reason] += 1
    rows = []
    occupied = set()
    for status, items in (("FILLED", activity["filled"]), ("PENDING", activity["pending"])):
        for p in items:
            if p["underlying"] in occupied:
                continue
            occupied.add(p["underlying"])
            rows.append({"slot": len(rows) + 1, "symbol": p["underlying"], "contract": p["tradingsymbol"],
                         "status": p["status"].upper() if status == "FILLED" else status,
                         "paper_classification": p.get("paper_classification") or "LEGACY_QUALIFIED",
                         "filled": status == "FILLED", "trade_id": p["trade_id"],
                         "entry_premium": p.get("price"), "stop_premium": p.get("stop"),
                         "target_premium": p.get("target"), "realized_pnl": p.get("realized_pnl")})
    for row in decisions:
        if len(rows) >= 3:
            break
        if row["symbol"] in occupied or not row.get("paper_classification"):
            continue
        occupied.add(row["symbol"])
        rows.append({"slot": len(rows) + 1, "symbol": row["symbol"], "status": "CANDIDATE",
                     "paper_classification": row["paper_classification"], "filled": False,
                     "reason": "Waiting for a new valid quote, available virtual cash and an entry slot"})
    active = day in config.get("sessions", [])
    before_cutoff = current.strftime("%H:%M") < config.get("entry_cutoff_ist", "15:10")
    filled_count = len(activity["filled_symbols"])
    observation = None
    if filled_count == 0 and decisions:
        # Observation only: do not relax a gate, create a pending entry or count a fill.
        best = max(decisions, key=lambda row: float(row.get("score") or 0))
        observation = {k: best.get(k) for k in ("symbol", "direction", "option_bias", "score", "evidence_coverage_pct", "wait_reasons")}
        observation.update(status="OBSERVATION_ONLY", tradable=False,
                           note="Highest-ranked candidate from the latest saved paper check. Not an entry or a measured missed profit.")
    status = objective_status(filled_count, active, config.get("enabled"), before_cutoff)
    while len(rows) < 3:
        rows.append({"slot": len(rows) + 1, "symbol": None,
                     "status": "SEARCHING" if active and before_cutoff and config.get("enabled") else "UNFILLED",
                     "filled": False, "reason": "No usable qualifying entry recorded for this slot"})
    return {"date": day, "minimum": 1, "target": 3, "filled_stocks": filled_count,
            "minimum_met": filled_count >= 1, "target_met": filled_count >= 3,
            "pending_stocks": len(activity["reserved_symbols"]), "remaining_slots": max(0, 3 - filled_count),
            "objective_status": status, "policy": policy(config), "slots": rows[:3],
            "observation_candidate": observation,
            "candidate_blockers": [{"reason": k, "stocks_in_last_check": v} for k, v in evidence_failures.most_common(8)],
            "data_failure_checks": sum(n.get("kind") == "DATA_FAILURE" for n in notes),
            "note": "Daily minimum: one different stock with an observed entry fill; preferred target: three. One or two fills meet the minimum and research continues toward three until the cutoff. Pending entries and failed attempts do not count. Missing valid entry prices are reported rather than filled retrospectively."}


def learning_review(positions, events, notes, config, now=None):
    plan = daily_plan(positions, events, notes, config, now)
    activity = daily_activity(positions, events, now)
    outcomes, proposals = [], []
    for p in activity["filled"]:
        closes = [e for e in events if e["trade_id"] == p["trade_id"] and e["kind"] == "CLOSED"]
        last = closes[-1]["payload"] if closes else {}
        closed = p["status"] == "closed"
        net = p.get("realized_pnl", 0)
        evidence = p.get("signal_evidence") or {}
        outcomes.append({"symbol": p["underlying"], "contract": p["tradingsymbol"], "status": p["status"],
                         "classification": p.get("paper_classification") or "LEGACY_QUALIFIED",
                         "strategy_version": p.get("strategy_version", "UNKNOWN"),
                         "phase_id": p.get("phase_id") or "ORIGINAL_BASELINE",
                         "entry_premium": p.get("price"), "stop_premium": p.get("stop"),
                         "target_premium": p.get("target"), "exit_reason": last.get("reason"),
                         "net_realized_pnl": net, "fully_closed": closed,
                         "entry_score": evidence.get("score"), "setup": evidence.get("setup_type"),
                         "entry_blockers": evidence.get("wait_reasons"),
                         "observation": ("Position remains open; the trade result is incomplete" if not closed else
                                         "Closed with a positive result after recorded charges" if net > 0 else
                                         "Closed with a negative result after recorded charges" if net < 0 else "Closed at recorded break-even")})
        if closed and net < 0:
            proposals.append({"symbol": p["underlying"], "status": "REVIEW_REQUIRED",
                              "question": "Review entry timing, spread, recorded setup and exit reason. One loss does not identify its cause or justify changing a rule."})
    if plan["objective_status"] == "MINIMUM_MISSED":
        proposals.append({"status": "REVIEW_REQUIRED", "question": "The daily minimum of one filled stock was missed. Separate missing-data and execution failures from setup rejections using the recorded blockers."})
    closed = [r for r in outcomes if r["fully_closed"]]
    exit_counts = Counter(r["exit_reason"] for r in closed)
    facts = [f"{len(closed)} fully closed trades in today's entry cohort; net recorded result {sum(r['net_realized_pnl'] for r in closed):.2f} after charges."]
    facts += [f"{count} closed trade(s) recorded exit reason {reason}." for reason, count in exit_counts.items()]
    if any(not r["fully_closed"] for r in outcomes):
        facts.append("Some entry-cohort outcomes are still incomplete; evaluate them again after a valid exit.")
    return {"date": plan["date"], "trial_id": config["trial_id"], "phase_id": config.get("phase_id", "ORIGINAL_BASELINE"),
            "daily_objective": plan, "trade_observations": outcomes, "review_proposals": proposals,
            "observed_findings": facts,
            "real_money_readiness": "NOT_ESTABLISHED", "rules_auto_changed": False,
            "conclusion": "Review actual results and unfinished positions before proposing a separately versioned change. Three entries or a profitable week does not establish reliable profitability; broker orders remain disabled."}


def learning_markdown(report):
    plan = report["daily_objective"]
    lines = ["# Daily paper-trading learning review", "", report["date"], "",
             f"Daily entry progress: {plan['filled_stocks']} stocks filled; minimum 1, preferred target 3.",
             "Daily minimum: " + ("met" if plan["minimum_met"] else "not yet met" if plan["objective_status"] == "SEARCHING" else "not met"),
             "Objective status: " + plan["objective_status"].replace("_", " ").lower(), "",
             "| Stock | Classification | Position | Net realized P&L | Observation |",
             "| --- | --- | --- | ---: | --- |"]
    for row in report["trade_observations"]:
        lines.append(f"| {row['symbol']} | {row['classification']} | {row['status']} | {row['net_realized_pnl']:.2f} | {row['observation']} |")
    if not report["trade_observations"]:
        lines.append("| No entry fills recorded | — | — | — | No measured trade outcome to learn from yet |")
    lines += ["", "## Items for review", ""]
    lines += ["- " + finding for finding in report.get("observed_findings", [])]
    lines += ["- " + p["question"] for p in report["review_proposals"]] or ["- Continue collecting comparable observations; no automatic rule change is justified."]
    lines += ["", report["conclusion"]]
    return "\n".join(lines) + "\n"


def week_review(positions, events, config, now=None):
    current = timestamp(now).tz_convert(IST)
    days = []
    for day in config["sessions"]:
        future = day > current.date().isoformat()
        activity = daily_activity(positions, events, day + " 12:00+05:30")
        filled = len(activity["filled_symbols"])
        before_cutoff = day == current.date().isoformat() and current.strftime("%H:%M") < config.get("entry_cutoff_ist", "15:10")
        days.append({"date": day, "minimum": 1, "target": 3, "filled_stocks": None if future else filled,
                     "minimum_met": None if future else filled >= 1,
                     "status": "UPCOMING" if future else objective_status(filled, True, config.get("enabled") if day == current.date().isoformat() else True, before_cutoff)})
    groups = {}
    for p in positions:
        if p["status"] != "closed" or not any(same_day(p.get("signal_at"), d) for d in config["sessions"]):
            continue
        key = (p.get("strategy_version") or "UNKNOWN", p.get("phase_id") or "ORIGINAL_BASELINE", p.get("paper_classification") or "LEGACY_QUALIFIED")
        g = groups.setdefault(key, {"strategy_version": key[0], "phase_id": key[1], "classification": key[2],
                                    "closed_trades": 0, "wins": 0, "net_pnl": 0.0, "recorded_charges": 0.0})
        g["closed_trades"] += 1
        g["wins"] += p["realized_pnl"] > 0
        g["net_pnl"] += p["realized_pnl"]
        g["recorded_charges"] += p.get("entry_fee", 0) + p.get("exit_fees", 0)
    return {"days": days, "results_by_phase_and_admission": list(groups.values()),
            "unresolved_positions": sum(p["status"] in ("open", "partial", "pending") for p in positions),
            "real_investing_decision": "SEPARATE_END_OF_WEEK_REVIEW_REQUIRED",
            "note": "Compare qualified and exploratory trades separately, include charges and unfinished exits, and preserve every policy phase. The small weekly sample is not automatic approval for real investing."}


def save_learning_review(root, report, now=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, sort_keys=True, allow_nan=False)
    digest = sha256(payload.encode()).hexdigest()
    with local_lock(root / "learning_review.lock"):
        with sqlite3.connect(root / "learning_journal.sqlite3", timeout=15) as db:
            db.execute("CREATE TABLE IF NOT EXISTS reviews(trial TEXT,day TEXT,digest TEXT,recorded_at TEXT,payload TEXT,PRIMARY KEY(trial,day,digest))")
            db.execute("INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?)", (report["trial_id"], report["date"], digest, timestamp(now).isoformat(), payload))
        for suffix, content in (("json", payload), ("md", learning_markdown(report))):
            path = root / ("learning_" + report["date"].replace("-", "") + "." + suffix)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(content, encoding="utf-8")
            temporary.replace(path)
    return digest
