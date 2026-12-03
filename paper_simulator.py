"""Local event-sourced long-option paper ledger. No broker object or broker calls."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pandas as pd

from contracts import Calendar, InputError, required_timestamp, timestamp
from metrics import performance_metrics
from risk import Costs, validate_quote

DEFAULT_DB = Path(__file__).resolve().parent / "data/paper.sqlite3"


class PaperLedger:
    def __init__(self, path=None, initial_capital=10000, costs=None):
        self.path = Path(path or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.costs = costs or Costs()
        if not math.isfinite(initial_capital) or initial_capital <= 0:
            raise InputError("Positive finite initial capital required")
        with self.connection() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT UNIQUE NOT NULL,trade_id TEXT NOT NULL,kind TEXT NOT NULL,at TEXT NOT NULL,payload TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable event log'); END"
            )
            db.execute(
                "CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable event log'); END"
            )
            if db.execute("SELECT count(*) FROM events").fetchone()[0] == 0:
                self.append(
                    db,
                    "ACCOUNT",
                    "ACCOUNT_CREATED",
                    {"capital": initial_capital, "costs": asdict(self.costs)},
                )
            saved = self.read(db)[0]["payload"]
            self.costs = Costs(**saved["costs"])
            self.initial_capital = saved["capital"]
            for event in self.read(db):
                if event["kind"] == "COSTS_CHANGED":
                    self.costs = Costs(**event["payload"]["costs"])

    def change_costs(self, costs, reason, at=None):
        """Append a prospective cost phase only when every position is resolved."""
        with self.connection() as db:
            _, positions = self.state(db)
            if any(p["status"] not in ("closed", "cancelled") for p in positions.values()):
                raise InputError("Resolve all open or pending positions before changing cost assumptions")
            previous = self.read(db)[0]["payload"]["costs"]
            for event in self.read(db):
                if event["kind"] == "COSTS_CHANGED":
                    previous = event["payload"]["costs"]
            if previous != asdict(costs):
                self.append(db, "ACCOUNT", "COSTS_CHANGED", {
                    "previous_costs": previous, "costs": asdict(costs), "reason": str(reason),
                }, at)
            self.costs = costs

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def append(self, db, trade_id, kind, payload, at=None, event_id=None):
        db.execute(
            "INSERT INTO events(event_id,trade_id,kind,at,payload) VALUES(?,?,?,?,?)",
            (
                event_id or str(uuid4()),
                trade_id,
                kind,
                timestamp(at).isoformat(),
                json.dumps(payload, allow_nan=False, default=str),
            ),
        )

    def read(self, db):
        return [
            dict(seq=r[0], event_id=r[1], trade_id=r[2], kind=r[3], at=r[4], payload=json.loads(r[5]))
            for r in db.execute("SELECT seq,event_id,trade_id,kind,at,payload FROM events ORDER BY seq")
        ]

    def state(self, db):
        cash = self.initial_capital
        positions = {}
        event_costs = None
        for e in self.read(db):
            d = e["payload"]
            ident = e["trade_id"]
            kind = e["kind"]
            if kind in ("ACCOUNT_CREATED", "COSTS_CHANGED"):
                event_costs = Costs(**d["costs"])
            elif kind == "CREATED":
                positions[ident] = {
                    **d,
                    "trade_id": ident,
                    "status": "created",
                    "remaining": 0,
                    "realized_pnl": 0.0,
                    "exit_fees": 0.0,
                    "created_at": e["at"],
                    "last_event_at": e["at"],
                }
            elif kind == "PENDING":
                positions[ident]["status"] = "pending"
            elif kind == "FILLED":
                p = positions[ident]
                p.update(d)
                p.update(status="open", remaining=p["quantity"], opened_at=e["at"])
                cash -= d["price"] * d["quantity"] + d["entry_fee"]
            elif kind == "MARK":
                positions[ident].update(mark=d["price"], mark_at=e["at"], mark_fee=d["estimated_exit_fee"])
            elif kind == "CLOSED":
                p = positions[ident]
                cash += d["price"] * d["quantity"] - d["fee"]
                p["remaining"] -= d["quantity"]
                p["exit_fees"] += d["fee"]
                p["realized_pnl"] += d["net_pnl"]
                p["status"] = "closed" if p["remaining"] == 0 else "partial"
                p["last_exit_price"] = d["price"]
                p["closed_at"] = e["at"]
                p["mark"] = d["price"]
                p["mark_at"] = e["at"]
                p["mark_fee"] = event_costs.fee(d["price"] * p["remaining"], "SELL") if p["remaining"] else 0.0
            elif kind == "CANCELLED":
                positions[ident]["status"] = "cancelled"
            if ident in positions:
                previous = positions[ident].get("last_event_at", e["at"])
                positions[ident]["last_event_at"] = max(timestamp(previous), timestamp(e["at"])).isoformat()
        self.costs = event_costs or self.costs
        return cash, positions

    def create(self, contract, lots, mode="MANUAL HYPOTHETICAL", stop=None, target=None, at=None):
        if mode not in (
            "MANUAL HYPOTHETICAL",
            "SIMULATED FROM HISTORICAL QUOTES",
            "SIMULATED FROM LIVE QUOTES",
        ):
            raise InputError("Explicit paper provenance required")
        lot = float(contract.get("lot_size", 0))
        lots = float(lots)
        if (
            not math.isfinite(lot)
            or lot <= 0
            or lot != int(lot)
            or not math.isfinite(lots)
            or lots < 1
            or lots != int(lots)
        ):
            raise InputError("Whole lots and current contract lot size required")
        required = {"tradingsymbol", "underlying", "expiry", "option_type", "strike"}
        if not required.issubset(contract) or contract["option_type"] not in ("CE", "PE"):
            raise InputError("Complete stock option contract metadata required")
        if (
            not str(contract["tradingsymbol"]).strip()
            or not str(contract["underlying"]).strip()
            or not math.isfinite(float(contract["strike"]))
            or float(contract["strike"]) <= 0
        ):
            raise InputError("Valid underlying, identifier and positive strike required")
        if str(contract["underlying"]).upper() in (
            "NIFTY",
            "BANKNIFTY",
            "FINNIFTY",
            "MIDCPNIFTY",
            "NIFTYNXT50",
        ):
            raise InputError("Stock options only")
        if required_timestamp(contract["expiry"]).date() < timestamp(at).date():
            raise InputError("Expired contract")
        for value in (stop, target):
            if value is not None and (not math.isfinite(float(value)) or value <= 0):
                raise InputError("Positive stop/target required")
        for field in ("entry_stop_fraction", "entry_target_fraction"):
            value = contract.get(field)
            if value is not None and (not math.isfinite(float(value)) or not 0 < float(value) < 1):
                raise InputError("Paper premium fractions must lie between zero and one")
        ident = str(uuid4())
        payload = {
            **contract,
            "lot_size": int(lot),
            "lots": int(lots),
            "quantity": int(lots * lot),
            "mode": mode,
            "stop": stop,
            "target": target,
        }
        with self.connection() as db:
            self.append(db, ident, "CREATED", payload, at)
            self.append(db, ident, "PENDING", {}, at)
        return ident

    def fill(self, ident, quote, now=None, calendar=None, manual_hypothetical=False):
        with self.connection() as db:
            cash, all_positions = self.state(db)
            p = all_positions[ident]
            if p["status"] != "pending":
                raise InputError("Only pending positions can fill")
            if timestamp(now) < timestamp(p["last_event_at"]):
                raise InputError("Fill precedes position creation or latest event")
            if manual_hypothetical:
                if p["mode"] != "MANUAL HYPOTHETICAL":
                    raise InputError("Historical mode cannot bypass quote validation")
                ask = float(quote.get("ask", 0))
                if not math.isfinite(ask) or ask <= 0:
                    raise InputError("Positive manual hypothetical ask required")
            else:
                self.check_quote(p, quote, now, calendar)
                if float(quote["ask_qty"]) < p["quantity"]:
                    raise InputError("Displayed ask quantity insufficient for requested lots")
                ask = float(quote["ask"])
            price = ask * (1 + self.costs.slippage_bps / 10000)
            fee = self.costs.fee(price * p["quantity"], "BUY")
            if price * p["quantity"] + fee > cash:
                raise InputError("Insufficient paper cash; fractional lots prohibited")
            if (p["stop"] is not None and p["stop"] >= price) or (
                p["target"] is not None and p["target"] <= price
            ):
                raise InputError("Long premium stop must be below fill and target above fill")
            self.append(
                db,
                ident,
                "FILLED",
                dict(
                    price=price,
                    stop=price * (1 - float(p["entry_stop_fraction"]))
                    if p.get("entry_stop_fraction") is not None
                    else p["stop"],
                    target=price * (1 + float(p["entry_target_fraction"]))
                    if p.get("entry_target_fraction") is not None
                    else p["target"],
                    quantity=p["quantity"],
                    entry_fee=fee,
                    fill_provenance=p["mode"],
                    fill_source="MANUAL HYPOTHETICAL"
                    if manual_hypothetical
                    else quote.get("source", "SUPPLIED QUOTE"),
                    quote_timestamp=quote.get("quote_timestamp"),
                    manual_override=manual_hypothetical,
                ),
                now,
            )
        return ident

    def check_quote(self, p, q, now, calendar):
        for key in ("tradingsymbol", "underlying", "option_type"):
            if key not in q or str(q[key]).strip().upper() != str(p[key]).strip().upper():
                raise InputError("Quote and position contract metadata mismatch: " + key)
        try:
            for key in ("strike", "lot_size"):
                value = float(q[key])
                if not math.isfinite(value) or value != float(p[key]):
                    raise InputError("Quote and position contract metadata mismatch: " + key)
            if required_timestamp(q["expiry"]).date() != required_timestamp(p["expiry"]).date():
                raise InputError("Quote and position contract metadata mismatch: expiry")
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError("Quote and position contract metadata mismatch") from exc
        reasons = validate_quote(q, now, calendar or Calendar.load())
        if reasons:
            raise InputError(" / ".join(reasons))

    def close(
        self,
        ident,
        quote,
        lots=None,
        now=None,
        calendar=None,
        manual_hypothetical=False,
        reason="MANUAL_CLOSE",
    ):
        with self.connection() as db:
            _, all_positions = self.state(db)
            p = all_positions[ident]
            if p["status"] not in ("open", "partial"):
                raise InputError("Only open/partial positions can close; double-close rejected")
            if timestamp(now) < timestamp(p["last_event_at"]):
                raise InputError("Exit precedes entry")
            count = p["remaining"] // p["lot_size"] if lots is None else float(lots)
            if (
                not math.isfinite(count)
                or count < 1
                or count != int(count)
                or count * p["lot_size"] > p["remaining"]
            ):
                raise InputError("Exit quantity must be available whole lots")
            quantity = int(count * p["lot_size"])
            if manual_hypothetical:
                if p["mode"] != "MANUAL HYPOTHETICAL":
                    raise InputError("Historical mode cannot bypass quote validation")
                bid = float(quote.get("bid", 0))
                if not math.isfinite(bid) or bid <= 0:
                    raise InputError("Positive manual hypothetical bid required")
            else:
                self.check_quote(p, quote, now, calendar)
                if float(quote["bid_qty"]) < quantity:
                    raise InputError("Displayed bid quantity insufficient")
                bid = float(quote["bid"])
            price = bid * (1 - self.costs.slippage_bps / 10000)
            fee = self.costs.fee(price * quantity, "SELL")
            pnl = (price - p["price"]) * quantity - fee - p["entry_fee"] * quantity / p["quantity"]
            self.append(
                db,
                ident,
                "CLOSED",
                dict(
                    price=price,
                    quantity=quantity,
                    fee=fee,
                    net_pnl=pnl,
                    reason=reason,
                    manual_override=manual_hypothetical,
                    quote_timestamp=quote.get("quote_timestamp"),
                ),
                now,
            )
        return pnl

    def cancel(self, ident, now=None):
        with self.connection() as db:
            _, p = self.state(db)
            if p[ident]["status"] != "pending":
                raise InputError("Only pending positions can cancel")
            if timestamp(now) < timestamp(p[ident]["last_event_at"]):
                raise InputError("Cancellation precedes position creation")
            self.append(db, ident, "CANCELLED", {}, now)

    def process_quote(self, ident, quote, now=None, calendar=None):
        with self.connection() as db:
            _, all_positions = self.state(db)
            p = all_positions[ident]
            if p["status"] not in ("open", "partial"):
                raise InputError("Only open positions can mark")
            self.check_quote(p, quote, now, calendar)
            if timestamp(now) < timestamp(p["last_event_at"]) or (
                p.get("mark_at") and timestamp(now) < timestamp(p["mark_at"])
            ):
                raise InputError("Out-of-order mark")
            price = float(quote["bid"]) * (1 - self.costs.slippage_bps / 10000)
            self.append(
                db,
                ident,
                "MARK",
                {"price": price, "estimated_exit_fee": self.costs.fee(price * p["remaining"], "SELL")},
                now,
            )
        if p.get("stop") is not None and float(quote["bid"]) <= p["stop"]:
            return self.close(ident, quote, now=now, calendar=calendar, reason="PREMIUM_STOP")
        if p.get("target") is not None and float(quote["bid"]) >= p["target"]:
            return self.close(ident, quote, now=now, calendar=calendar, reason="PREMIUM_TARGET")
        return None

    def positions(self):
        with self.connection() as db:
            cash, records = self.state(db)
        rows = []
        for p in records.values():
            row = p.copy()
            qty = p.get("remaining", 0)
            row["unrealized_pnl"] = (
                (p["mark"] - p["price"]) * qty - p["entry_fee"] * qty / p["quantity"] - p.get("mark_fee", 0)
                if qty and "mark" in p
                else None
            )
            rows.append(row)
        return pd.DataFrame(rows)

    def events(self):
        with self.connection() as db:
            return self.read(db)

    def performance(self):
        with self.connection() as db:
            cash, positions = self.state(db)
            events = self.read(db)
        trades = [
            dict(
                net_pnl=p["realized_pnl"],
                fees=p.get("entry_fee", 0) + p["exit_fees"],
                direction="LONG_" + p["option_type"],
            )
            for p in positions.values()
            if p["status"] == "closed"
        ]
        marked = all(not p["remaining"] or "mark" in p for p in positions.values())
        equity = cash + sum(
            p["remaining"] * p.get("mark", p.get("price", 0)) - p.get("mark_fee", 0)
            for p in positions.values()
            if p["remaining"]
        )
        # Historical account equity reconstructed at each event, using only marks available then.
        curve = [{"equity": self.initial_capital}]
        history_cash = self.initial_capital
        holdings = {}
        event_costs = None
        for e in events:
            d = e["payload"]
            ident = e["trade_id"]
            if e["kind"] in ("ACCOUNT_CREATED", "COSTS_CHANGED"):
                event_costs = Costs(**d["costs"])
                if e["kind"] == "COSTS_CHANGED":
                    continue
            elif e["kind"] == "FILLED":
                history_cash -= d["price"] * d["quantity"] + d["entry_fee"]
                holdings[ident] = {"qty": d["quantity"], "mark": d["price"], "fee": 0}
            elif e["kind"] == "MARK" and ident in holdings:
                holdings[ident].update(mark=d["price"], fee=d["estimated_exit_fee"])
            elif e["kind"] == "CLOSED":
                history_cash += d["price"] * d["quantity"] - d["fee"]
                holdings[ident]["qty"] -= d["quantity"]
                holdings[ident]["mark"] = d["price"]
                holdings[ident]["fee"] = (
                    event_costs.fee(d["price"] * holdings[ident]["qty"], "SELL")
                    if holdings[ident]["qty"]
                    else 0.0
                )
            curve.append(
                {
                    "equity": history_cash
                    + sum(p["qty"] * p["mark"] - p["fee"] for p in holdings.values() if p["qty"])
                }
            )
        result = performance_metrics(trades, curve, self.initial_capital)
        result["closed_trade_realized_pnl"] = result["net_realized_pnl"]
        result["net_realized_pnl"] = sum(p["realized_pnl"] for p in positions.values())
        result["fees"] = sum(e["payload"].get("entry_fee", 0) for e in events if e["kind"] == "FILLED") + sum(
            e["payload"].get("fee", 0) for e in events if e["kind"] == "CLOSED"
        )
        result["turnover"] = sum(
            e["payload"]["price"] * e["payload"]["quantity"]
            for e in events
            if e["kind"] in ("FILLED", "CLOSED")
        )
        result["sample_note"] = (
            "Hit rate, expectancy and profit factor use fully closed trade IDs; account realized P&L, fees and turnover include partial exits and open-position entry fees."
        )
        result["provenance_breakdown"] = {
            mode: dict(
                closed_trades=sum(p["status"] == "closed" for p in positions.values() if p["mode"] == mode),
                realized_pnl=sum(p["realized_pnl"] for p in positions.values() if p["mode"] == mode),
            )
            for mode in (
                "MANUAL HYPOTHETICAL",
                "SIMULATED FROM HISTORICAL QUOTES",
                "SIMULATED FROM LIVE QUOTES",
            )
        }
        result.update(
            cash=round(cash, 2),
            current_equity_estimate=round(equity, 2),
            marks_complete=marked,
            mark_note="Marks are last observed bid snapshots; freshness must be revalidated before use.",
            capital_in_use=sum(p["remaining"] * p.get("price", 0) for p in positions.values()),
            open_positions=sum(p["remaining"] > 0 for p in positions.values()),
            provenance="PAPER_SIM — hypothetical; never broker executions",
        )
        return result

    def import_legacy_journal(self, file):
        """Archive original records byte-for-byte; do not fabricate an opening cash balance."""
        content = Path(file).read_bytes()
        digest = sha256(content).hexdigest()
        with self.connection() as db:
            self.append(
                db,
                "LEGACY",
                "LEGACY_ARCHIVED",
                {
                    "sha256": digest,
                    "original_name": Path(file).name,
                    "content_utf8": content.decode("utf-8-sig"),
                },
                event_id="legacy-" + digest,
            )
        return digest


def open_position(contract, lots, quote, db_path=DEFAULT_DB, **kwargs):
    ledger = PaperLedger(db_path)
    create_keys = {k: kwargs.pop(k) for k in list(kwargs) if k in ("mode", "stop", "target")}
    ident = ledger.create(contract, lots, at=kwargs.get("now"), **create_keys)
    return ledger.fill(ident, quote, **kwargs)


def close_position(trade_id, quote, db_path=DEFAULT_DB, **kwargs):
    return PaperLedger(db_path).close(trade_id, quote, **kwargs)


def positions(db_path=DEFAULT_DB):
    return PaperLedger(db_path).positions()


def performance(db_path=DEFAULT_DB):
    return PaperLedger(db_path).performance()
