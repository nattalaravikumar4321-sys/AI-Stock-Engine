"""Read-only campaign statistics. Observations and screen photos are not fills."""
from __future__ import annotations

from collections import Counter
from statistics import mean

from contracts import IST, required_timestamp, timestamp


def _day(value):
    try:
        return required_timestamp(value).tz_convert(IST).date().isoformat()
    except (ValueError, TypeError):
        return None


def _results(rows):
    pnl = [float(p.get("realized_pnl", 0)) for p in rows]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p < 0]
    return {"closed_trades": len(pnl), "wins": len(wins), "losses": len(losses),
            "win_rate": len(wins) / len(pnl) if pnl else None,
            "average_win": mean(wins) if wins else None,
            "average_loss": mean(losses) if losses else None,
            "expectancy": mean(pnl) if pnl else None,
            "profit_factor": sum(wins) / -sum(losses) if losses else None,
            "net_pnl": sum(pnl),
            "recorded_charges": sum(float(p.get("entry_fee", 0)) + float(p.get("exit_fees", 0)) for p in rows)}


def campaign_analysis(positions, events, config, notes=(), now=None):
    sessions = set(config["sessions"])
    # Use actual entry-fill dates, not signal dates or the time a report was generated.
    fills = {e["trade_id"]: e for e in events if e["kind"] == "FILLED" and _day(e["at"]) in sessions}
    eligible = [p for p in positions if p["trade_id"] in fills]
    cohort = [p for p in eligible if p.get("mode") == "SIMULATED FROM LIVE QUOTES"]
    fills = {p["trade_id"]: fills[p["trade_id"]] for p in cohort}
    closed = [p for p in cohort if p["status"] == "closed"]
    grouped = {}
    for p in closed:
        classification = p.get("paper_classification") or "LEGACY_QUALIFIED"
        phase = p.get("phase_id") or "ORIGINAL_BASELINE"
        version = p.get("strategy_version") or "UNKNOWN"
        evidence = p.get("signal_evidence") or {}
        regime = p.get("entry_market_regime") or evidence.get("entry_market_regime") or "UNKNOWN"
        market_direction = p.get("entry_market_direction") or "UNKNOWN"
        for dimension, value in (("admission", classification), ("option", p["option_type"]),
                                 ("regime", regime), ("market_direction", market_direction),
                                 ("setup", evidence.get("setup_type") or "UNKNOWN")):
            key = (dimension, str(value), classification, phase, version)
            grouped.setdefault(key, []).append(p)
    groups = [{"dimension": k[0], "group": k[1], "classification": k[2],
               "phase_id": k[3], "strategy_version": k[4], **_results(rows)}
              for k, rows in sorted(grouped.items())]
    curve = peak = drawdown = 0.0
    for event in events:
        if event["kind"] == "CLOSED" and event["trade_id"] in fills:
            curve += float(event["payload"]["net_pnl"])
            peak = max(peak, curve)
            drawdown = max(drawdown, peak - curve)
    journal = []
    for p in cohort:
        exits = [e for e in events if e["trade_id"] == p["trade_id"] and e["kind"] == "CLOSED"]
        evidence = p.get("signal_evidence") or {}
        journal.append({
            "stock": p["underlying"], "contract": p["tradingsymbol"],
            "option": "CALL" if p["option_type"] == "CE" else "PUT", "strike": p["strike"], "expiry": p["expiry"],
            "classification": p.get("paper_classification") or "LEGACY_QUALIFIED",
            "phase_id": p.get("phase_id") or "ORIGINAL_BASELINE", "entry_at": fills[p["trade_id"]]["at"],
            "entry_premium": p.get("price"), "stop_premium": p.get("stop"),
            "active_target_premium": p.get("target"), "status": p["status"],
            "quantity": p["quantity"], "remaining": p.get("remaining", 0),
            "score": evidence.get("score"), "evidence_coverage_pct": evidence.get("evidence_coverage_pct"),
            "entry_reason": evidence.get("setup_type") or "Recorded strategy evidence",
            "exit_at": exits[-1]["at"] if exits else None,
            "exit_premium": exits[-1]["payload"].get("price") if exits else None,
            "exit_reason": exits[-1]["payload"].get("reason") if exits else None,
            "net_realized_pnl": float(p.get("realized_pnl", 0)),
            "recorded_charges": float(p.get("entry_fee", 0)) + float(p.get("exit_fees", 0)),
            "gross_realized_pnl": float(p.get("realized_pnl", 0)) +
                float(p.get("entry_fee", 0)) * (p["quantity"] - p.get("remaining", 0)) / p["quantity"] + float(p.get("exit_fees", 0)),
            "unrealized_pnl_last_observation": p.get("unrealized_pnl"),
            "outcome_complete": p["status"] == "closed",
        })
    today = timestamp(now).tz_convert(IST).date().isoformat()
    daily = [{"date": d, "filled_stocks": None if d > today else len({p["underlying"] for p in cohort if _day(fills[p["trade_id"]]["at"]) == d}),
              "session_state": "UPCOMING" if d > today else "TODAY" if d == today else "PAST"}
             for d in sorted(sessions)]
    # Rejections are counts of saved checks, never unique lost trades or missed profits.
    blockers = Counter()
    for note in notes:
        for row in note.get("candidate_decisions", []):
            for reason in set(filter(None, str(row.get("wait_reasons") or "").split(" | "))):
                blockers[reason] += 1
    return {"summary": _results(closed), "days": daily, "groups": groups, "trade_journal": journal,
            "excluded_non_live_paper_fills": len(eligible) - len(cohort),
            "unresolved_filled_positions": sum(p["status"] != "closed" for p in cohort),
            "realized_drawdown_rupees": drawdown,
            "rejection_checks": [{"reason": k, "recorded_checks": v} for k, v in blockers.most_common(12)],
            "limits": "Statistics use fully closed entry cohorts within these campaign dates and separate policy phases. Drawdown here uses recorded realized exits only; account marked-equity drawdown is reported separately. No measured missed-opportunity or false-signal rate exists without independent labels and subsequent executable quotes. Unknown regimes stay unknown. Scores are evidence scores, not win probabilities."}


def campaign_markdown(report):
    s = report["summary"]
    rate = f"{s['win_rate']:.1%}" if s["win_rate"] is not None else "Not available"
    expectancy = f"Rs {s['expectancy']:.2f}" if s["expectancy"] is not None else "Not available"
    lines = ["# Paper campaign performance", "", "Paper simulation only; not broker executions.", "",
             f"Fully closed trades: {s['closed_trades']}; win rate: {rate}.",
             f"Net result: Rs {s['net_pnl']:.2f}; average net result per closed trade: {expectancy}.",
             f"Recorded charges on closed trades: Rs {s['recorded_charges']:.2f}.",
             f"Unresolved filled positions: {report['unresolved_filled_positions']}.", "",
             "| Stock | Option | Status | Entry premium | Exit premium | Net realized P&L |",
             "| --- | --- | --- | ---: | ---: | ---: |"]
    for r in report["trade_journal"]:
        exit_price = f"{r['exit_premium']:.2f}" if r["exit_premium"] is not None else "Awaiting observed exit"
        lines.append(f"| {r['stock']} | {r['option']} | {r['status']} | {r['entry_premium']:.2f} | {exit_price} | {r['net_realized_pnl']:.2f} |")
    if not report["trade_journal"]:
        lines.append("| No entry fills recorded | — | — | — | — | — |")
    return "\n".join(lines + ["", report["limits"], ""])
