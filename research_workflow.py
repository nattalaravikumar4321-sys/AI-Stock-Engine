"""Cohesive source refresh/report workflow. All external broker operations remain read-only."""

from __future__ import annotations

import json

import pandas as pd

from contracts import BASE, IST, Calendar, InputError, required_timestamp, safe_error, timestamp
from derivatives_intelligence import OptionHistory, futures_context, option_volatility
from engine import get_kite, load_nse_fno_equity_universe
from event_intelligence import fetch_corporate_events
from gift_nifty import fetch_gift_nifty
from global_market import build_global_context
from market_intelligence import (
    fetch_macro_calendar,
    fetch_macro_news,
    market_breadth,
    market_regime,
)
from options_intelligence import build_options_snapshot, discover_stock_options, select_near_atm_contracts
from weekly_intelligence import attach_relative_strength, momentum_watchlists
from collection_plan import prepare_collection, collection_symbols, record_attempt, collection_coverage


def refresh_relatives(state):
    p = BASE / "data/sector_membership.csv"
    mapping = {}
    if p.exists():
        frame = pd.read_csv(p)
        mapping = dict(zip(frame.symbol.astype(str).str.upper(), frame.sector))
    state["analyses"] = attach_relative_strength(
        state.get("analyses", []), state.get("market_rows", []), state.get("sectors_rows", []), mapping
    )
    state["watchlists"] = momentum_watchlists(state["analyses"])
    return state


def refresh_event_calendar(state, now=None):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Official event refresh requires explicit live mode")
    symbols = [r["symbol"] for r in state.get("analyses", [])]
    try:
        from event_intelligence import EventStore, normalize_event

        store = EventStore()
        filings = []
        for row in state.get("filings", []):
            try:
                filings.append(
                    normalize_event(row, "https://www.nseindia.com/api/corporate-announcements", now)
                )
            except (ValueError, TypeError):
                continue
        store.ingest(filings)
        state["event_calendar"], state["event_health"] = fetch_corporate_events(symbols, now, store=store)
    except Exception as exc:
        state["event_calendar"] = {}
        state["event_health"] = {
            "status": "UNAVAILABLE",
            "missing_reason": safe_error(exc),
            "retrieved_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
        }
    return state


def refresh_environment(state, kite=None, now=None):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Environment refresh requires explicit live mode")
    kite = kite or get_kite()
    state.setdefault("environment_health", {})
    for key, builder in [
        ("global", build_global_context),
        ("gift", fetch_gift_nifty),
        ("macro", lambda: fetch_macro_calendar(now=now)),
        ("macro_news", lambda: fetch_macro_news(now=now)),
    ]:
        try:
            result = builder()
            if key == "gift":
                state["gift"] = result
                state["environment_health"][key] = {"status": result["freshness"]}
            else:
                data, meta = result
                state[key + "_rows"] = (
                    json.loads(data.to_json(orient="records")) if isinstance(data, pd.DataFrame) else data
                )
                state["environment_health"][key] = meta
        except Exception as exc:
            state[key + "_rows"] = []
            state["environment_health"][key] = {"status": "UNAVAILABLE", "missing_reason": safe_error(exc)}
    try:
        universe, _ = load_nse_fno_equity_universe(kite)
        state["breadth"] = market_breadth(kite, universe, now)
    except Exception as exc:
        state["breadth"] = {"status": "UNAVAILABLE", "missing_reason": safe_error(exc)}
    try:
        from institutional_flows import fetch_institutional_flows

        flows, meta = fetch_institutional_flows()
        state["flows"] = json.loads(flows.to_json(orient="records"))
        state["flows_meta"] = meta
    except Exception as exc:
        state["flows_meta"] = {"status": "UNAVAILABLE", "missing_reason": safe_error(exc)}
    from source_registry import fetch_registered_sources, official_releases

    state["official_release_rows"], state["official_release_health"] = official_releases(now=now)
    registry = fetch_registered_sources(now=now)
    state["registered_source_health"] = registry["health"]
    state["macro_rows"] = state.get("macro_rows", []) + registry["macro_events"]
    imported = BASE / "data/macro_calendar.json"
    if imported.exists():
        state["macro_rows"] = state.get("macro_rows", []) + json.loads(imported.read_text(encoding="utf-8"))
    state["regime"] = market_regime(
        state.get("market_rows", []),
        state.get("global_rows", []),
        state.get("breadth"),
        state.get("macro_rows", []),
        now,
    )
    return state


