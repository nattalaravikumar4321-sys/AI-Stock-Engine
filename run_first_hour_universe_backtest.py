"""Run the first-hour replay locally with authenticated Zerodha history.

This command is read-only. It requests instrument metadata and historical
candles, writes a research artifact, and never sends an order.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import timedelta
from pathlib import Path

import pandas as pd

from contracts import IST, timestamp
from engine import get_kite, load_nse_fno_equity_universe
from first_hour_backtest import replay_first_hour_strategy


def run(days=90, limit=None, output="data/backtests/first_hour_universe.json", pause=0.35):
    if not 10 <= days <= 100 or (limit is not None and limit < 1) or pause < 0.3:
        raise ValueError("Use 10-100 days, a positive optional limit and at least 0.3s request spacing")
    kite = get_kite()
    universe, source = load_nse_fno_equity_universe(kite, refresh=True)
    universe = universe.sort_values("tradingsymbol")
    if limit:
        universe = universe.head(limit)
    end = timestamp().tz_convert(IST)
    start = end - timedelta(days=days)
    results = []
    for _, instrument in universe.iterrows():
        symbol = str(instrument.tradingsymbol)
        try:
            candles = kite.historical_data(
                int(instrument.instrument_token), start.to_pydatetime(), end.to_pydatetime(), "5minute"
            )
            report = replay_first_hour_strategy(pd.DataFrame(candles), symbol)
            results.append({"symbol": symbol, "status": "COMPLETE", **report["metrics"]})
        except Exception as exc:
            results.append({"symbol": symbol, "status": "FAILED", "error": f"{type(exc).__name__}: {exc}"})
        time.sleep(pause)
    complete = [row for row in results if row["status"] == "COMPLETE"]
    trades = sum(row["trades"] for row in complete)
    artifact = {
        "strategy_id": "FIRST_HOUR_PIVOT_VWAP_PULLBACK_V1",
        "strategy_status": "EXPERIMENTAL_PAPER_ONLY",
        "created_at_utc": timestamp().isoformat(),
        "data_source": source + "; Zerodha historical_data 5minute",
        "requested_period": {"start": start.isoformat(), "end": end.isoformat()},
        "universe_count": len(universe),
        "complete_symbols": len(complete),
        "failed_symbols": len(results) - len(complete),
        "aggregate": {
            "sessions": sum(row["sessions"] for row in complete),
            "trades": trades,
            "net_r": sum(row["net_r"] for row in complete),
            "weighted_expectancy_r": sum(row["net_r"] for row in complete) / trades if trades else None,
            "positive_symbols": sum(row["net_r"] > 0 for row in complete),
        },
        "results": results,
        "decision": "DO_NOT_PROMOTE_WITHOUT_OUT_OF_SAMPLE_AND_OPTION_QUOTE_GATES",
        "limitations": [
            "Underlying signal replay only; not historical option P&L.",
            "Current instrument master creates survivorship bias for older periods.",
            "Historical option bid/ask, depth, OI and costs remain mandatory before paper admission.",
        ],
    }
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(artifact, indent=2, allow_nan=False), encoding="utf-8")
    return destination, artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", default="data/backtests/first_hour_universe.json")
    args = parser.parse_args()
    destination, artifact = run(args.days, args.limit, args.output)
    print(f"Saved: {destination}")
    print(json.dumps(artifact["aggregate"], indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
