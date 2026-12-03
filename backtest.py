"""Point-in-time single-underlying cash simulation and historical option quote replay.

Signals form at completed daily closes. Underlying fills use next session open.
Options quotes require an external signal time and actual contract metadata; no
historical option prices are inferred from spot or Black-Scholes.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from hashlib import sha256
from pathlib import Path

import pandas as pd

from contracts import IST, Calendar, InputError, required_timestamp, timestamp
from engine import analyze
from metrics import performance_metrics
from risk import Costs, validate_quote
from version import VERSION


@dataclass(frozen=True)
class BacktestConfig:
    capital: float = 10000
    stop_atr: float = 1.0
    target_atr: float = 2.0
    max_hold_bars: int = 5
    warmup: int = 70
    costs: Costs = field(default_factory=Costs)
    version: str = VERSION

    def __post_init__(self):
        if (
            not all(math.isfinite(float(x)) and x > 0 for x in (self.capital, self.stop_atr, self.target_atr))
            or self.warmup < 60
            or self.max_hold_bars < 1
        ):
            raise InputError("Invalid backtest configuration")


def prepare_bars(data):
    f = pd.DataFrame(data).copy()
    if not {"date", "open", "high", "low", "close", "volume"}.issubset(f):
        raise InputError("CSV needs date,open,high,low,close,volume")
    f["date"] = f.date.map(required_timestamp)
    if f.date.duplicated().any():
        raise InputError("Duplicate bar timestamps rejected")
    f = f.sort_values("date").reset_index(drop=True)
    for c in ["open", "high", "low", "close", "volume"]:
        f[c] = pd.to_numeric(f[c], errors="raise")
        if not f[c].map(math.isfinite).all():
            raise InputError("Non-finite OHLCV")
    if (
        (f[["open", "high", "low", "close"]] <= 0).any().any()
        or (f.volume < 0).any()
        or (f.high < f[["open", "close", "low"]].max(axis=1)).any()
        or (f.low > f[["open", "close", "high"]].min(axis=1)).any()
    ):
        raise InputError("Invalid OHLCV")
    if f.date.map(lambda x: x.tz_convert(IST).date()).duplicated().any():
        raise InputError("Underlying backtest accepts one daily bar per session")
    return f


def run_underlying_backtest(data, config=None, calendar=None, strategy=None, test_start=None):
    cfg = config or BacktestConfig()
    cal = calendar or Calendar.load()
    f = prepare_bars(data)
    if len(f) <= cfg.warmup:
        raise InputError("Insufficient warm-up plus evaluation sessions")
    dates = f.date.map(lambda x: x.tz_convert(IST).date())
    if not all(cal.trading_day(d) for d in dates):
        raise InputError("Bars outside configured regular sessions")
    gaps = {i for i in range(1, len(f)) if cal.previous_session(dates[i]) != dates[i - 1]}
    evaluate_from = max(cfg.warmup, int(test_start or cfg.warmup))
    cash = cfg.capital
    position = None
    pending = None
    trades = []
    curve = [{"date": str(f.iloc[evaluate_from - 1].date), "equity": cash}]
    exposed = 0

    def slip(price, buy):
        return float(price) * (1 + cfg.costs.slippage_bps / 10000 * (1 if buy else -1))

    def exit_trade(i, price, reason):
        nonlocal position, cash
        p = position
        fill = slip(price, p["side"] < 0)
        fee = cfg.costs.fee(fill * p["quantity"], "SELL" if p["side"] > 0 else "BUY")
        gross = (fill - p["entry_price"]) * p["quantity"] * p["side"]
        cash += p["reserved"] + gross - fee
        trades.append(
            dict(
                symbol="IMPORTED_UNDERLYING",
                direction="LONG" if p["side"] > 0 else "SHORT",
                signal_time=p["signal_time"],
                entry_time=p["entry_time"],
                exit_time=str(f.iloc[i].date),
                entry_price=p["entry_price"],
                exit_price=fill,
                quantity=p["quantity"],
                fees=p["fee"] + fee,
                net_pnl=gross - p["fee"] - fee,
                turnover=(p["entry_price"] + fill) * p["quantity"],
                hold_bars=i - p["index"] + 1,
                exit_reason=reason,
                regime=p["regime"],
            )
        )
        position = None

    for i in range(evaluate_from, len(f)):
        row = f.iloc[i]
        if i in gaps:
            pending = None
            if position:
                # Fail closed: no imaginary price during missing sessions. Next observed open is a gap exit.
                exit_trade(i, row.open, "MISSING_SESSION_NEXT_OBSERVED_OPEN")
        if pending and not position:
            fill = slip(row.open, pending["side"] > 0)
            quantity = int(cash / fill)
            while (
                quantity > 0
                and quantity * fill + cfg.costs.fee(quantity * fill, "BUY" if pending["side"] > 0 else "SELL")
                > cash
            ):
                quantity -= 1
            if quantity:
                fee = cfg.costs.fee(quantity * fill, "BUY" if pending["side"] > 0 else "SELL")
                reserved = quantity * fill
                cash -= reserved + fee
                position = {
                    **pending,
                    "index": i,
                    "quantity": quantity,
                    "entry_price": fill,
                    "entry_time": str(row.date),
                    "fee": fee,
                    "reserved": reserved,
                    "stop": fill - pending["side"] * pending["atr"] * cfg.stop_atr,
                    "target": fill + pending["side"] * pending["atr"] * cfg.target_atr,
                }
            pending = None
        if position:
            exposed += 1
            p = position
            side = p["side"]
            o = float(row.open)
            # Conservative stop-first when both levels are reached within one OHLC bar.
            if (side > 0 and o <= p["stop"]) or (side < 0 and o >= p["stop"]):
                exit_trade(i, o, "GAP_STOP")
            elif (side > 0 and row.low <= p["stop"]) or (side < 0 and row.high >= p["stop"]):
                exit_trade(i, p["stop"], "STOP")
            elif (side > 0 and row.high >= p["target"]) or (side < 0 and row.low <= p["target"]):
                exit_trade(i, p["target"], "TARGET")
            elif i - p["index"] + 1 >= cfg.max_hold_bars or i == len(f) - 1:
                exit_trade(i, row.close, "TIME_OR_END")
        equity = cash
        if position:
            equity += (
                position["reserved"]
                + (row.close - position["entry_price"]) * position["quantity"] * position["side"]
            )
            equity -= cfg.costs.fee(
                row.close * position["quantity"], "SELL" if position["side"] > 0 else "BUY"
            )
        curve.append(dict(date=str(row.date), equity=float(equity)))
        # Only this prefix can reach the strategy. Signal availability is the session CLOSE.
        if not position and i < len(f) - 1 and i + 1 not in gaps:
            prefix = f.iloc[: i + 1].copy()
            signal = strategy(prefix) if strategy else analyze("IMPORTED", prefix)
            direction = signal.get("direction")
            atr = float(signal.get("atr14", 0) or 0)
            if direction in ("BULLISH", "BEARISH") and math.isfinite(atr) and atr > 0:
                pending = dict(
                    side=1 if direction == "BULLISH" else -1,
                    atr=atr,
                    signal_time=timestamp(datetime.combine(dates[i], time(15, 30))).isoformat(),
                    regime=signal.get("trend", "UNKNOWN"),
                )
    metrics = performance_metrics(trades, curve, cfg.capital, exposed / max(1, len(f) - evaluate_from))
    metrics["regime_breakdown"] = (
        {
            str(k): {"trades": len(g), "net_pnl": float(g.net_pnl.sum())}
            for k, g in pd.DataFrame(trades).groupby("regime")
        }
        if trades
        else {}
    )
    return dict(
        kind="UNDERLYING_SIGNAL_ONLY",
        trades=trades,
        equity=curve,
        metrics=metrics,
        config=asdict(cfg),
        assumptions=[
            "Single supplied underlying; no historical universe reconstruction.",
            "Fully collateralised synthetic cash short accounting; not an option trade or broker shortability guarantee.",
            "Next session open, adverse slippage, fees, stop-first ambiguity; no interpolated missing bars.",
            "Caller-supplied daily bars assumed available at that session close; corporate-action adjustments require dataset verification.",
        ],
        calendar_input=dict(
            start=str(cal.start) if cal.start else None,
            end=str(cal.end) if cal.end else None,
            holidays=sorted(str(d) for d in cal.holidays),
            source=cal.source,
        ),
        strategy_id=getattr(strategy, "__name__", "engine.analyze") if strategy else "engine.analyze",
        calendar_verified=all(cal.verified(d) for d in dates),
        calendar_source=cal.source,
        missing_session_gaps=len(gaps),
    )


def walk_forward(data, config=None, calendar=None, folds=3):
    cfg = config or BacktestConfig()
    f = prepare_bars(data)
    if folds < 1 or len(f) - cfg.warmup < folds * 5:
        raise InputError("Insufficient observations for requested walk-forward splits")
    size = (len(f) - cfg.warmup) // folds
    reports = []
    for fold in range(folds):
        start = cfg.warmup + fold * size
        end = len(f) if fold == folds - 1 else start + size
        report = run_underlying_backtest(f.iloc[:end], cfg, calendar, test_start=start)
        baseline = run_underlying_backtest(
            f.iloc[:end],
            cfg,
            calendar,
            test_start=start,
            strategy=lambda prefix: {
                "direction": "BULLISH",
                "atr14": float((prefix.high - prefix.low).tail(14).mean()),
                "trend": "NAIVE_LONG",
            },
        )
        reports.append(
            dict(
                fold=fold + 1,
                training_end=str(f.iloc[start - 1].date),
                test_start=str(f.iloc[start].date),
                test_end=str(f.iloc[end - 1].date),
                parameter_freeze=asdict(cfg),
                metrics=report["metrics"],
                naive_long_metrics=baseline["metrics"],
            )
        )
    return reports


def import_option_history(data):
    f = pd.DataFrame(data).copy()
    required = {
        "timestamp",
        "tradingsymbol",
        "underlying",
        "expiry",
        "strike",
        "option_type",
        "lot_size",
        "bid",
        "ask",
        "bid_qty",
        "ask_qty",
        "volume",
        "oi",
        "source",
    }
    if not required.issubset(f):
        raise InputError(
            "Historical option quotes unavailable. Required CSV columns: " + ",".join(sorted(required))
        )
    if f.empty:
        raise InputError("Historical options dataset is empty")
    if (
        f.source.isna().any()
        or f.source.astype(str).str.contains("synthetic|black.scholes|demo", case=False, regex=True).any()
    ):
        raise InputError(
            "Authorized historical option quotes required; synthetic outcomes cannot be labelled real"
        )
    for key in ("tradingsymbol", "underlying", "option_type"):
        if f[key].isna().any() or f[key].astype(str).str.strip().eq("").any():
            raise InputError("Missing option contract metadata: " + key)
        f[key] = f[key].astype(str).str.strip().str.upper()
    if f.source.astype(str).str.strip().eq("").any():
        raise InputError("Historical data source is required")
    for key in ("strike", "lot_size", "bid", "ask", "bid_qty", "ask_qty", "volume", "oi"):
        f[key] = pd.to_numeric(f[key].astype(str).str.replace(",", "", regex=False), errors="coerce")
    if not f["strike"].map(lambda v: math.isfinite(v) and v > 0).all():
        raise InputError("Invalid strike metadata")
    if not f["lot_size"].map(lambda v: math.isfinite(v) and v > 0 and int(v) == v).all():
        raise InputError("Invalid whole lot-size metadata")
    try:
        f["expiry"] = f["expiry"].map(lambda v: required_timestamp(v).tz_convert(IST).date().isoformat())
    except (ValueError, TypeError) as exc:
        raise InputError("Invalid expiry metadata") from exc
    f["timestamp"] = f.timestamp.map(required_timestamp)
    if f.duplicated(["tradingsymbol", "timestamp"]).any():
        raise InputError("Duplicate contract/quote times")
    for _, g in f.groupby("tradingsymbol"):
        if any(g[c].nunique() != 1 for c in ["underlying", "expiry", "strike", "option_type", "lot_size"]):
            raise InputError("Contract metadata changed within one contract series")
    if not f.option_type.isin(["CE", "PE"]).all():
        raise InputError("Long stock options CE/PE only")
    if f.underlying.isin(["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]).any():
        raise InputError("Index option recommendations excluded")
    return f.sort_values(["timestamp", "tradingsymbol"]).reset_index(drop=True)


def run_option_backtest(data, signals, calendar, config=None, max_gap_seconds=900):
    """One contract, independent time-stamped long-option signals, real bid/ask only."""
    cfg = config or BacktestConfig()
    f = import_option_history(data)
    if f.tradingsymbol.nunique() != 1:
        raise InputError("Replay one contract at a time to avoid portfolio cash duplication")
    sg = pd.DataFrame(signals).copy()
    if not {"available_at", "tradingsymbol", "direction"}.issubset(sg):
        raise InputError("Signals require available_at,tradingsymbol,direction")
    sg["available_at"] = sg.available_at.map(required_timestamp)
    if not sg.direction.isin(["BULLISH", "BEARISH"]).all():
        raise InputError("Invalid signal directions")
    cash = cfg.capital
    p = None
    trades = []
    curve = [{"equity": cash}]
    consumed = set()
    valid_count = 0
    exposed = 0
    issues = []
    from risk import size_option

    for _, r in f.iterrows():
        q = r.to_dict()
        q["quote_timestamp"] = r.timestamp
        failures = validate_quote(q, r.timestamp, calendar)
        if failures:
            issues.append({"timestamp": str(r.timestamp), "reasons": failures})
            continue
        valid_count += 1
        had_exposure = p is not None
        if p:
            age = (r.timestamp - p["last"]).total_seconds()
            p["last"] = r.timestamp
            p["held"] += 1
            exit_price = float(r.bid) * (1 - cfg.costs.slippage_bps / 10000)
            reason = (
                "MISSING_QUOTES_NEXT_OBSERVED_BID"
                if age > max_gap_seconds
                else "STOP"
                if r.bid <= p["stop"]
                else "TARGET"
                if r.bid >= p["target"]
                else "TIME"
                if p["held"] >= cfg.max_hold_bars
                else None
            )
            if reason:
                fee = cfg.costs.fee(exit_price * p["qty"], "SELL")
                cash += exit_price * p["qty"] - fee
                trades.append(
                    dict(
                        direction="LONG_" + r.option_type,
                        entry_time=str(p["time"]),
                        exit_time=str(r.timestamp),
                        signal_time=p["signal_time"],
                        entry_price=p["fill"],
                        exit_price=exit_price,
                        quantity=p["qty"],
                        fees=p["fee"] + fee,
                        net_pnl=(exit_price - p["fill"]) * p["qty"] - p["fee"] - fee,
                        hold_bars=p["held"],
                        turnover=(p["fill"] + exit_price) * p["qty"],
                        exit_reason=reason,
                    )
                )
                p = None
        if p is None:
            eligible = sg[
                (sg.available_at < r.timestamp)
                & (sg.tradingsymbol == r.tradingsymbol)
                & ((r.timestamp - sg.available_at).dt.total_seconds() <= max_gap_seconds)
            ]
            eligible = eligible[eligible.direction == ("BULLISH" if r.option_type == "CE" else "BEARISH")]
            eligible = eligible[~eligible.index.isin(consumed)]
            if not eligible.empty:
                signal = eligible.iloc[-1]
                consumed.add(signal.name)
                max_lots = int(min(float(r.ask_qty), float(r.bid_qty)) // int(r.lot_size))
                sz = size_option(float(r.ask), int(r.lot_size), cash, costs=cfg.costs, max_lots=max_lots)
                if sz["lots"]:
                    cash -= sz["capital_required"]
                    p = dict(
                        time=r.timestamp,
                        last=r.timestamp,
                        held=0,
                        signal_time=str(signal.available_at),
                        qty=sz["quantity"],
                        fill=sz["estimated_fill"],
                        fee=sz["entry_fees"],
                        stop=sz["estimated_fill"] * 0.8,
                        target=sz["estimated_fill"] * 1.4,
                    )
        if had_exposure or p is not None:
            exposed += 1
        mark = float(r.bid) * (1 - cfg.costs.slippage_bps / 10000)
        equity = cash + (mark * p["qty"] - cfg.costs.fee(mark * p["qty"], "SELL") if p else 0)
        curve.append(dict(timestamp=str(r.timestamp), equity=equity))
    return dict(
        kind="HISTORICAL_OPTION_QUOTES",
        trades=trades,
        equity=curve,
        metrics={
            **performance_metrics(trades, curve, cfg.capital, exposed / max(valid_count, 1)),
            "exposure_basis": "valid quote observations",
        },
        open_position=p is not None,
        unresolved_position=p,
        invalid_quotes=issues,
        config=asdict(cfg),
        signal_input=json.loads(sg.to_json(orient="records", date_format="iso")),
        max_gap_seconds=max_gap_seconds,
        calendar_input=dict(
            start=str(calendar.start) if calendar.start else None,
            end=str(calendar.end) if calendar.end else None,
            holidays=sorted(str(d) for d in calendar.holidays),
            source=calendar.source,
        ),
        assumptions=[
            "User-supplied historical bid/ask provenance must be verified independently.",
            "Long premium only; fixed 20% premium stop / 40% target; next observed quote, no interpolation.",
            "Positions lacking later valid quotes remain open/unresolved; no fabricated settlement.",
            "Historical quote depth caps lots; no queue-position or market-impact model.",
        ],
    )


def save_artifact(report, data, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    csv = pd.DataFrame(data).to_csv(index=False)
    config = json.dumps(report.get("config", {}), sort_keys=True)
    run_id = sha256(
        (csv + config + json.dumps(report, sort_keys=True, default=str, allow_nan=False)).encode()
    ).hexdigest()[:20]
    dest = directory / run_id
    dest.mkdir(exist_ok=True)
    (dest / "input.csv").write_text(csv, encoding="utf-8")
    (dest / "report.json").write_text(
        json.dumps(report, indent=2, default=str, allow_nan=False), encoding="utf-8"
    )
    if "signal_input" in report:
        pd.DataFrame(report["signal_input"]).to_csv(dest / "signals.csv", index=False)
    (dest / "calendar.json").write_text(
        json.dumps(report.get("calendar_input", {}), indent=2), encoding="utf-8"
    )
    (dest / "manifest.json").write_text(
        json.dumps(
            {"version": VERSION, "input_sha256": sha256(csv.encode()).hexdigest(), "run_id": run_id}, indent=2
        ),
        encoding="utf-8",
    )
    return dest
