"""Replay a recorded IST session through the automatic trial in an isolated ledger."""
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from contracts import IST, InputError, required_timestamp
from evaluation import validate_snapshot
from paper_learning import EXPLORATORY, QUALIFIED
from paper_trial import create_trial, tick


def replay_session(snapshots, calendar, policy=QUALIFIED, capital=100000):
    if policy not in (QUALIFIED, EXPLORATORY):
        raise InputError("Choose a supported paper admission policy")
    records = sorted(((required_timestamp(s["as_of_utc"]).tz_convert(IST), s["state"]) for s in snapshots),
                     key=lambda pair: pair[0])
    if not records or len({at.date() for at, _ in records}) != 1:
        raise InputError("Select captures from one recorded trading day")
    records = [(at, state) for at, state in records if calendar.session_open(at)]
    if not records:
        raise InputError("No captures during verified regular trading hours")
    if len({at for at, _ in records}) != len(records):
        raise InputError("Ambiguous duplicate capture time")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = records[0][0]
        cfg = create_trial(first.date(), capital, calendar, root, first)
        cfg["paper_selection_policy"] = policy
        (root / "trial.json").write_text(json.dumps(cfg))
        for at, state in records:
            validate_snapshot(state, at)
            if state.get("mode") != "LIVE_READ_ONLY":
                raise InputError("Recorded live-source snapshots required")
            quotes = {}
            for symbol, rows in state.get("options", {}).items():
                for row in rows:
                    if row.get("source") != "Zerodha Kite quote" or row.get("underlying") != symbol:
                        raise InputError("Option book lacks matching stock and broker provenance")
                    quotes[row["tradingsymbol"]] = row
            report = tick(state, now=at, calendar=calendar, directory=root, quotes=quotes)
        blockers = Counter()
        actions = Counter()
        for line in (root / "observations.jsonl").read_text().splitlines():
            obs = json.loads(line)
            actions.update(item["action"] for item in obs["actions"])
            for decision in obs["candidate_decisions"]:
                blockers.update(filter(None, (decision.get("wait_reasons") or "").split(" | ")))
        return {"mode": "Historical snapshot replay", "admission": policy, "session": str(first.date()),
                "captures": len(records), "actions": dict(actions), "rejection_counts": dict(blockers.most_common()),
                "pending": sum(p["status"] == "pending" for p in report["positions"]),
                "open": report["campaign_analysis"]["unresolved_filled_positions"],
                "closed": report["campaign_analysis"]["summary"]["closed_trades"],
                "trades": report["campaign_analysis"]["trade_journal"]}
