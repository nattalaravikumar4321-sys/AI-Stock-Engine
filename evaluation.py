"""Point-in-time seven-factor snapshot evaluation with actual option quotes and one cash account."""

from __future__ import annotations

from dataclasses import asdict

import pandas as pd

from backtest import BacktestConfig, import_option_history
from contracts import IST, InputError, required_timestamp
from metrics import performance_metrics
from opportunity_engine import ResearchWeights, rank_opportunities
from risk import validate_quote

TIME_KEYS = {
    "timestamp_utc",
    "quote_timestamp",
    "spot_timestamp",
    "available_at",
    "available_at_utc",
    "retrieved_at_utc",
    "published_at_utc",
    "published_at",
    "reviewed_at",
    "as_of_utc",
    "universe_retrieved_at_utc",
}


def validate_snapshot(snapshot, at):
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in TIME_KEYS and item is not None and required_timestamp(item) > at:
                    raise InputError("Future source evidence in historical snapshot: " + key)
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(snapshot)
    if snapshot.get("historical_universe_verified") is not True:
        raise InputError(
            "Historical point-in-time universe provenance required; current membership cannot stand in for history"
        )


def replay_full_model(snapshots, option_quotes, calendar, config=None, weights=None):
    """Frozen research model; one-lot hypothetical fills, actual bid/ask/depth, no fitted historical prices."""
    cfg = config or BacktestConfig()
    weights = weights or ResearchWeights()
    quotes = import_option_history(option_quotes)
    events = []
    for entry in snapshots:
        at = required_timestamp(entry["as_of_utc"])
        state = entry["state"]
        validate_snapshot(state, at)
        events.append((at, 0, entry))
    for _, quote in quotes.iterrows():
        events.append((quote.timestamp, 1, quote.to_dict()))
    events.sort(key=lambda e: (e[0], e[1]))
    cash = cfg.capital
    positions = {}
    pending = {}
    trades = []
    equity = [{"equity": cash}]
    marks = {}
    daily_used = {}
    quote_observations = exposed_observations = 0
    for at, kind, data in events:
        if kind == 0:
            ranked, _ = rank_opportunities(data["state"], at, calendar, weights, limit=None)
            day = str(at.tz_convert(IST).date())
            used = daily_used.setdefault(day, set())
            for r in ranked.to_dict("records"):
                if len(used) >= 3:
                    break
                if r.get("alert_eligible") is not True or r["symbol"] in used:
                    continue
                contract = r["option_evidence"]["tradingsymbol"]
                if contract in pending or contract in positions:
                    continue
                pending[contract] = {
                    "signal_at": at,
                    "symbol": r["symbol"],
                    "direction": r["direction"],
                    "research_score": r["score"],
                    "regime": data["state"].get("regime", {}).get("regime", "UNAVAILABLE"),
                }
                used.add(r["symbol"])
            continue
        q = {**data, "quote_timestamp": at}
        contract = q["tradingsymbol"]
        if validate_quote(q, at, calendar):
            continue
        quote_observations += 1
        had_exposure = bool(positions)
        bid = float(q["bid"]) * (1 - cfg.costs.slippage_bps / 10000)
        marks[contract] = bid
        p = positions.get(contract)
        if p:
            p["observations"] += 1
            gap = (at - p["last_at"]).total_seconds()
            p["last_at"] = at
            reason = (
                "MISSING_QUOTES_NEXT_OBSERVED_BID"
                if gap > 900
                else "STOP"
                if bid <= p["stop"]
                else "TARGET"
                if bid >= p["target"]
                else "TIME"
                if p["observations"] >= cfg.max_hold_bars
                else None
            )
            if reason and float(q["bid_qty"]) >= p["quantity"]:
                fee = cfg.costs.fee(bid * p["quantity"], "SELL")
                cash += bid * p["quantity"] - fee
                trades.append(
                    dict(
                        symbol=p["symbol"],
                        regime=p["regime"],
                        direction="LONG_" + q["option_type"],
                        signal_time=str(p["signal_at"]),
                        entry_time=str(p["entry_at"]),
                        exit_time=str(at),
                        entry_price=p["entry"],
                        exit_price=bid,
                        quantity=p["quantity"],
                        net_pnl=(bid - p["entry"]) * p["quantity"] - p["entry_fee"] - fee,
                        fees=p["entry_fee"] + fee,
                        turnover=(bid + p["entry"]) * p["quantity"],
                        hold_bars=p["observations"],
                        exit_reason=reason,
                    )
                )
                positions.pop(contract)
        signal = pending.get(contract)
        if signal and at > signal["signal_at"] and contract not in positions:
            if (at - signal["signal_at"]).total_seconds() > 300:
                pending.pop(contract)
                continue
            lot = int(q["lot_size"])
            ask = float(q["ask"]) * (1 + cfg.costs.slippage_bps / 10000)
            fee = cfg.costs.fee(ask * lot, "BUY")
            if float(q["ask_qty"]) >= lot and ask * lot + fee <= cash:
                cash -= ask * lot + fee
                positions[contract] = {
                    **signal,
                    "entry_at": at,
                    "last_at": at,
                    "entry": ask,
                    "entry_fee": fee,
                    "quantity": lot,
                    "stop": ask * 0.8,
                    "target": ask * 1.4,
                    "observations": 0,
                }
                pending.pop(contract)
        value = cash + sum(
            marks.get(c, p["entry"]) * p["quantity"]
            - cfg.costs.fee(marks.get(c, p["entry"]) * p["quantity"], "SELL")
            for c, p in positions.items()
        )
        equity.append({"timestamp": str(at), "equity": value})
        exposed_observations += int(had_exposure or bool(positions))
    return dict(
        kind="FULL_SEVEN_FACTOR_QUOTE_REPLAY",
        weights=asdict(weights),
        config=asdict(cfg),
        trades=trades,
        equity=equity,
        metrics=performance_metrics(
            trades,
            equity,
            cfg.capital,
            exposed_observations / quote_observations if quote_observations else 0.0,
        ),
        unresolved_positions=[{**p, "contract": c} for c, p in positions.items()],
        pending_signals=len(pending),
        assumptions=[
            "Historical verified universe and point-in-time source snapshots required; no current-universe substitution.",
            "Exposure is the fraction of valid quote observations with any open position; not elapsed-time exposure.",
            "Single shared account, hypothetical one-lot option buys, subsequent actual quote only, fees/adverse slippage, observed depth.",
            "Fixed 20% premium stop/40% target; not a fitted/proprietary strategy. Missing exits stay unresolved.",
            "No profitability claim without a real authorized dataset and out-of-sample results.",
        ],
    )


