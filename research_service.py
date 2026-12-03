"""Persisted research workspace and source-health contracts used by UI and CLI."""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from pathlib import Path
from threading import RLock

import pandas as pd

from contracts import (
    BASE,
    IST,
    UTC,
    Calendar,
    InputError,
    Mode,
    log_event,
    required_timestamp,
    safe_error,
    timestamp,
)
from corporate_intelligence import fetch_corporate_announcements
from engine import get_kite, load_nse_equity_universe, scan
from intraday_analysis import analyze_intraday, analyze_intraday15
from market_context import build_market_context
from sector_intelligence import build_sector_context
from timeframe_intelligence import multi_timeframe

STATE = BASE / "data/research.json"
_STATE_LOCK = RLock()


def load_state(path=None):
    p = Path(path or STATE)
    return (
        json.loads(p.read_text(encoding="utf-8"))
        if p.exists()
        else {"analyses": [], "health": {}, "mode": str(Mode.OFFLINE_DEMO)}
    )


def save_state(state, path=None):
    p = Path(path or STATE)
    from locking import local_lock

    with _STATE_LOCK, local_lock(p.with_suffix(".lock")):
        p.parent.mkdir(exist_ok=True, parents=True)
        if p.exists():
            current = json.loads(p.read_text(encoding="utf-8"))
            if current.get("mode") == state.get("mode"):
                # A slow context refresh cannot overwrite a newer background scan.
                if current.get("scan_metadata", {}).get("as_of_utc", "") > state.get("scan_metadata", {}).get(
                    "as_of_utc", ""
                ):
                    for key in ("analyses", "scan_metadata", "scan_failures"):
                        if key in current:
                            state[key] = current[key]
                for key, value in current.get("health", {}).items():
                    prior = state.setdefault("health", {}).get(key, {})
                    if value.get("retrieved_at_utc", "") > prior.get("retrieved_at_utc", ""):
                        state["health"][key] = value
                        groups = {
                            "market": ("market", "market_rows", "market_meta"),
                            "sectors": ("sectors", "sectors_rows", "sectors_meta"),
                            "filings": ("filings", "filings_refreshed_at"),
                        }
                        for field in groups.get(key, ()):
                            if field in current:
                                state[field] = current[field]
                            else:
                                state.pop(field, None)
                        if key.startswith("intraday:"):
                            symbol = key.split(":", 1)[1]
                            for field in ("intraday", "intraday15"):
                                values = state.setdefault(field, {})
                                if symbol in current.get(field, {}):
                                    values[symbol] = current[field][symbol]
                                else:
                                    values.pop(symbol, None)
                            state["intraday_rows"] = [
                                r for r in state.get("intraday_rows", []) if r.get("symbol") != symbol
                            ] + [r for r in current.get("intraday_rows", []) if r.get("symbol") == symbol]
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, default=str, allow_nan=False, indent=2), encoding="utf-8")
        tmp.replace(p)


def records(frame):
    return json.loads(pd.DataFrame(frame).to_json(orient="records", date_format="iso"))


def health(state, key, status, source, observed_at=None, error=None):
    state.setdefault("health", {})[key] = dict(
        status=status,
        source=source,
        observed_at=observed_at,
        retrieved_at_utc=timestamp().tz_convert(UTC).isoformat(),
        missing_reason=error,
    )
    log_event("source_health", source=key, status=status)


def run_scan(mode="OFFLINE_DEMO", limit=10, all_symbols=False, symbols=None, resume=False, progress=None):
    if mode not in ("OFFLINE_DEMO", "LIVE_READ_ONLY"):
        raise InputError("Select demo or live read-only for research")
    result, failures, meta = scan(
        mode="sample" if mode == "OFFLINE_DEMO" else "zerodha",
        max_symbols=limit,
        scan_all=all_symbols,
        selected_symbols=symbols,
        progress_callback=progress,
        fno_only=True,
        checkpoint_path=BASE / "data/scan_checkpoint.json",
        resume=resume,
    )
    state = load_state()
    # Context cannot leak between synthetic and live modes.
    if state.get("mode") != mode:
        state = {"health": {}}
    state.update(mode=mode, analyses=records(result), scan_failures=failures, scan_metadata=meta)
    state["scan_session"] = timestamp().tz_convert(IST).date().isoformat()
    observed = max((r["candle_date"] for r in state["analyses"]), default=None)
    health(
        state,
        "daily_scanner",
        "SYNTHETIC" if mode == "OFFLINE_DEMO" else "AVAILABLE — CHECK ROW FRESHNESS",
        "Synthetic fixtures" if mode == "OFFLINE_DEMO" else "Zerodha daily historical",
        observed,
    )
    from research_workflow import refresh_relatives

    state = refresh_relatives(state)
    save_state(state)
    return state