class CachedMaster:
    def __init__(self, kite):
        self.kite = kite
        self.cache = {}

    def instruments(self, exchange):
        if exchange not in self.cache:
            self.cache[exchange] = self.kite.instruments(exchange)
        return self.cache[exchange]

    def __getattr__(self, name):
        return getattr(self.kite, name)


def candidate_symbols(state, limit=10):
    lists = state.get("watchlists") or momentum_watchlists(state.get("analyses", []))
    result = []
    for rank in range(limit):
        for group in ("bullish", "bearish", "emerging"):
            rows = lists.get(group, [])
            if rank < len(rows) and rows[rank]["symbol"] not in result:
                result.append(rows[rank]["symbol"])
            if len(result) >= limit:
                return result
    return result or [r["symbol"] for r in state.get("analyses", [])[:limit]]


def refresh_derivatives(state, kite=None, now=None, limit=10, preliminary=False, history=None, symbols=None):
    if state.get("mode") != "LIVE_READ_ONLY":
        raise InputError("Derivatives refresh requires explicit live mode")
    kite = CachedMaster(kite or get_kite())
    history = history or OptionHistory()
    state.setdefault("futures", {})
    state.setdefault("options", {})
    state.setdefault("derivative_health", {})
    state.setdefault("preliminary_contracts", {})
    delivery_failures = 0
    for symbol in collection_symbols(state, symbols=symbols, limit=limit, now=now):
        stock = next(r for r in state["analyses"] if r["symbol"] == symbol)
        if delivery_failures < 2:
            try:
                from derivatives_intelligence import fetch_delivery_history

                delivery = fetch_delivery_history(symbol, now)
                state.setdefault("delivery", {})[symbol] = delivery
                expected = set(stock.get("weekly_session_dates", []))
                available = {r["session_date"] for r in delivery}
                stock["delivery_pct5_mean"] = (
                    sum(r["delivery_pct"] for r in delivery) / 5
                    if len(expected) == 5 and expected == available
                    else None
                )
            except Exception as exc:
                delivery_failures += 1
                state.setdefault("delivery_health", {})[symbol] = {
                    "status": "UNAVAILABLE",
                    "reason": safe_error(exc),
                }
        try:
            state["futures"][symbol] = futures_context(kite, symbol, now, master=kite.instruments("NFO"))
            state["derivative_health"][symbol + ":future"] = {
                "status": state["futures"][symbol].get("freshness", "UNVERIFIED"),
                "as_of": state["futures"][symbol].get("as_of"),
                "retrieved_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
                "reason": None,
            }
            record_attempt(state, symbol, "futures", state["derivative_health"][symbol + ":future"]["status"], now)
        except Exception as exc:
            state["futures"].pop(symbol, None)
            state["derivative_health"][symbol + ":future"] = {
                "status": "UNAVAILABLE",
                "reason": safe_error(exc),
            }
            record_attempt(state, symbol, "futures", "UNAVAILABLE", now)
        try:
            if preliminary:
                contracts, expiry = discover_stock_options(
                    kite, symbol, today=timestamp(now).tz_convert(IST).date()
                )
                selected = select_near_atm_contracts(contracts, float(stock["close"]), 1)
                state["preliminary_contracts"][symbol] = json.loads(
                    selected.to_json(orient="records", date_format="iso")
                )
                state["options"][symbol] = []
                state["derivative_health"][symbol + ":option"] = {
                    "status": "PRELIMINARY_MASTER_ONLY",
                    "note": "Strikes referenced to previous completed cash close; no live pre-open option premium claimed",
                }
            else:
                frame, meta = build_options_snapshot(kite, symbol, wings=1, now=now)
                enriched = [
                    option_volatility(
                        history.observe({**r, "underlying_spot": meta["spot"]}, now),
                        stock.get("realized_vol20_pct"),
                    )
                    for r in json.loads(frame.to_json(orient="records"))
                ]
                state["options"][symbol] = enriched
                state["derivative_health"][symbol + ":option"] = {
                    **meta,
                    "status": "OBSERVED_QUOTES" if enriched else "NO_QUOTES_RETURNED",
                    "note": "First capture may have no OI-change baseline" if enriched else "Collection was attempted but returned no option rows; this is not proof that all contracts are illiquid",
                }
            record_attempt(state, symbol, "options", state["derivative_health"][symbol + ":option"]["status"], now)
        except Exception as exc:
            state["options"][symbol] = []
            state["derivative_health"][symbol + ":option"] = {
                "status": "UNAVAILABLE",
                "reason": safe_error(exc),
            }
            record_attempt(state, symbol, "options", "UNAVAILABLE", now)
    return state


