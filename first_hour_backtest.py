"""No-look-ahead replay for the experimental first-hour strategy.

Results are risk-normalised underlying-signal evidence. They are not option
P&L: historical option bid/ask quotes must be replayed separately before paper
admission.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import time

import pandas as pd

from contracts import InputError
from first_hour_strategy import FirstHourConfig, evaluate_first_hour_pullback
from intraday_analysis import _prepare_candles


@dataclass(frozen=True)
class FirstHourReplayConfig:
    strategy: FirstHourConfig = FirstHourConfig()
    flatten_at: time = time(13, 30)
    slippage_bps_each_side: float = 5.0
    fees_bps_round_trip: float = 5.0

    def __post_init__(self):
        if not (
            self.strategy.entry_cutoff < self.flatten_at <= time(15, 25)
            and math.isfinite(self.slippage_bps_each_side)
            and 0 <= self.slippage_bps_each_side < 1000
            and math.isfinite(self.fees_bps_round_trip)
            and 0 <= self.fees_bps_round_trip < 1000
        ):
            raise InputError("Invalid first-hour replay configuration")


def _serial_config(cfg):
    result = asdict(cfg)
    result["flatten_at"] = cfg.flatten_at.strftime("%H:%M")
    result["strategy"]["first_hour_end"] = cfg.strategy.first_hour_end.strftime("%H:%M")
    result["strategy"]["entry_cutoff"] = cfg.strategy.entry_cutoff.strftime("%H:%M")
    return result


def replay_first_hour_strategy(candles, symbol="UNKNOWN", config=None):
    """Replay at most one trade per session using next observed bar fills.

    A signal sees candles only through its completed five-minute bar. Entry is
    the following observed bar open. If stop and target occur in the same bar,
    the stop wins. Missing sessions are never interpolated.
    """
    cfg = config or FirstHourReplayConfig()
    frame = _prepare_candles(pd.DataFrame(candles))
    frame = frame[(frame.date.dt.time >= time(9, 15)) & (frame.date.dt.time < time(15, 30))].copy()
    frame["session"] = frame.date.dt.date
    sessions = sorted(frame.session.unique())
    if len(sessions) < 2:
        raise InputError("Replay needs at least two intraday sessions")

    trades = []
    rejections = Counter()
    session_results = []
    for session_index in range(1, len(sessions)):
        session = sessions[session_index]
        previous = sessions[session_index - 1]
        history = frame[frame.session.isin([previous, session])].reset_index(drop=True)
        today_indices = list(history.index[history.session == session])
        signal = None
        entry_index = None
        for index in today_indices:
            bar = history.loc[index]
            if bar.date.time() < cfg.strategy.first_hour_end:
                continue
            if bar.date.time() > cfg.strategy.entry_cutoff:
                break
            prefix = history.iloc[: index + 1]
            decision = evaluate_first_hour_pullback(
                prefix, symbol=symbol, now=bar.date + pd.Timedelta(minutes=5), config=cfg.strategy
            )
            if decision["status"] == "SIGNAL":
                candidates = [i for i in today_indices if i > index]
                if candidates:
                    signal, entry_index = decision, candidates[0]
                break
            rejections.update(decision.get("reasons") or [decision["status"]])

        if signal is None:
            session_results.append({"session": str(session), "status": "NO_TRADE"})
            continue

        entry_bar = history.loc[entry_index]
        side = 1 if signal["direction"] == "BULLISH" else -1
        slip = cfg.slippage_bps_each_side / 10000
        entry = float(entry_bar.open) * (1 + side * slip)
        stop, target = float(signal["stop"]), float(signal["target"])
        initial_risk = side * (entry - stop)
        if initial_risk <= 0 or side * (target - entry) <= 0:
            rejections["Next-bar gap invalidated signal levels"] += 1
            session_results.append({"session": str(session), "status": "GAP_INVALIDATED"})
            continue

        exit_price = exit_time = reason = None
        hold = 0
        for index in [i for i in today_indices if i >= entry_index]:
            bar = history.loc[index]
            hold += 1
            open_, high, low, close = map(float, (bar.open, bar.high, bar.low, bar.close))
            stop_gap = open_ <= stop if side > 0 else open_ >= stop
            target_gap = open_ >= target if side > 0 else open_ <= target
            stop_touch = low <= stop if side > 0 else high >= stop
            target_touch = high >= target if side > 0 else low <= target
            if stop_gap:
                exit_price, reason = open_, "GAP_STOP"
            elif target_gap:
                exit_price, reason = open_, "GAP_TARGET"
            elif stop_touch:
                exit_price, reason = stop, "STOP"
            elif target_touch:
                exit_price, reason = target, "TARGET"
            elif bar.date.time() >= cfg.flatten_at:
                exit_price, reason = close, "TIME_EXIT"
            if reason:
                exit_time = bar.date
                break
        if reason is None:
            last = history.loc[today_indices[-1]]
            exit_price, exit_time, reason = float(last.close), last.date, "END_OF_DATA"

        exit_fill = exit_price * (1 - side * slip)
        gross_r = side * (exit_fill - entry) / initial_risk
        friction = (entry + exit_fill) * (cfg.fees_bps_round_trip / 10000) / initial_risk
        net_r = gross_r - friction
        trade = {
            "symbol": symbol,
            "session": str(session),
            "direction": signal["direction"],
            "signal_time": signal["available_at"],
            "entry_time": entry_bar.date.isoformat(),
            "exit_time": exit_time.isoformat(),
            "entry_price": round(entry, 4),
            "exit_price": round(exit_fill, 4),
            "stop": stop,
            "target": target,
            "gross_r": round(gross_r, 4),
            "friction_r": round(friction, 4),
            "net_r": round(net_r, 4),
            "hold_bars": hold,
            "exit_reason": reason,
        }
        trades.append(trade)
        session_results.append({"session": str(session), "status": "TRADE", "net_r": trade["net_r"]})

    pnl = pd.Series([trade["net_r"] for trade in trades], dtype=float)
    wins = int((pnl > 0).sum()) if len(pnl) else 0
    gross_profit = float(pnl[pnl > 0].sum()) if len(pnl) else 0
    gross_loss = -float(pnl[pnl < 0].sum()) if len(pnl) else 0
    curve = pnl.cumsum() if len(pnl) else pd.Series([0.0])
    drawdown = curve - curve.cummax()
    metrics = {
        "sessions": len(sessions) - 1,
        "trades": len(trades),
        "no_trade_sessions": len(sessions) - 1 - len(trades),
        "win_rate": wins / len(trades) if trades else None,
        "expectancy_r": float(pnl.mean()) if trades else None,
        "net_r": float(pnl.sum()) if trades else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "max_drawdown_r": float(drawdown.min()),
        "average_hold_bars": float(pd.Series([t["hold_bars"] for t in trades]).mean()) if trades else None,
    }
    return {
        "kind": "UNDERLYING_INTRADAY_SIGNAL_REPLAY_ONLY",
        "strategy_id": "FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1",
        "strategy_status": "EXPERIMENTAL_PAPER_ONLY",
        "symbol": symbol,
        "config": _serial_config(cfg),
        "metrics": metrics,
        "trades": trades,
        "sessions": session_results,
        "top_rejection_reasons": dict(rejections.most_common(10)),
        "limitations": [
            "Underlying risk-normalised replay; not historical option P&L.",
            "Historical option bid/ask, depth, OI and contract selection remain required.",
            "One symbol at a time; universe survivorship and corporate actions depend on supplied data.",
            "Stop is assumed first when stop and target touch within the same five-minute bar.",
        ],
    }
