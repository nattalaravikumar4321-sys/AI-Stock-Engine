"""Auditable account/trade metrics; no unsupported accuracy or ruin estimates."""

import math

import pandas as pd


def performance_metrics(trades, equity, initial_capital, exposure=0.0):
    records = pd.DataFrame(trades)
    pnl = pd.to_numeric(records.get("net_pnl", pd.Series(dtype=float)), errors="coerce").dropna()
    curve = pd.DataFrame(equity)
    values = pd.to_numeric(curve.get("equity", pd.Series([initial_capital])), errors="coerce").dropna()
    peak = values.cummax()
    draw = values / peak - 1
    longest = run = 0
    for underwater in draw < 0:
        run = run + 1 if underwater else 0
        longest = max(longest, run)
    n = len(pnl)
    wins = int((pnl > 0).sum())
    losses = int((pnl < 0).sum())
    p = wins / n if n else None
    ci = None
    if n:
        z = 1.96
        denominator = 1 + z * z / n
        centre = (p + z * z / (2 * n)) / denominator
        margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
        ci = [max(0, centre - margin), min(1, centre + margin)]
    profit = float(pnl[pnl > 0].sum())
    loss = -float(pnl[pnl < 0].sum())
    hold = pd.to_numeric(records.get("hold_bars", pd.Series(dtype=float)), errors="coerce")
    return dict(
        sample_size=n,
        wins=wins,
        losses=losses,
        hit_rate=p,
        hit_rate_wilson_95=ci,
        expectancy=float(pnl.mean()) if n else None,
        profit_factor=profit / loss if loss else None,
        profit_factor_note="Undefined when no losing trades" if not loss else "",
        net_realized_pnl=float(pnl.sum()),
        ending_equity=float(values.iloc[-1]),
        total_return_pct=(float(values.iloc[-1]) / initial_capital - 1) * 100,
        max_drawdown_pct=float(draw.min()) * 100,
        drawdown_duration_observations=longest,
        average_hold_bars=float(hold.mean()) if hold.notna().any() else None,
        fees=float(pd.to_numeric(records.get("fees", pd.Series(dtype=float)), errors="coerce").sum()),
        turnover=float(pd.to_numeric(records.get("turnover", pd.Series(dtype=float)), errors="coerce").sum()),
        exposure_fraction=exposure,
        risk_of_ruin=None,
        risk_of_ruin_note="Not estimated: no defensible independent-return distribution assumed",
        direction_breakdown={
            str(side): {"trades": len(g), "net_pnl": float(g.net_pnl.sum())}
            for side, g in records.groupby("direction")
        }
        if "direction" in records
        else {},
        regime_breakdown={
            str(regime): {"trades": len(g), "net_pnl": float(g.net_pnl.sum())}
            for regime, g in records.groupby("regime")
        }
        if "regime" in records
        else {},
        uncertainty="Small samples, selection bias, regime changes and costs can dominate these results.",
    )
