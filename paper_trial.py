"""Opt-in five-session paper trial on a user PC. Observed quotes only; no broker orders."""

from __future__ import annotations

import argparse
import io
import json
import math
import zipfile
from dataclasses import asdict
from datetime import time, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pandas as pd

from contracts import BASE, IST, Calendar, InputError, required_timestamp, safe_error, timestamp
from locking import local_lock
from opportunity_engine import ResearchWeights, rank_opportunities
from paper_simulator import PaperLedger
from risk import Costs, validate_option_candidate, validate_quote
from strategy_governance import PAPER_STRATEGY_STATUS, active_shortlist_status, paper_risk_budget
from version import VERSION
from paper_learning import daily_activity, select_paper_candidates, retry_allowed, daily_plan, learning_review, learning_markdown, week_review

MODE = "SIMULATED FROM LIVE QUOTES"
STRATEGY_FILES = (
    "collection_plan.py",
    "paper_learning.py",
    "activate_learning_week.py",
    "opportunity_engine.py",
    "timeframe_intelligence.py",
    "weekly_intelligence.py",
    "risk.py",
    "paper_trial.py",
    "paper_simulator.py",
    "paper_campaign.py",
    "contracts.py",
    "research_service.py",
    "research_workflow.py",
    "strategy_governance.py",
)


def strategy_fingerprint():
    return sha256(b"".join((BASE / name).read_bytes() for name in STRATEGY_FILES)).hexdigest()


def trial_root(directory=None):
    return Path(directory or BASE / "data/paper_trial")


