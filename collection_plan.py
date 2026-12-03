"""One bounded candidate set per research cycle; collection status is not trade eligibility."""

from __future__ import annotations

from hashlib import sha256
import json
from uuid import uuid4

from contracts import IST, InputError, required_timestamp, timestamp


def _universe(state):
    return list(dict.fromkeys(r["symbol"] for r in state.get("analyses", [])))


def _signature(state):
    return sha256(json.dumps({
        "mode": state.get("mode"),
        "scan": state.get("scan_metadata", {}).get("as_of_utc"),
        "stocks": [(r["symbol"], r.get("candle_date")) for r in state.get("analyses", [])],
    }, sort_keys=True).encode()).hexdigest()


def begin_collection(state, limit=10, now=None, force=False, rotating=False):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("A live collection plan requires live read-only mode")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2500:
        raise InputError("Collection budget must be a positive whole number, at most 2500")
    current = timestamp(now)
    previous = state.get("collection_plan") or {}
    if not isinstance(previous, dict):
        previous = {}
    try:
        age = (current - required_timestamp(previous.get("created_at_utc"))).total_seconds()
        selected = previous.get("symbols")
        valid_symbols = (isinstance(selected, list) and len(selected) <= limit
                         and len(selected) == len(set(selected)) and set(selected).issubset(_universe(state)))
        reusable = (valid_symbols and 0 <= age <= 900 and previous.get("universe_signature") == _signature(state)
                    and previous.get("budget") == limit
                    and previous.get("rotating", False) == rotating
                    and previous.get("session_date") == current.tz_convert(IST).date().isoformat())
    except (TypeError, ValueError, KeyError):
        reusable = False
    if reusable and not force:
        return list(previous["symbols"])
    # Use exactly the configured ranking that supplies the dashboard. No private
    # watchlist ordering, invented score, threshold relaxation or final rerank here.
    from research_service import shortlist
    ranked, _ = shortlist(state, now=current, limit=None if rotating else limit)
    known = set(_universe(state))
    ordered = list(dict.fromkeys(s for s in ranked.get("symbol", []) if s in known))
    symbols = ordered[:limit]
    if rotating and len(ordered) > limit:
        priority = ordered[:max(1, limit // 2)]
        history = state.get("collection_history", {})
        day = current.tz_convert(IST).date().isoformat()
        remaining = [s for s in ordered if s not in priority]
        remaining.sort(key=lambda s: (history.get(s, {}).get("session_date") == day,
                                      history.get(s, {}).get("checked_at_utc", ""), ordered.index(s)))
        symbols = priority + remaining[:limit - len(priority)]
    state["collection_plan"] = {
        "cycle_id": str(uuid4()), "created_at_utc": current.tz_convert("UTC").isoformat(),
        "session_date": current.tz_convert(IST).date().isoformat(),
        "universe_signature": _signature(state), "budget": limit,
        "rotating": rotating,
        "eligible_stock_count": len(known), "symbols": symbols, "attempts": {},
        "selection_note": "Current ranked candidates, selected once before chart and derivatives collection. The rest of the daily universe is not claimed to have received deep checks this cycle.",
    }
    return symbols


def collection_symbols(state, symbols=None, limit=10, now=None):
    if symbols is None:
        return begin_collection(state, limit=limit, now=now)
    result = list(dict.fromkeys(symbols))
    if len(result) > limit or any(s not in set(_universe(state)) for s in result):
        raise InputError("Collection symbols must come from the scanned universe and fit the budget")
    return result


def prepare_collection(state):
    from paper_trial import load_trial
    config = load_trial() or {}
    budget = int(config.get("research_candidate_budget", 10))
    begin_collection(state, limit=budget, force=True, rotating=config.get("rotate_research_candidates") is True)
    return state


def record_attempt(state, symbol, source, outcome, now=None):
    plan = state.get("collection_plan") or {}
    if symbol not in plan.get("symbols", []):
        return
    plan.setdefault("attempts", {}).setdefault(symbol, {})[source] = {
        "outcome": outcome, "checked_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
    }
    if all(key in plan["attempts"][symbol] for key in ("futures", "options", "charts")):
        state.setdefault("collection_history", {})[symbol] = {
            "session_date": plan["session_date"], "checked_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
        }


def collection_coverage(state):
    plan = state.get("collection_plan") or {}
    rows = []
    for symbol in plan.get("symbols", []):
        attempts = plan.get("attempts", {}).get(symbol, {})
        rows.append({
            "symbol": symbol,
            **{source: attempts.get(source, {}).get("outcome", "NOT_ATTEMPTED") for source in ("futures", "options", "charts")},
            "all_sources_attempted": all(source in attempts for source in ("futures", "options", "charts")),
        })
    return {
        "cycle_id": plan.get("cycle_id"), "planned_candidates": len(rows),
        "eligible_stock_count": plan.get("eligible_stock_count"),
        "candidates_with_all_sources_attempted": sum(r["all_sources_attempted"] for r in rows),
        "rows": rows,
        "note": "Attempted does not mean valid, aligned, fresh or eligible. Stock entry rules and quote gates are evaluated separately. No collection attempt is not proof of an illiquid contract.",
    }
