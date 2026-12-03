"""Explicit policy-phase activation; preserves ledger, dates and old baselines."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from contracts import InputError, timestamp
from locking import local_lock
from paper_learning import QUALIFIED, EXPLORATORY
from paper_simulator import PaperLedger
from paper_trial import load_trial, strategy_fingerprint, trial_root
from version import VERSION

OLD_VERSION = "4.0.3"
OLD_FINGERPRINT = "1b0da4f128245f684a5a43f120fe9ef5713e365c2f64afaa9fe15f6645b8e7b1"
PRIOR_404_FINGERPRINT = "7421c2512d6c11f2ae9254e21776696777d6d57438923eed35ec46b461921e2c"
PRIOR_405_FINGERPRINT = "3d63537b58048a3b9de68401fbcbec1111018056d6afc038bd16b6391400ff7c"


def check_activation(directory=None, admission=None):
    root = trial_root(directory)
    cfg = load_trial(root)
    if cfg is None or not (root / "paper.sqlite3").is_file():
        raise InputError("An existing trial and its ledger are required. They were not replaced or reset.")
    try:
        with sqlite3.connect((root / "paper.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as db:
            first = db.execute("SELECT kind FROM events ORDER BY seq LIMIT 1").fetchone()
            if not first or first[0] != "ACCOUNT_CREATED":
                raise ValueError("Account history missing")
    except (sqlite3.Error, ValueError):
        raise InputError("The existing ledger could not be verified. It was not replaced or initialized.") from None
    admission = cfg.get("paper_selection_policy", QUALIFIED) if admission is None else admission
    if admission not in (QUALIFIED, EXPLORATORY):
        raise InputError("Choose a supported paper admission policy")
    known = ((cfg["app_version"] == OLD_VERSION and cfg["strategy_fingerprint"] == OLD_FINGERPRINT)
             or (cfg["app_version"] == "4.0.4" and cfg["strategy_fingerprint"] == PRIOR_404_FINGERPRINT)
             or (cfg["app_version"] == "4.0.5" and cfg["strategy_fingerprint"] == PRIOR_405_FINGERPRINT)
             or (cfg["app_version"] == "4.0.7" and cfg["strategy_fingerprint"] == strategy_fingerprint())
             or (cfg["app_version"] == VERSION and cfg["strategy_fingerprint"] == strategy_fingerprint()))
    if not known:
        raise InputError("The saved baseline is not a recognized source version. Preserve the trial and review it before activation.")
    if any(cfg.get(k) != v for k, v in {"daily_unique_stock_cap": 3, "lots_per_trade": 1,
                                       "premium_stop_fraction": .2, "premium_target_fraction": .4,
                                       "entry_cutoff_ist": "15:10", "flatten_from_ist": "15:20"}.items()):
        raise InputError("Custom trial risk settings need review before activating this learning policy. Existing settings were preserved.")
    positions = PaperLedger(root / "paper.sqlite3").positions()
    if not positions.empty and not positions.status.isin(["closed", "cancelled"]).all():
        raise InputError("Open or pending paper positions remain. Keep the current automation running until they resolve; the trial was not changed.")
    return cfg


def activate_learning_week(directory=None, admission=None, now=None):
    root = trial_root(directory)
    with local_lock(root / "trial.lock", timeout=0):
        cfg = check_activation(root, admission)
        admission = cfg.get("paper_selection_policy", QUALIFIED) if admission is None else admission
        if (cfg["app_version"] == VERSION and cfg["strategy_fingerprint"] == strategy_fingerprint()
                and cfg.get("paper_selection_policy") == admission and cfg.get("daily_trade_target") == 3
                and cfg.get("daily_minimum_trades") == 1):
            return {"status": "LEARNING_POLICY_ALREADY_ACTIVE", "phase_id": cfg.get("phase_id")}
        at = timestamp(now).tz_convert("UTC")
        history = root / "baseline_history"
        history.mkdir(exist_ok=True)
        backup = history / ("before_learning_phase_" + at.strftime("%Y%m%d_%H%M%S_%f") + ".json")
        backup.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        change = {
            "at_utc": at.isoformat(), "from_version": cfg["app_version"],
            "from_fingerprint": cfg["strategy_fingerprint"],
            "from_phase_id": cfg.get("phase_id", "ORIGINAL_BASELINE"),
            "from_policy": cfg.get("paper_selection_policy", QUALIFIED),
            "to_version": VERSION, "to_fingerprint": strategy_fingerprint(), "to_policy": admission,
            "reason": "Versioned forward-campaign, observation and reporting update. Preserve admission choice, stop/target rules, ledger and prior outcomes. Prospective STT changes are recorded separately when an expired campaign is renewed.",
        }
        cfg.setdefault("baseline_changes", []).append(change)
        cfg.update(app_version=VERSION, strategy_fingerprint=strategy_fingerprint(),
                   phase_id=str(uuid4()), phase_started_at_utc=at.isoformat(),
                   daily_trade_target=3, daily_minimum_trades=1, paper_selection_policy=admission,
                   research_candidate_budget=20, rotate_research_candidates=True,
                   exploratory_after_ist="10:15")
        temporary = root / "trial.learning.tmp"
        temporary.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        temporary.replace(root / "trial.json")
        return {"status": "LEARNING_PHASE_ACTIVATED", "phase_id": cfg["phase_id"], "change": change,
                "note": "Existing sessions, enabled/paused state, fees, balance and ledger are preserved. New trades have a new policy phase; old outcomes are not rewritten."}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--renew-current-week", action="store_true")
    args = parser.parse_args()
    try:
        result = check_activation(args.directory) if args.check_only else activate_learning_week(args.directory)
        if args.renew_current_week and not args.check_only:
            from paper_campaign import renew_campaign, week_window, refresh_campaign_calendar
            from contracts import IST
            cfg = load_trial(args.directory)
            cal = refresh_campaign_calendar(trial_root(args.directory).parent)
            if timestamp().tz_convert(IST).date().isoformat() > cfg["sessions"][-1]:
                first, last = week_window()
                result = renew_campaign(first, last, args.directory, cal)
                print("Forward sessions: " + ", ".join(result["sessions"]))
        print("Activation compatibility verified." if args.check_only else result["status"])
    except InputError as exc:
        print(str(exc))
        raise SystemExit(1)
