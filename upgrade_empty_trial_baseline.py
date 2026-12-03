"""Explicit, audited data-repair baseline update, restricted to a trial with no trade events."""

from __future__ import annotations

import json

from contracts import InputError, timestamp
from locking import local_lock
from paper_simulator import PaperLedger
from paper_trial import load_trial, strategy_fingerprint, trial_root
from version import VERSION

OLD_FINGERPRINT = "0771e201bb5e9fb642110a53a47224fa0b31b0f9f1722001eeda979424787e00"


def upgrade_empty_trial(directory=None, now=None):
    root = trial_root(directory)
    with local_lock(root / "trial.lock", timeout=0):
        config = load_trial(root)
        if config is None:
            return {"status": "NO_TRIAL_CONFIGURED"}
        fingerprint = strategy_fingerprint()
        if config["app_version"] == VERSION and config["strategy_fingerprint"] == fingerprint:
            return {"status": "BASELINE_ALREADY_CURRENT"}
        if config["app_version"] != "4.0.2" or config["strategy_fingerprint"] != OLD_FINGERPRINT:
            raise InputError(
                "Unknown prior baseline; preserved unchanged. Review it before starting another experiment."
            )
        if not (root / "paper.sqlite3").is_file():
            raise InputError("Existing trial ledger is missing; baseline preserved unchanged")
        events = PaperLedger(root / "paper.sqlite3").events()
        if any(e["kind"] != "ACCOUNT_CREATED" for e in events):
            raise InputError(
                "Trial contains trade events. Baseline preserved; new entries remain blocked. Existing exit management must continue."
            )
        at = timestamp(now).tz_convert("UTC")
        history = root / "baseline_history"
        history.mkdir(exist_ok=True)
        backup = history / ("before_data_repair_" + at.strftime("%Y%m%d_%H%M%S_%f") + ".json")
        backup.write_text(json.dumps(config, indent=2), encoding="utf-8")
        change = dict(
            at_utc=at.isoformat(),
            from_version=config["app_version"],
            from_fingerprint=config["strategy_fingerprint"],
            to_version=VERSION,
            to_fingerprint=fingerprint,
            reason="Explicit 4.0.3 data-format and official-membership repair; no trial trade events exist. Scoring weights, thresholds, stops and targets are unchanged.",
        )
        config.setdefault("baseline_changes", []).append(change)
        config.update(app_version=VERSION, strategy_fingerprint=fingerprint)
        temp = root / "trial.repair.tmp"
        temp.write_text(json.dumps(config, indent=2), encoding="utf-8")
        temp.replace(root / "trial.json")
        return {
            "status": "EMPTY_TRIAL_BASELINE_UPDATED",
            "change": change,
            "note": "Dates, enabled state, virtual balance, fees and rules retained. Ledger and observations preserved.",
        }


if __name__ == "__main__":
    try:
        print(json.dumps(upgrade_empty_trial(), indent=2))
    except InputError as exc:
        print(str(exc))
        raise SystemExit(1)