def evaluate_weight_hypotheses(
    train_snapshots, train_quotes, test_snapshots, test_quotes, calendar, hypotheses=None, config=None
):
    """Choose ONLY on training; freeze before untouched test evaluation."""
    if not train_snapshots or not test_snapshots:
        raise InputError("Separate train/test snapshot sets required")
    last_train = max(required_timestamp(r["as_of_utc"]) for r in train_snapshots)
    first_test = min(required_timestamp(r["as_of_utc"]) for r in test_snapshots)
    if last_train >= first_test:
        raise InputError("Training/test temporal overlap")
    train = pd.DataFrame(train_quotes)
    test = pd.DataFrame(test_quotes)
    if any(required_timestamp(v) >= first_test for v in train.timestamp):
        raise InputError("Training quote outcome leaks into test period")
    if any(required_timestamp(v) < first_test for v in test.timestamp):
        raise InputError("Test quotes overlap training period")
    candidates = hypotheses or [ResearchWeights()]
    training = []
    for weights in candidates:
        report = replay_full_model(train_snapshots, train, calendar, config, weights)
        training.append(
            (
                report["metrics"]["expectancy"] if report["metrics"]["sample_size"] >= 5 else float("-inf"),
                weights,
                report["metrics"],
            )
        )
    _, selected, metrics = max(training, key=lambda x: x[0])
    out = replay_full_model(test_snapshots, test, calendar, config, selected)
    return dict(
        training_metrics=metrics,
        frozen_weights=asdict(selected),
        test_report=out,
        default_weight_test_report=replay_full_model(
            test_snapshots, test, calendar, config, ResearchWeights()
        ),
        selection_note="Train-only expectancy selection; minimum five closed training trades; insufficient data does not validate weights. Default-weight replay is the comparator, not a claim of alpha.",
    )