def build_report(state, workflow="premarket", now=None):
    current = timestamp(now).tz_convert(IST)
    lists = state.get("watchlists") or momentum_watchlists(state.get("analyses", []))
    from research_service import shortlist

    ranked, meta = shortlist(state, current)
    rows = json.loads(ranked.to_json(orient="records"))
    contracts = (
        state.get("preliminary_contracts", {}) if workflow == "premarket" else state.get("options", {})
    )
    indian = {
        **state.get("regime", {}),
        "indices": state.get("market_rows", []),
        "fii_dii_cash_flows": state.get("flows", []),
        "flow_health": state.get("flows_meta", {}),
    }
    sections = [
        (
            "global_overview",
            {
                "rows": state.get("global_rows", []),
                "gift": state.get("gift"),
                "health": state.get("environment_health", {}),
            },
        ),
        ("indian_opening_bias", indian),
        ("five_day_bullish_leaders", lists["bullish"][:20]),
        ("five_day_bearish_leaders", lists["bearish"][:20]),
        ("emerging_structures", lists["emerging"][:20]),
        ("upcoming_results_events", state.get("event_calendar", {})),
        (
            "sector_opportunities",
            {
                "sectors": state.get("sectors_rows", []),
                "membership_note": "Official index membership association or user-imported mapping; missing mappings remain gaps",
            },
        ),
        ("strongest_bullish_candidates", [r for r in rows if r["direction"] == "BULLISH"]),
        ("strongest_bearish_candidates", [r for r in rows if r["direction"] == "BEARISH"]),
        ("preliminary_option_watchlist", contracts),
        (
            "key_levels_invalidation",
            [
                {
                    k: r.get(k)
                    for k in (
                        "symbol",
                        "confirmation_trigger",
                        "invalidation",
                        "target_zone_reference",
                        "risk_reward",
                        "decision",
                        "wait_reasons",
                    )
                }
                for r in rows
            ],
        ),
        (
            "after_open_confirmation",
            [
                {
                    "symbol": r["symbol"],
                    "decision": r["decision"],
                    "required": r["wait_reasons"],
                    "timeframes": state.get("timeframes", {}).get(r["symbol"]),
                }
                for r in rows
            ],
        ),
    ]
    return dict(
        version=__import__("version").VERSION,
        workflow=workflow,
        generated_at_ist=current.isoformat(),
        status="PROVISIONAL_RESEARCH",
        sections=[
            {"id": name, "data": value, "status": "AVAILABLE" if value else "DATA UNAVAILABLE"}
            for name, value in sections
        ],
        shortlist=rows,
        collection_coverage=collection_coverage(state),
        weights=meta["weights"],
        source_health={
            **state.get("health", {}),
            "events": state.get("event_health", {}),
            "derivatives": state.get("derivative_health", {}),
        },
        limitations=[
            "Free/public feeds may fail or be delayed. Missing critical data produces WAIT.",
            "Analyst estimates are optional dated imports; no consensus is fabricated.",
            "Capital, sizing and actual orders are the user’s decision. Broker access is read-only.",
            "Historical/AI performance is only measured from supplied auditable datasets.",
        ],
    )


def refresh_earnings(state, now=None):
    from earnings_intelligence import (
        EarningsStore,
        earnings_surprise,
        fetch_official_earnings,
        financial_comparison,
    )

    store = EarningsStore()
    symbols = candidate_symbols(state)
    try:
        _, meta = fetch_official_earnings(symbols, now, store=store)
        state["earnings_health"] = meta
    except Exception as exc:
        state["earnings_health"] = {"status": "UNAVAILABLE", "missing_reason": safe_error(exc)}
    actuals = store.rows("actuals", now)
    estimates = store.rows("estimates", now)
    state["earnings"] = {}
    for symbol in symbols:
        comparison = financial_comparison(actuals, symbol, now)
        if comparison.get("actual"):
            comparison["surprise"] = earnings_surprise(comparison["actual"], estimates)
        state["earnings"][symbol] = comparison
    return state