def load_trial(directory=None):
    path = trial_root(directory) / "trial.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def create_trial(start, virtual_capital=1000000, calendar=None, directory=None, now=None, weights=None):
    """Separate virtual account; five actual regular-session dates, immutable baseline/settings."""
    cal = calendar or Calendar.load()
    first = required_timestamp(start).tz_convert(IST).date()
    today = timestamp(now).tz_convert(IST).date()
    if first < today:
        raise InputError("Trial cannot start in the past")
    if not math.isfinite(float(virtual_capital)) or virtual_capital <= 0:
        raise InputError("Positive virtual paper balance required; this is not real capital")
    sessions = []
    day = first
    for _ in range(40):
        if not cal.verified(day):
            raise InputError("Fetch a complete official calendar covering the trial first")
        if cal.trading_day(day):
            sessions.append(day.isoformat())
        if len(sessions) == 5:
            break
        day += timedelta(days=1)
    if len(sessions) != 5 or sessions[0] != first.isoformat():
        raise InputError("Start date must be a verified regular NSE trading session")
    root = trial_root(directory)
    root.mkdir(parents=True, exist_ok=True)
    with local_lock(root / "trial.lock", timeout=0):
        if (root / "trial.json").exists() or (root / "paper.sqlite3").exists():
            raise InputError("Existing trial is preserved; export/archive it before creating another")
        config = dict(
            trial_id=str(uuid4()),
            enabled=True,
            sessions=sessions,
            virtual_capital=float(virtual_capital),
            lots_per_trade=1,
            daily_unique_stock_cap=3,
            daily_trade_target=3,
            daily_minimum_trades=1,
            paper_selection_policy="QUALIFIED_ONLY",
            phase_id=str(uuid4()),
            research_candidate_budget=20,
            rotate_research_candidates=True,
            entry_cutoff_ist="15:10",
            flatten_from_ist="15:20",
            premium_stop_fraction=0.20,
            premium_target_fraction=0.40,
            max_risk_fraction=0.01,
            fill_deadline_seconds=120,
            weights=asdict(weights or ResearchWeights()),
            app_version=VERSION,
            strategy_fingerprint=strategy_fingerprint(),
            created_at_utc=timestamp(now).tz_convert("UTC").isoformat(),
            costs=asdict(Costs()),
            provenance=MODE,
            limitations="One-minute observed-quote sampling can miss intraminute touches. No invented fills/exits. One-lot standardized experiment, not a real-money sizing recommendation. No automatic promotion to real trading.",
        )
        PaperLedger(root / "paper.sqlite3", initial_capital=virtual_capital)
        (root / "trial.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    return config


def _record(root, kind, now, **fields):
    item = dict(
        kind=kind, observed_at_utc=timestamp(now).tz_convert("UTC").isoformat(), app_version=VERSION, **fields
    )
    with (root / "observations.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(item, default=str, allow_nan=False) + "\n")


def fetch_trial_quotes(kite, contracts, now=None):
    from options_intelligence import _timestamp_for_quote, analyse_option_quotes

    unique = {r["tradingsymbol"]: r for r in contracts}
    if not unique:
        return {}
    keys = list(
        dict.fromkeys(
            [key for r in unique.values() for key in ("NFO:" + r["tradingsymbol"], "NSE:" + r["underlying"])]
        )
    )
    raw = kite.quote(keys) or {}
    current = timestamp(now)

    class QuoteBatch:
        def quote(self, requested):
            return {k: raw[k] for k in requested if k in raw}

    results = {}
    for contract, r in unique.items():
        spot = raw.get("NSE:" + r["underlying"], {})
        cash_at = _timestamp_for_quote(spot)
        cash_price = float(spot.get("last_price") or 0)
        option = raw.get("NFO:" + contract, {})
        option_at = _timestamp_for_quote(option)
        depth = option.get("depth") or {}
        buys, sells = depth.get("buy") or [], depth.get("sell") or []
        q = {k: r[k] for k in ("tradingsymbol", "underlying", "option_type", "expiry", "strike", "lot_size")}
        q.update(
            bid=float(buys[0].get("price") or 0) if buys else 0,
            ask=float(sells[0].get("price") or 0) if sells else 0,
            bid_qty=float(buys[0].get("quantity") or 0) if buys else 0,
            ask_qty=float(sells[0].get("quantity") or 0) if sells else 0,
            volume=option.get("volume") or 0,
            oi=option.get("oi") or 0,
            quote_timestamp=option_at.isoformat() if option_at else None,
            spot_timestamp=cash_at.isoformat() if cash_at else None,
            underlying_spot=cash_price,
            source="Authorized live Zerodha quote captured for PAPER_SIM",
            assessment="UNAVAILABLE",
        )
        if cash_price > 0:
            metadata = pd.DataFrame(
                [
                    {
                        **r,
                        "instrument_type": r["option_type"],
                        "instrument_token": (r.get("option_instrument_token") or 0),
                    }
                ]
            )
            analysed = analyse_option_quotes(
                QuoteBatch(),
                metadata,
                cash_price,
                required_timestamp(r["expiry"]).date(),
                now=current.to_pydatetime(),
            )
            q.update(json.loads(analysed.to_json(orient="records"))[0])
        results[contract] = q
    return results


def tick(state=None, kite=None, now=None, calendar=None, directory=None, quotes=None):
    root = trial_root(directory)
    config = load_trial(root)
    if config is None:
        return {"status": "NOT_CONFIGURED"}
    current = timestamp(now).tz_convert(IST)
    cal = calendar or Calendar.load()
    if not cal.session_open(current):
        return {"status": "WAIT_SESSION", "note": "No paper fills outside verified regular session"}
    from research_service import load_state

    state = state if state is not None else load_state()
    with local_lock(root / "trial.lock", timeout=0):
        ledger = PaperLedger(root / "paper.sqlite3")
        rows = json.loads(ledger.positions().to_json(orient="records", date_format="iso"))
        baseline_matches = (
            config["app_version"] == VERSION and config["strategy_fingerprint"] == strategy_fingerprint()
        )
        active_session = current.date().isoformat() in config["sessions"]
        can_enter = (
            config.get("enabled", False)
            and active_session
            and baseline_matches
            and time(9, 35) <= current.time() < time(15, 10)
            and state.get("mode") == "LIVE_READ_ONLY"
            and active_shortlist_status(state, current, cal)["active_shortlist"]
        )
        candidates = []
        candidate_decisions = []
        if can_enter:
            ranked, _ = rank_opportunities(state, current, cal, ResearchWeights(**config["weights"]), limit=None)
            ranked_rows = json.loads(ranked.to_json(orient="records", date_format="iso"))
            candidates = select_paper_candidates(ranked_rows, state, config, current, cal)
            classifications = {r["symbol"]: r["paper_classification"] for r in candidates}
            candidate_decisions = [
                {**{k: r.get(k) for k in ("symbol", "direction", "option_bias", "decision", "wait_reasons", "score", "evidence_coverage_pct")},
                 "paper_classification": classifications.get(r["symbol"])}
                for r in ranked_rows
            ]
        open_rows = [r for r in rows if r["status"] in ("pending", "open", "partial")]
        contracts = open_rows + [r["option_evidence"] for r in candidates]
        if quotes is None:
            try:
                if kite is None and contracts:
                    from engine import get_kite

                    kite = get_kite()
                quotes = fetch_trial_quotes(kite, contracts, now) if contracts else {}
                if now is None:
                    current = timestamp().tz_convert(IST)
            except Exception as exc:
                _record(
                    root,
                    "DATA_FAILURE",
                    current,
                    reason=safe_error(exc),
                    actions=[{"action": "WAIT_LIVE_DATA"}],
                )
                return {**review(root, current), "status": "WAIT_DATA", "error": safe_error(exc)}
        # Keep execution time/session valid even if provider requests crossed a boundary.
        if not cal.session_open(current):
            return {"status": "WAIT_SESSION"}
        actions = []
        for p in open_rows:
            q = quotes.get(p["tradingsymbol"])
            try:
                age = (current - required_timestamp(p["signal_at"])).total_seconds()
                same_day = required_timestamp(p["signal_at"]).tz_convert(IST).date() == current.date()
                if p["status"] == "pending":
                    if (
                        not config.get("enabled")
                        or not active_session
                        or not same_day
                        or not baseline_matches
                        or current.time() >= time(15, 10)
                        or age > config["fill_deadline_seconds"]
                    ):
                        ledger.cancel(p["trade_id"], now=current)
                        actions.append({"trade_id": p["trade_id"], "action": "CANCELLED_PENDING"})
                    elif (
                        q
                        and required_timestamp(q.get("quote_timestamp")) > required_timestamp(p["created_at"])
                        and not validate_option_candidate(q, current, cal)
                    ):
                        sign = 1 if p["direction"] == "BULLISH" else -1
                        spot = float(q.get("underlying_spot") or 0)
                        denominator = sign * (spot - p["stock_invalidation"])
                        still_triggered = p.get("paper_classification") == "EXPLORATORY" or sign * (spot - p["signal_evidence"]["confirmation_trigger"]) >= 0
                        remaining_rr = (
                            sign * (p["stock_target"] - spot) / denominator if denominator > 0 else None
                        )
                        if not still_triggered or remaining_rr is None or remaining_rr < 1.5:
                            ledger.cancel(p["trade_id"], now=current)
                            actions.append(
                                {"trade_id": p["trade_id"], "action": "CANCELLED_ENTRY_MOVED_OR_INVALIDATED"}
                            )
                            continue
                        ledger.fill(p["trade_id"], q, current, cal)
                        ledger.process_quote(p["trade_id"], q, current, cal)
                        actions.append({"trade_id": p["trade_id"], "action": "FILLED_NEXT_OBSERVED_ASK"})
                    continue
                if not q or validate_quote(q, current, cal):
                    actions.append({"trade_id": p["trade_id"], "action": "WAIT_VALID_EXIT_QUOTE"})
                    continue
                force_flat = (
                    not config.get("enabled")
                    or not same_day
                    or not active_session
                    or current.time() >= time(15, 20)
                )
                spot_fresh = (
                    q.get("spot_timestamp")
                    and 0 <= (current - required_timestamp(q["spot_timestamp"])).total_seconds() <= 120
                )
                sign = 1 if p["direction"] == "BULLISH" else -1
                price = float(q.get("underlying_spot") or 0)
                stock_stop = spot_fresh and price > 0 and sign * (price - p["stock_invalidation"]) <= 0
                stock_target = spot_fresh and price > 0 and sign * (price - p["stock_target"]) >= 0
                if force_flat or stock_stop or stock_target:
                    reason = (
                        "SESSION_FLATTEN"
                        if force_flat
                        else "STOCK_INVALIDATION"
                        if stock_stop
                        else "STOCK_TARGET_REFERENCE"
                    )
                    ledger.close(p["trade_id"], q, now=current, calendar=cal, reason=reason)
                    actions.append({"trade_id": p["trade_id"], "action": reason})
                else:
                    ledger.process_quote(p["trade_id"], q, current, cal)
                    actions.append({"trade_id": p["trade_id"], "action": "MARK_OR_PREMIUM_EXIT"})
            except Exception as exc:
                actions.append({"trade_id": p["trade_id"], "action": "WAIT", "reason": safe_error(exc)})
        current_rows = json.loads(ledger.positions().to_json(orient="records", date_format="iso"))
        activity = daily_activity(current_rows, ledger.events(), current)
        if any(p["status"] in ("open", "partial", "pending")
               and required_timestamp(p["signal_at"]).tz_convert(IST).date() != current.date()
               for p in current_rows):
            can_enter = False
            actions.append({"action": "WAIT_PREVIOUS_SESSION_EXPOSURE", "reason": "An earlier session still has unresolved paper positions"})
        used = activity["filled_symbols"] | activity["reserved_symbols"]
        available_cash = ledger.performance()["cash"]
        for reserved in activity["pending"]:
            reserve = float(reserved.get("ask") or 0) * (1 + ledger.costs.slippage_bps / 10000) * int(reserved["quantity"])
            available_cash -= reserve + ledger.costs.fee(reserve, "BUY")
        if can_enter and current.time() < time(15, 10):
            for r in candidates:
                if len(used) >= 3:
                    break
                if r["symbol"] in used or not retry_allowed(r["symbol"], current_rows, current):
                    continue
                q = quotes.get(r["option_evidence"]["tradingsymbol"])
                if not q or validate_option_candidate(q, current, cal):
                    continue
                # Revalidate live remaining stock reward/risk against the quote used to queue.
                sign = 1 if r["direction"] == "BULLISH" else -1
                price = float(q.get("underlying_spot") or 0)
                risk = sign * (price - r["invalidation"])
                if risk <= 0 or sign * (r["target_zone_reference"] - price) / risk < 1.5:
                    continue
                needed = float(q["ask"]) * (1 + ledger.costs.slippage_bps / 10000) * int(q["lot_size"])
                if needed + ledger.costs.fee(needed, "BUY") > available_cash:
                    actions.append({"symbol": r["symbol"], "action": "WAIT_VIRTUAL_CASH"})
                    continue
                premium_stop = float(q["ask"]) * (1 - config["premium_stop_fraction"])
                from risk import size_option

                sizing = size_option(
                    float(q["ask"]),
                    int(q["lot_size"]),
                    available_cash,
                    premium_stop=premium_stop,
                    costs=ledger.costs,
                    max_lots=1,
                )
                risk_budget = paper_risk_budget(
                    config["virtual_capital"], config.get("max_risk_fraction", 0.01)
                )
                if sizing["lots"] < 1 or sizing["risk_at_stop"] > risk_budget:
                    actions.append({"symbol": r["symbol"], "action": "WAIT_RISK_BUDGET"})
                    continue
                contract = {
                    **q,
                    "paper_classification": r["paper_classification"],
                    "phase_id": config.get("phase_id", "ORIGINAL_BASELINE"),
                    "trial_id": config["trial_id"],
                    "signal_at": current.isoformat(),
                    "signal_evidence": r,
                    "entry_market_regime": (state.get("regime") or {}).get("regime") or (state.get("market") or {}).get("direction") or "UNKNOWN",
                    "entry_market_direction": (state.get("market") or {}).get("direction") or "UNKNOWN",
                    "direction": r["direction"],
                    "stock_invalidation": r["invalidation"],
                    "stock_target": r["target_zone_reference"],
                    "entry_stop_fraction": config["premium_stop_fraction"],
                    "entry_target_fraction": config["premium_target_fraction"],
                    "strategy_version": VERSION,
                    "strategy_status": PAPER_STRATEGY_STATUS,
                }
                ident = ledger.create(contract, 1, mode=MODE, at=current)
                available_cash -= needed + ledger.costs.fee(needed, "BUY")
                used.add(r["symbol"])
                actions.append(
                    {"trade_id": ident, "action": "QUEUED_FOR_SUBSEQUENT_QUOTE", "symbol": r["symbol"]}
                )
        _record(
            root,
            "TICK",
            current,
            status="RUNNING" if baseline_matches else "BASELINE_CHANGED_NEW_ENTRIES_BLOCKED",
            actions=actions,
            quotes=list(quotes.values()),
            candidate_decisions=candidate_decisions,
            new_entries_allowed=can_enter,
            source_health=state.get("health", {}),
        )
        result = review(root, current)
        result["actions"] = actions
        result["baseline_matches"] = baseline_matches
        (root / "latest_review.json").write_text(
            json.dumps(result, default=str, indent=2, allow_nan=False), encoding="utf-8"
        )
        return result


def review(directory=None, now=None):
    from paper_benchmark import campaign_analysis
    root = trial_root(directory)
    config = load_trial(root)
    if not config:
        return {"status": "NOT_CONFIGURED"}
    ledger = PaperLedger(root / "paper.sqlite3")
    events = ledger.events()
    rows = json.loads(ledger.positions().to_json(orient="records", date_format="iso"))
    day = timestamp(now).tz_convert(IST).date().isoformat()
    closes = [
        e
        for e in events
        if e["kind"] == "CLOSED" and required_timestamp(e["at"]).tz_convert(IST).date().isoformat() == day
    ]
    notes = []
    path = root / "observations.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if required_timestamp(event["observed_at_utc"]).tz_convert(IST).date().isoformat() == day:
                notes.append(event)
    unresolved = [r["trade_id"] for r in rows if r["status"] in ("open", "partial", "pending")]
    count = ledger.performance()["sample_size"]
    end = config["sessions"][-1]
    past_campaigns = []
    for entry in config.get("campaign_history", []):
        name = entry.get("results_archive", "")
        if name and Path(name).name == name:
            path = root / "baseline_history" / name
            if path.is_file():
                saved = json.loads(path.read_text(encoding="utf-8"))
                past_campaigns.append({"first_session": saved["config"]["sessions"][0],
                                       "last_session": saved["config"]["sessions"][-1],
                                       "saved_at": saved["generated_at_utc"],
                                       **saved["analysis"]["summary"]})
    return {
        "status": "PAPER_TRIAL_ONLY",
        "trial_id": config["trial_id"],
        "review_date_ist": day,
        "sessions": config["sessions"],
        "app_version": VERSION,
        "baseline_version": config["app_version"],
        "baseline_matches": config["app_version"] == VERSION
        and config["strategy_fingerprint"] == strategy_fingerprint(),
        "daily_observations": len(notes),
        "daily_data_failures": sum(e["kind"] == "DATA_FAILURE" for e in notes),
        "daily_quote_observations": sum(len(e.get("quotes", [])) for e in notes),
        "daily_closed_net_pnl": sum(e["payload"]["net_pnl"] for e in closes),
        "daily_exit_count": len(closes),
        "account_to_date": ledger.performance(),
        "positions": rows,
        "unresolved_trade_ids": unresolved,
        "daily_waits": sum(a["action"].startswith("WAIT") for e in notes for a in e.get("actions", [])),
        "sessions_elapsed": sum(d <= day for d in config["sessions"]),
        "trial_dates_elapsed": day > end
        or (day == end and timestamp(now).tz_convert(IST).time() >= time(15, 30)),
        "closed_trade_sample": count,
        "real_money_ready": None,
        "daily_plan": daily_plan(rows, events, notes, config, now),
        "learning_review": learning_review(rows, events, notes, config, now),
        "week_learning": week_review(rows, events, config, now),
        "campaign_analysis": campaign_analysis(rows, events, config, notes, now),
        "past_campaigns": past_campaigns,
        "review_questions": [
            "Did the trigger arrive early enough?",
            "Were quotes fresh and fills feasible after costs?",
            "Did price follow through or reverse?",
            "Were exits observed or left unresolved?",
            "Was a failure caused by data, software, execution assumptions or the strategy?",
        ],
        "learning_policy": "Record evidence-based observations and review proposals after each session. Preserve policy phases and trade history; evaluate proposed rule changes separately rather than rewriting past results.",
        "conclusion": "Daily minimum: one different stock with an observed paper entry fill; preferred target: three. Cancelled or pending attempts do not count. Continue searching after the first fill until the three-stock cap or entry cutoff. Real investing requires a separate evaluation of results.",
    }


def export_review(directory=None, now=None):
    root = trial_root(directory)
    result = review(root, now)
    if result["status"] == "NOT_CONFIGURED":
        raise InputError("Configure the local paper trial first")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("review.json", json.dumps(result, default=str, indent=2, allow_nan=False))
        bundle.writestr("trial_config.json", (root / "trial.json").read_bytes())
        bundle.writestr("learning_review.md", learning_markdown(result["learning_review"]))
        bundle.writestr("learning_review.json", json.dumps(result["learning_review"], default=str, indent=2, allow_nan=False))
        bundle.writestr("week_learning.json", json.dumps(result["week_learning"], default=str, indent=2, allow_nan=False))
        from paper_benchmark import campaign_markdown
        bundle.writestr("campaign_analysis.json", json.dumps(result["campaign_analysis"], default=str, indent=2, allow_nan=False))
        bundle.writestr("campaign_performance.md", campaign_markdown(result["campaign_analysis"]))
        bundle.writestr("trade_journal.csv", pd.DataFrame(result["campaign_analysis"]["trade_journal"]).to_csv(index=False))
        ledger = PaperLedger(root / "paper.sqlite3")
        bundle.writestr("paper_events.json", json.dumps(ledger.events(), default=str, indent=2))
        frame = ledger.positions()
        if not frame.empty:
            frame = frame.drop(columns=["signal_evidence"], errors="ignore")
            frame["provenance"] = "SIMULATED_FROM_LIVE_QUOTES"
            frame["net_pnl"] = frame["realized_pnl"]
        bundle.writestr("positions.csv", frame.to_csv(index=False))
        notes = root / "observations.jsonl"
        if notes.exists():
            bundle.writestr("quote_observations.jsonl", notes.read_bytes())
        history = root / "baseline_history"
        if history.exists():
            for saved in sorted(history.glob("*.json")):
                bundle.writestr("baseline_history/" + saved.name, saved.read_bytes())
        bundle.writestr(
            "READ_FIRST.txt",
            "PAPER_SIM from observed quotes, never broker executions. Review source freshness, unresolved trades, costs and small sample size. Do not include credentials or token-bearing URLs when sharing. Never auto-switch to real money.",
        )
    return output.getvalue()


def pause_trial(directory=None):
    root = trial_root(directory)
    with local_lock(root / "trial.lock", timeout=0):
        config = load_trial(root)
        if not config:
            raise InputError("No paper trial is configured")
        config["enabled"] = False
        path = root / "trial.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(config, indent=2), encoding="utf-8")
        temporary.replace(path)
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["tick", "review"])
    args = parser.parse_args()
    try:
        if args.action == "tick":
            result = tick()
            print(json.dumps({"status": result["status"], "actions": result.get("actions", [])}, default=str))
        else:
            root = trial_root()
            payload = export_review(root)
            path = root / ("daily_review_" + timestamp().tz_convert(IST).strftime("%Y%m%d") + ".zip")
            path.write_bytes(payload)
            print("Paper review saved locally: " + path.name)
    except Exception as exc:
        print(safe_error(exc))
        raise SystemExit(1)