def daily_context(row, direction):
    cal = Calendar.load()
    now = timestamp().tz_convert(IST)
    observed = required_timestamp(row["latest_date"]).tz_convert(IST)
    expected = cal.previous_session(now.date(), include=now.time() >= time(15, 30))
    return dict(
        direction=direction,
        source="Zerodha completed daily historical",
        timeframe="day",
        timestamp_utc=timestamp(datetime.combine(observed.date(), time(15, 30))).tz_convert(UTC).isoformat(),
        retrieved_at_utc=now.tz_convert(UTC).isoformat(),
        session_date=str(observed.date()),
        freshness="FRESH"
        if observed.date() == expected and cal.verified(expected)
        else "STALE_OR_CALENDAR_UNVERIFIED",
    )


def refresh_context(state, kite=None):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Context requires explicit live mode; demo never calls external sources")
    kite = kite or get_kite()
    for key, builder in [("market", build_market_context), ("sectors", build_sector_context)]:
        try:
            frame, meta = builder(kite)
            state[key + "_rows"] = records(frame)
            state[key + "_meta"] = meta
            health(
                state,
                key,
                meta["status"],
                "Zerodha completed daily historical",
                str(frame["latest_date"].max()) if not frame.empty else None,
            )
            if key == "market":
                row = next((r for r in frame.to_dict("records") if r["index"] == "NIFTY 50"), None)
                state["market"] = (
                    daily_context(
                        row,
                        {"BULLISH_TREND": "BULLISH", "BEARISH_TREND": "BEARISH"}.get(
                            row["regime"], "NEUTRAL"
                        ),
                    )
                    if row
                    else None
                )
            else:
                mapping_path = BASE / "data/sector_membership.csv"
                membership = (
                    pd.read_csv(mapping_path)
                    if mapping_path.exists()
                    else pd.DataFrame(columns=["symbol", "sector"])
                )
                membership_meta = {"status": "LOCAL_IMPORT"}
                outdated = False
                if not membership.empty and "retrieved_at_utc" in membership:
                    try:
                        outdated = (
                            required_timestamp(membership.retrieved_at_utc.iloc[0]).tz_convert(IST).date()
                            != timestamp().tz_convert(IST).date()
                        )
                    except (ValueError, TypeError):
                        outdated = True
                if membership.empty or outdated:
                    from market_intelligence import fetch_memberships

                    membership, membership_meta = fetch_memberships(path=mapping_path)
                missing = sorted(
                    {r["symbol"] for r in state.get("analyses", [])}
                    - set(membership.symbol.astype(str).str.upper())
                )
                state[key + "_meta"]["membership"] = dict(
                    source_health=membership_meta,
                    mapped_symbols=len(membership),
                    unmapped_symbols=missing,
                    status="UNAVAILABLE"
                    if membership.empty
                    else "AVAILABLE_WITH_GAPS"
                    if missing
                    else "AVAILABLE",
                )
                health(
                    state,
                    "sector_membership",
                    state[key + "_meta"]["membership"]["status"],
                    "Official index constituent CSV / sourced local import",
                    str(timestamp().tz_convert(IST).date()),
                    error="Some stocks have no verified index-sector association" if missing else None,
                )
                state["sectors"] = {}
                for r in frame.to_dict("records"):
                    for symbol in membership.loc[membership.sector == r["sector"], "symbol"]:
                        state["sectors"][str(symbol).strip().upper()] = daily_context(r, r["trend"])
        except Exception as exc:
            state[key] = None if key == "market" else {}
            state[key + "_rows"] = []
            state[key + "_meta"] = {"status": "UNAVAILABLE", "note": safe_error(exc)}
            health(state, key, "UNAVAILABLE", "Zerodha", error=safe_error(exc))
    from research_workflow import refresh_relatives

    state = refresh_relatives(state)
    save_state(state)
    return state