def complete_cycle(state, progress=None):
    from research_service import refresh_confirmations, refresh_context, refresh_filings, save_state

    steps = [
        ("Market/sector", refresh_context),
        ("Filings", refresh_filings),
        ("Environment", refresh_environment),
        ("Company event calendar", refresh_event_calendar),
        ("Earnings", refresh_earnings),
        ("Shared collection plan", prepare_collection),
        ("Derivatives", lambda s: refresh_derivatives(s, limit=s["collection_plan"]["budget"], symbols=s["collection_plan"]["symbols"])),
        ("Timeframe/trigger confirmation", lambda s: refresh_confirmations(s, max_symbols=s["collection_plan"]["budget"], symbols=s["collection_plan"]["symbols"])),
        ("Experimental local model", refresh_models),
        ("Final live option/cash quotes", refresh_quote_batch),
    ]
    for i, (label, operation) in enumerate(steps, 1):
        if progress:
            progress(i, len(steps), label, len(state.get("analyses", [])), 0)
        state = operation(state)
        save_state(state)
    capture_point_in_time(state)
    report = build_report(state, "intraday" if Calendar.load().session_open() else "premarket")
    p = BASE / "data/reports"
    p.mkdir(parents=True, exist_ok=True)
    (p / (timestamp().strftime("%Y%m%d_%H%M%S") + "_research.json")).write_text(
        json.dumps(report, default=str, indent=2, allow_nan=False), encoding="utf-8"
    )
    settings = BASE / "data/notification_settings.json"
    if settings.exists():
        from alerts import deliver_pending, emit_local_alerts
        from notifications import TelegramNotifier

        config = json.loads(settings.read_text())
        from research_service import shortlist

        ranked, _ = shortlist(state)
        emit_local_alerts(ranked.to_dict("records"), config.get("alerts_enabled", False))
        if config.get("telegram_enabled", False):
            deliver_pending(TelegramNotifier())
    return state


def refresh_models(state, kite=None, now=None, limit=3):
    from engine import load_historical
    from learning_intelligence import infer_model, save_model, train_walk_forward

    current = timestamp(now)
    kite = kite or get_kite()
    state.setdefault("model_evidence", {})
    directory = BASE / "data/models"
    directory.mkdir(exist_ok=True)
    for stock in state.get("analyses", [])[:limit]:
        symbol = stock["symbol"]
        token = stock.get("instrument_token")
        if state.get("mode") != "LIVE_READ_ONLY" or token is None:
            continue
        try:
            data = load_historical(kite, token)
            cache = directory / (symbol + "_latest.json")
            model = json.loads(cache.read_text()) if cache.exists() else None
            if model is None or model.get("input_last_date") != stock.get("candle_date"):
                model = train_walk_forward(
                    data, "Authorized Zerodha daily historical candles for " + symbol, synthetic=False
                )
                model["input_last_date"] = stock.get("candle_date")
                save_model(model, directory)
                cache.write_text(json.dumps(model, allow_nan=False), encoding="utf-8")
            state["model_evidence"][symbol] = {
                **infer_model(model, data, current),
                "out_of_sample_size": model["evaluation"]["sample_size"],
                "measured_direction_accuracy": model["evaluation"]["direction_accuracy"],
                "not_profit_probability": True,
            }
        except Exception as exc:
            state["model_evidence"][symbol] = {"status": "UNAVAILABLE", "missing_reason": safe_error(exc)}
    return state


