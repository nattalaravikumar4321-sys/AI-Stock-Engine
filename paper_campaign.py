"""Calendar-bounded forward paper campaigns; preserve the existing account/history."""
from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta, time
import json
from uuid import uuid4
from pathlib import Path

from contracts import Calendar, InputError, IST, required_timestamp, timestamp
from locking import local_lock
from paper_simulator import PaperLedger
from risk import Costs

STT_SOURCE = "https://www.nseindia.com/static/products-services/equity-derivatives-securities-transaction-tax"


def refresh_campaign_calendar(data_directory, now=None):
    """Install the sourced 2026 snapshot, retaining any newer cached closures."""
    path = Path(data_directory) / "calendar.json"
    if timestamp(now).tz_convert(IST).year != 2026:
        return Calendar.load(path)
    reference = json.loads((Path(__file__).parent / "assets/nse_calendar_2026.json").read_text(encoding="utf-8"))
    original = path.read_text(encoding="utf-8") if path.exists() else None
    existing = json.loads(original) if original else None
    cal = Calendar.from_dict(existing) if existing else Calendar()
    today = timestamp(now).tz_convert(IST).date()
    if cal.verified(today):
        merged = dict(existing)
        merged["holidays"] = sorted(set(existing["holidays"]) | {
            d for d in reference["holidays"] if existing["start"] <= d <= existing["end"]
        })
        merged["additional_verified_document"] = reference["source_document"]
    else:
        merged = reference
    result = Calendar.from_dict(merged)
    if existing != merged:
        path.parent.mkdir(parents=True, exist_ok=True)
        if original:
            backup = path.parent / "calendar_backups"
            backup.mkdir(exist_ok=True)
            (backup / ("before-406-" + uuid4().hex + ".json")).write_text(original, encoding="utf-8")
        temporary = path.with_suffix(".benchmark.tmp")
        temporary.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        temporary.replace(path)
    return result


def week_window(now=None):
    local = timestamp(now).tz_convert(IST)
    day = local.date()
    monday = day - timedelta(days=day.weekday())
    if day.weekday() > 4:
        monday += timedelta(days=7)
    first = max(day, monday)
    if day.weekday() <= 4 and local.time() >= time(15, 10):
        first += timedelta(days=1)
    if first > monday + timedelta(days=4):
        first = monday + timedelta(days=7)
        monday = first
    return first, monday + timedelta(days=4)


def campaign_sessions(start, end, calendar=None, now=None):
    cal = calendar or Calendar.load()
    first, last = (required_timestamp(d).tz_convert(IST).date() for d in (start, end))
    today = timestamp(now).tz_convert(IST).date()
    if first < today or last < first or (last - first).days > 31:
        raise InputError("Choose a forward date range, starting today or later, of at most 32 calendar days")
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    if not all(cal.verified(d) for d in days):
        raise InputError("Refresh the official NSE calendar to cover every date in this campaign")
    after_cutoff = timestamp(now).tz_convert(IST).time() >= time(15, 10)
    sessions = [d.isoformat() for d in days if cal.trading_day(d) and not (d == today and after_cutoff)]
    if not sessions:
        raise InputError("This range has no verified regular NSE sessions")
    return sessions


def renew_campaign(start, end, directory=None, calendar=None, now=None):
    from paper_trial import load_trial, trial_root, strategy_fingerprint
    from version import VERSION

    root = trial_root(directory)
    sessions = campaign_sessions(start, end, calendar, now)
    with local_lock(root / "trial.lock", timeout=0):
        cfg = load_trial(root)
        if not cfg or not (root / "paper.sqlite3").is_file():
            raise InputError("An existing verified paper trial and ledger are required")
        if cfg.get("app_version") != VERSION or cfg.get("strategy_fingerprint") != strategy_fingerprint():
            raise InputError("Update and verify the saved strategy baseline before renewing its dates")
        if cfg["sessions"] == sessions:
            return {"status": "CAMPAIGN_ALREADY_SCHEDULED", "sessions": sessions}
        today = timestamp(now).tz_convert(IST).date().isoformat()
        if today <= cfg["sessions"][-1]:
            raise InputError("The existing campaign has not ended. Its dates and outcomes were preserved")
        ledger = PaperLedger(root / "paper.sqlite3")
        positions = ledger.positions()
        if not positions.empty and not positions.status.isin(["closed", "cancelled"]).all():
            raise InputError("Resolve all open or pending positions first; keep existing exit checks running")
        at = timestamp(now).tz_convert("UTC")
        saved = json.dumps(cfg, indent=2)
        history = root / "baseline_history"
        history.mkdir(exist_ok=True)
        backup = history / ("before_campaign_" + at.strftime("%Y%m%d_%H%M%S_%f") + ".json")
        backup.write_text(saved, encoding="utf-8")
        from paper_benchmark import campaign_analysis
        rows = json.loads(ledger.positions().to_json(orient="records", date_format="iso"))
        snapshot = {"generated_at_utc": at.isoformat(), "config": cfg,
                    "analysis": campaign_analysis(rows, ledger.events(), cfg, now=now)}
        archive = history / ("campaign_results_" + at.strftime("%Y%m%d_%H%M%S_%f") + ".json")
        archive.write_text(json.dumps(snapshot, indent=2, allow_nan=False), encoding="utf-8")
        cfg.setdefault("campaign_history", []).append({
            "campaign_id": cfg.get("campaign_id", cfg["trial_id"]),
            "sessions": cfg["sessions"], "phase_id": cfg.get("phase_id"),
            "archived_at_utc": at.isoformat(), "config_backup": backup.name,
            "results_archive": archive.name,
        })
        # Keep custom fee/slippage assumptions; update only the documented STT rate.
        costs = asdict(ledger.costs)
        costs["stt_sell_rate"] = .0015
        cfg.update(sessions=sessions, campaign_id=str(uuid4()), phase_id=str(uuid4()),
                   phase_started_at_utc=at.isoformat(), campaign_started_at_utc=at.isoformat(),
                   costs=costs, cost_source=STT_SOURCE,
                   cost_note="Option-sale STT 0.15%; other charges and slippage remain saved estimates")
        temporary = root / "trial.campaign.tmp"
        temporary.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        ledger.change_costs(Costs(**costs), "New forward campaign; option-sale STT effective 1 April 2026; " + STT_SOURCE, at)
        temporary.replace(root / "trial.json")
        return {"status": "CAMPAIGN_RENEWED", "sessions": sessions,
                "enabled": cfg.get("enabled", False),
                "note": "Same virtual account, balance and immutable history; saved admission and pause state retained"}