def refresh_confirmations(state, kite=None, max_symbols=10, symbols=None, now=None):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Live confirmations unavailable in demo")
    kite = kite or get_kite()
    eq, _ = load_nse_equity_universe(kite)
    from collection_plan import collection_symbols, record_attempt

    selected = collection_symbols(state, symbols=symbols, limit=max_symbols, now=now)
    requested_now = now
    ranked, _ = shortlist(state, now=now, limit=len(state.get("analyses", [])))
    state["intraday"] = {}
    state["intraday_rows"] = []
    state["intraday15"] = {}
    state["timeframes"] = {}
    for symbol in selected:
        try:
            tokens = eq[eq.tradingsymbol == symbol]
            if tokens.empty:
                raise InputError("No cash token")
            token = int(tokens.iloc[0].instrument_token)
            now = timestamp(requested_now).tz_convert(IST)
            bars = kite.historical_data(token, now - timedelta(days=30), now, "5minute")
            result = analyze_intraday(pd.DataFrame(bars), symbol, now)
            state["intraday_rows"].append(result)
            from earnings_intelligence import EarningsStore, financial_comparison, post_results_from_intraday

            financial_store = EarningsStore()
            comparison = financial_comparison(financial_store.rows(now=now), symbol, now)
            if comparison.get("actual"):
                state.setdefault("earnings_signals", {})[symbol] = post_results_from_intraday(
                    comparison["actual"], comparison, financial_store.rows("estimates", now), bars, now
                )
            daily = next(r for r in state["analyses"] if r["symbol"] == symbol)
            state["timeframes"][symbol] = multi_timeframe(
                pd.DataFrame(bars),
                "BULLISH"
                if daily.get("trend") == "UP"
                else "BEARISH"
                if daily.get("trend") == "DOWN"
                else "NEUTRAL",
                now,
            )
            try:
                result15 = analyze_intraday15(pd.DataFrame(bars), symbol, now)
                state.setdefault("intraday15", {})[symbol] = result15
            except ValueError:
                state.setdefault("intraday15", {})[symbol] = {
                    "symbol": symbol,
                    "status": "DATA UNAVAILABLE — no complete 15-minute bars",
                }
            last = timestamp(result["last_candle_time"]) + timedelta(minutes=5)
            new_frame = state["timeframes"][symbol]["frames"]["5"]
            direction = new_frame.get("direction", "NEUTRAL")
            participation = result.get("relative_volume") is not None and result["relative_volume"] >= 1.5
            if not participation or not (
                (direction == "BULLISH" and result.get("orb_breakout") and result.get("above_vwap"))
                or (direction == "BEARISH" and result.get("orb_breakdown") and result.get("below_vwap"))
            ):
                direction = "NEUTRAL"
            reference = ranked[ranked.symbol == symbol].iloc[0]
            trigger = reference.get("confirmation_trigger")
            triggered = trigger is not None and (
                result["close"] > trigger
                if direction == "BULLISH"
                else result["close"] < trigger
                if direction == "BEARISH"
                else False
            )
            state["intraday"][symbol] = dict(
                direction=direction,
                timestamp_utc=last.tz_convert(UTC).isoformat(),
                freshness="FRESH"
                if 0 <= (now - last).total_seconds() <= 600 and Calendar.load().session_open(now)
                else "STALE",
                complete=result["data_quality"] == "OK"
                and new_frame.get("warmup_ready", False)
                and result.get("is_latest_session_today", False)
                and result["relative_volume"] is not None,
                triggered=bool(triggered),
            )
            health(
                state,
                "intraday:" + symbol,
                state["intraday"][symbol]["freshness"],
                "Zerodha 5minute",
                last.isoformat(),
            )
            record_attempt(state, symbol, "charts", "COLLECTED_COMPLETE" if state["intraday"][symbol]["complete"] else "COLLECTED_INCOMPLETE", now)
        except Exception as exc:
            health(state, "intraday:" + symbol, "UNAVAILABLE", "Zerodha 5minute", error=safe_error(exc))
            record_attempt(state, symbol, "charts", "UNAVAILABLE", requested_now)
    save_state(state)
    return state


def refresh_filings(state):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Public filings are not fetched automatically in demo")
    try:
        data, meta = fetch_corporate_announcements([r["symbol"] for r in state.get("analyses", [])])
        state["filings"] = records(data)
        state["filings_refreshed_at"] = timestamp().isoformat()
        health(
            state,
            "filings",
            meta["status"],
            "NSE official announcements",
            str(data.published_at.max()) if not data.empty else None,
        )
    except Exception as exc:
        state.pop("filings", None)
        state.pop("filings_refreshed_at", None)
        health(state, "filings", "UNAVAILABLE", "NSE", error=safe_error(exc))
    save_state(state)
    return state


def shortlist(state, now=None, limit=3):
    from opportunity_engine import ResearchWeights, rank_opportunities

    config_path = BASE / "data/research_weights.json"
    weights = (
        ResearchWeights(**json.loads(config_path.read_text(encoding="utf-8")))
        if config_path.exists()
        else ResearchWeights()
    )
    ranked, meta = rank_opportunities(state, now=now, weights=weights, limit=limit)
    from strategy_governance import HISTORICAL_VALIDATION, PAPER_STRATEGY_STATUS, active_shortlist_status

    if not ranked.empty:
        ranked["strategy_status"] = PAPER_STRATEGY_STATUS
        ranked["real_money_allowed"] = False
    meta.update(active_shortlist_status(state, now=now))
    meta["strategy_status"] = PAPER_STRATEGY_STATUS
    meta["historical_validation"] = HISTORICAL_VALIDATION
    return ranked, meta