def refresh_quote_batch(state, kite=None, now=None):
    """One broker request refreshes final option+cash evidence after slower public-source work."""
    from options_intelligence import _timestamp_for_quote, analyse_option_quotes

    current = timestamp(now)
    kite = kite or get_kite()
    groups = state.get("options", {})
    keys = []
    for symbol, rows in groups.items():
        if rows:
            keys += ["NSE:" + symbol] + ["NFO:" + r["tradingsymbol"] for r in rows]
    if not keys:
        return state
    raw = kite.quote(list(dict.fromkeys(keys))) or {}
    if now is None:
        current = timestamp()

    class Quotes:
        def quote(self, requested):
            return {k: raw[k] for k in requested if k in raw}

    history = OptionHistory()
    for symbol, rows in list(groups.items()):
        if not rows:
            continue
        spot_quote = raw.get("NSE:" + symbol, {})
        spot = float(spot_quote.get("last_price") or 0)
        spot_at = _timestamp_for_quote(spot_quote)
        if spot <= 0:
            state["options"][symbol] = []
            continue
        contracts = pd.DataFrame(
            [
                dict(
                    tradingsymbol=r["tradingsymbol"],
                    instrument_type=r["option_type"],
                    strike=r["strike"],
                    lot_size=r["lot_size"],
                    instrument_token=r["option_instrument_token"],
                )
                for r in rows
            ]
        )
        expiry = required_timestamp(rows[0]["expiry"]).date()
        table = analyse_option_quotes(Quotes(), contracts, spot, expiry, now=current.to_pydatetime())
        stock = next(r for r in state["analyses"] if r["symbol"] == symbol)
        state["options"][symbol] = [
            option_volatility(
                history.observe(
                    {
                        **r,
                        "underlying": symbol,
                        "underlying_spot": spot,
                        "spot_timestamp": spot_at.isoformat() if spot_at else None,
                    },
                    current,
                ),
                stock.get("realized_vol20_pct"),
            )
            for r in json.loads(table.to_json(orient="records"))
        ]
    return state


def capture_point_in_time(state, now=None):
    """Forward collection supplies real future evaluation inputs without buying historical quotes."""
    import gzip
    from hashlib import sha256

    current = timestamp(now).tz_convert("UTC")
    if state.get("mode") != "LIVE_READ_ONLY" or not state.get("scan_metadata", {}).get("universe_snapshot"):
        return None
    record = {
        **state,
        "historical_universe_verified": True,
        "universe_provenance": "Current authenticated broker master captured at the recorded retrieval time; never backfilled into earlier sessions",
    }
    entry = {"as_of_utc": current.isoformat(), "state": record}
    payload = json.dumps(entry, sort_keys=True, default=str, allow_nan=False).encode()
    directory = BASE / "data/forward_snapshots" / current.strftime("%Y%m%d")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (current.strftime("%H%M%S") + "_" + sha256(payload).hexdigest()[:12] + ".json.gz")
    with gzip.open(path, "wb") as output:
        output.write(payload)
    return path


def export_forward_snapshots(directory=None):
    import gzip

    base = directory or BASE / "data/forward_snapshots"
    rows = []
    for path in sorted(base.rglob("*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            rows.append(json.load(stream))
    return rows


def earnings_brief(state, symbol, comparison=None, now=None):
    from derivatives_intelligence import option_event_reaction

    financials = comparison or state.get("earnings", {}).get(symbol, {})
    actual = financials.get("actual") or {}
    reaction = (
        option_event_reaction(OptionHistory(), symbol, actual["published_at"], now)
        if actual.get("published_at")
        else {"status": "UNAVAILABLE", "reason": "No sourced results publication time"}
    )
    stock = next((r for r in state.get("analyses", []) if r["symbol"] == symbol), {})
    return {
        "financials": financials,
        "scheduled_events": [
            r for r in state.get("event_calendar", {}).get("next30", []) if r.get("symbol") == symbol
        ],
        "recent_official_announcements": [r for r in state.get("filings", []) if r.get("symbol") == symbol],
        "weekly_price_volume": {
            k: v
            for k, v in stock.items()
            if k
            in (
                "return5_pct",
                "relative5_nifty_pct",
                "relative5_sector_pct",
                "weekly_ohlcv",
                "relative_volume5",
                "participation_proxy",
                "realized_vol20_pct",
            )
        },
        "sector": state.get("sectors", {}).get(symbol),
        "futures_positioning": state.get("futures", {}).get(symbol),
        "observed_option_chain": state.get("options", {}).get(symbol, []),
        "post_results_confirmation": state.get("earnings_signals", {}).get(symbol),
        "historical_captured_option_reaction": reaction,
        "limitations": "Consensus, guidance and event-study coverage depend on original available disclosures and dated imports. Price/OI proxies do not establish institutional intent. Observed price direction can contradict financial results.",
    }
