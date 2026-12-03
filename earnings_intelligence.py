"""Sourced quarterly actuals, dated estimates and earnings reaction analysis; no invented consensus."""

from __future__ import annotations

import json
import sqlite3
import xml.etree.ElementTree as ET
from datetime import time
from hashlib import sha256
from pathlib import Path

import pandas as pd

from contracts import BASE, IST, InputError, required_timestamp, timestamp
from event_intelligence import official_url

DEFAULT_DB = BASE / "data/earnings.sqlite3"


def normalize_financial(row, now=None):
    required = ("symbol", "period_end", "published_at", "source_url", "currency", "basis")
    if any(not row.get(k) for k in required):
        raise InputError("Financial record needs symbol,period_end,published_at,source_url,currency,basis")
    current = timestamp(now)
    pub = required_timestamp(row["published_at"])
    if pub > current:
        raise InputError("Future financial publication not available")
    record = {
        k: None if pd.isna(row.get(k)) else row.get(k)
        for k in ("revenue", "net_profit", "eps", "guidance_assessment")
    }
    for key in ("revenue", "net_profit", "eps"):
        if record[key] is not None:
            record[key] = float(record[key])
            import math

            if not math.isfinite(record[key]):
                raise InputError("Non-finite financial value")
    record.update(
        symbol=str(row["symbol"]).strip().upper(),
        period_end=str(required_timestamp(row["period_end"]).date()),
        published_at=pub.tz_convert("UTC").isoformat(),
        available_at=max(pub, required_timestamp(row.get("available_at") or current))
        .tz_convert("UTC")
        .isoformat(),
        source_url=row["source_url"],
        source_verified=official_url(row["source_url"])
        and row.get("verification_method") in ("OFFICIAL_HTTP_XBRL", "USER_REVIEWED_ORIGINAL"),
        verification_method=row.get("verification_method", "USER_SUPPLIED_UNVERIFIED_FIGURES"),
        currency=str(row["currency"]).upper(),
        basis=str(row["basis"]).upper(),
        statement_type=str(row.get("statement_type", "QUARTER")),
        units="currency units, normalized before import",
        retrieved_at_utc=current.tz_convert("UTC").isoformat(),
    )
    if record["basis"] not in ("CONSOLIDATED", "STANDALONE"):
        raise InputError("Financial basis must be CONSOLIDATED or STANDALONE")
    record["id"] = sha256(json.dumps(record, sort_keys=True, default=str).encode()).hexdigest()
    return record


class EarningsStore:
    def __init__(self, path=None):
        self.path = Path(path or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS actuals(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS estimates(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")

    def import_actuals(self, data, now=None):
        rows = [normalize_financial(r, now) for r in pd.DataFrame(data).to_dict("records")]
        with sqlite3.connect(self.path) as db:
            for r in rows:
                db.execute(
                    "INSERT OR IGNORE INTO actuals VALUES(?,?)", (r["id"], json.dumps(r, allow_nan=False))
                )
        return rows

    def import_estimates(self, data, now=None):
        result = []
        for r in pd.DataFrame(data).to_dict("records"):
            if not all(
                r.get(k) for k in ("symbol", "period_end", "available_at", "source_url", "currency", "basis")
            ):
                raise InputError("Estimates require dated period/source/currency/basis")
            available = required_timestamp(r["available_at"])
            current = timestamp(now)
            if available > current:
                raise InputError("Future estimate unavailable")
            values = {
                k: float(r[k]) if pd.notna(r.get(k)) else None for k in ("revenue", "net_profit", "eps")
            }
            import math

            if any(v is not None and not math.isfinite(v) for v in values.values()):
                raise InputError("Invalid estimate")
            item = {
                **values,
                "symbol": str(r["symbol"]).upper(),
                "period_end": str(required_timestamp(r["period_end"]).date()),
                "available_at": available.tz_convert("UTC").isoformat(),
                "source_url": r["source_url"],
                "currency": str(r["currency"]).upper(),
                "basis": str(r["basis"]).upper(),
            }
            ident = sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
            with sqlite3.connect(self.path) as db:
                db.execute("INSERT OR IGNORE INTO estimates VALUES(?,?)", (ident, json.dumps(item)))
            result.append(item)
        return result

    def rows(self, table="actuals", now=None):
        if table not in ("actuals", "estimates"):
            raise InputError("Unknown financial table")
        current = timestamp(now)
        with sqlite3.connect(self.path) as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM " + table)]
        return [
            r
            for r in rows
            if required_timestamp(r["available_at"]) <= current
            and (table != "actuals" or required_timestamp(r["published_at"]) <= current)
        ]


def financial_comparison(rows, symbol, now=None):
    current = timestamp(now)
    data = [
        r
        for r in rows
        if r["symbol"] == symbol
        and required_timestamp(r["available_at"]) <= current
        and required_timestamp(r["published_at"]) <= current
        and r.get("statement_type", "QUARTER") == "QUARTER"
    ]
    if not data:
        return {
            "symbol": symbol,
            "status": "DATA UNAVAILABLE",
            "missing_reason": "No sourced quarterly actuals",
        }
    data = sorted(data, key=lambda r: (r["period_end"], r["published_at"]))
    latest = data[-1]
    comparable = {
        r["period_end"]: r
        for r in data
        if r["basis"] == latest["basis"] and r["currency"] == latest["currency"]
    }
    end = pd.Timestamp(latest["period_end"])
    prior_q = (end - pd.offsets.QuarterEnd()).date().isoformat()
    prior_y = (end - pd.DateOffset(years=1)).date().isoformat()
    output = {
        "symbol": symbol,
        "status": "OK",
        "actual": latest,
        "net_margin_pct": latest["net_profit"] / latest["revenue"] * 100
        if latest.get("revenue") and latest.get("net_profit") is not None
        else None,
    }
    for label, period in [("qoq", prior_q), ("yoy", prior_y)]:
        old = comparable.get(period)
        output[label + "_comparison_available"] = old is not None
        for metric in ("revenue", "net_profit", "eps"):
            value = latest.get(metric)
            before = old.get(metric) if old else None
            output[label + "_" + metric + "_growth_pct"] = (
                (value / before - 1) * 100
                if value is not None and before is not None and before > 0
                else None
            )
            output[label + "_" + metric + "_absolute_change"] = (
                value - before if value is not None and before is not None else None
            )
    return output


def earnings_surprise(actual, estimates):
    eligible = [
        r
        for r in estimates
        if r["symbol"] == actual["symbol"]
        and r["period_end"] == actual["period_end"]
        and r["currency"] == actual["currency"]
        and r["basis"] == actual["basis"]
        and required_timestamp(r["available_at"]) < required_timestamp(actual["published_at"])
    ]
    if not eligible:
        return dict(
            status="UNAVAILABLE",
            note="No comparable estimate known before results; growth is not an earnings surprise",
        )
    estimate = max(eligible, key=lambda r: r["available_at"])
    result = {"status": "OK", "estimate": estimate}
    for metric in ("revenue", "net_profit", "eps"):
        a = actual.get(metric)
        e = estimate.get(metric)
        result[metric + "_surprise_pct"] = (
            (a - e) / abs(e) * 100 if a is not None and e is not None and e != 0 else None
        )
    return result


def reaction_scenario(fundamental_assessment, price_change_pct):
    if fundamental_assessment not in ("POSITIVE", "NEGATIVE") or price_change_pct is None:
        return "INSUFFICIENT_EVIDENCE"
    if price_change_pct == 0:
        return "NO_DIRECTIONAL_PRICE_CONFIRMATION"
    return (
        fundamental_assessment
        + "_RESULTS_"
        + ("BULLISH" if price_change_pct > 0 else "BEARISH")
        + "_PRICE_REACTION"
    )


def event_study(event, prices, horizon=5, as_of=None):
    """Historical reaction only, with availability explicitly after the event and outcome bars."""
    available = required_timestamp(event.get("published_at_utc") or event.get("available_at_utc"))
    if (
        pd.Timestamp.combine(available.tz_convert(IST).date(), time(9, 15)).tz_localize(IST)
        <= available.tz_convert(IST)
        < pd.Timestamp.combine(available.tz_convert(IST).date(), time(15, 30)).tz_localize(IST)
    ):
        return {
            "status": "UNAVAILABLE",
            "note": "Intraday announcement requires intraday price data to isolate its reaction; daily opening gap is not an announcement reaction",
        }
    frame = pd.DataFrame(prices).copy()
    frame["date"] = frame.date.map(required_timestamp).map(lambda t: t.tz_convert(IST))
    frame["close_available"] = frame.date.map(
        lambda t: timestamp(pd.Timestamp.combine(t.date(), time(15, 30)))
    )
    frame = frame[frame.close_available <= timestamp(as_of)].sort_values("date")
    before = frame[frame.close_available <= available]
    after = frame[frame.close_available > available].head(horizon)
    if before.empty or after.empty:
        return {"status": "UNAVAILABLE", "note": "Missing point-in-time pre/post event candles"}
    anchor = float(before.close.iloc[-1])
    first = after.iloc[0]
    return dict(
        status="HISTORICAL_OUTCOME",
        pre_event_close=anchor,
        gap_pct=(float(first.open) / anchor - 1) * 100,
        close_reaction_pct=(float(first.close) / anchor - 1) * 100,
        forward_returns=[
            dict(
                session=str(r.date.date()),
                return_pct=(float(r.close) / anchor - 1) * 100,
                available_at=r.close_available.isoformat(),
            )
            for r in after.itertuples()
        ],
        note="Descriptive realized outcome; never fed backward into pre-event signals",
    )


def parse_xbrl(
    content, symbol, published_at, source_url, basis="CONSOLIDATED", now=None, origin_verified=False
):
    """Conservative standard XML XBRL facts; unsupported inline/PDF formats require structured import."""
    if len(content) > 8_000_000 or b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
        raise InputError("Unsupported or unsafe XBRL document")
    try:
        root = ET.fromstring(content)
        inline = any(str(n.tag).rsplit("}", 1)[-1].lower() == "nonfraction" for n in root.iter())
        if inline:
            return parse_inline_xbrl(content, symbol, published_at, source_url, basis, now, origin_verified)
    except ET.ParseError:
        return parse_inline_xbrl(content, symbol, published_at, source_url, basis, now, origin_verified)
    contexts = {}
    units = {}
    records = {}

    def local(tag):
        return tag.rsplit("}", 1)[-1].lower()

    for node in root.iter():
        if local(node.tag) == "context":
            vals = {local(n.tag): (n.text or "").strip() for n in node.iter()}
            if vals.get("startdate") and vals.get("enddate"):
                days = (pd.Timestamp(vals["enddate"]) - pd.Timestamp(vals["startdate"])).days
                if 60 <= days <= 110 and "explicitmember" not in vals:
                    contexts[node.attrib.get("id")] = vals["enddate"]
        if local(node.tag) == "unit":
            units[node.attrib.get("id")] = " ".join(
                n.text or "" for n in node.iter() if local(n.tag) == "measure"
            )
    names = {
        "revenuefromoperations": "revenue",
        "revenuefromoperationsgross": "revenue",
        "profitlossforperiod": "net_profit",
        "profitloss": "net_profit",
        "basicearningslosspershare": "eps",
        "basicearningspershare": "eps",
    }
    for node in root.iter():
        name = local(node.tag)
        ctx = node.attrib.get("contextRef")
        unit = units.get(node.attrib.get("unitRef"), "")
        if name not in names or ctx not in contexts or "INR" not in unit.upper():
            continue
        if any(
            local(n.tag) == "explicitmember"
            for n in root.iter()
            if local(n.tag) == "context" and n.attrib.get("id") == ctx
        ):
            continue
        try:
            value = float((node.text or "").replace(",", "")) * 10 ** int(node.attrib.get("scale", 0))
        except ValueError:
            continue
        item = records.setdefault(
            contexts[ctx],
            dict(
                symbol=symbol,
                period_end=contexts[ctx],
                published_at=published_at,
                source_url=source_url,
                currency="INR",
                basis=basis,
            ),
        )
        metric = names[name]
        if metric in item and item[metric] != value:
            raise InputError("Conflicting XBRL facts; review basis and use structured import")
        item[metric] = value
    if not records:
        raise InputError(
            "No unambiguous quarterly INR facts; do not infer financial figures from PDF headlines"
        )
    return [
        normalize_financial(
            {**r, "verification_method": "OFFICIAL_HTTP_XBRL" if origin_verified else "USER_SUPPLIED_XML"},
            now,
        )
        for r in records.values()
    ]


def fetch_official_earnings(symbols, now=None, session=None, store=None, max_documents=20):
    """Official metadata + unambiguous XML facts; never invent numbers from unparseable filings."""
    from datetime import timedelta

    from contracts import safe_error
    from sources import public_session

    current = timestamp(now).tz_convert(IST)
    client = session or public_session()
    store = store or EarningsStore()
    url = "https://www.nseindia.com/api/corporates-financial-results"
    response = client.get(
        url,
        params={
            "index": "equities",
            "period": "Quarterly",
            "from_date": (current - timedelta(days=500)).strftime("%d-%m-%Y"),
            "to_date": current.strftime("%d-%m-%Y"),
        },
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.nseindia.com/"},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    rows = payload if isinstance(payload, list) else payload.get("data", [])
    if not isinstance(rows, list):
        raise InputError("Financial-results metadata schema unavailable")
    wanted = set(symbols)
    imported = []
    failures = []
    metadata = []
    for row in rows:
        symbol = str(row.get("symbol") or row.get("sm_symbol") or "").upper()
        if symbol not in wanted:
            continue
        metadata.append(row)
        link = next(
            (row[k] for k in ("xbrl", "xbrlLink", "xbrl_link", "xbrlFile", "xbrlAttachment") if row.get(k)),
            None,
        )
        pub = (
            row.get("published_at")
            or row.get("broadcastDateTime")
            or row.get("filingDate")
            or row.get("an_dt")
        )
        if not link or not pub or not official_url(link):
            failures.append(
                {
                    "symbol": symbol,
                    "reason": "No dated official structured XBRL link; numerical results unavailable",
                }
            )
            continue
        if len(imported) >= max_documents:
            break
        try:
            result = client.get(link, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            result.raise_for_status()
            raw_basis = str(
                row.get("basis") or row.get("consolidated") or row.get("consolidatedOrNonConsolidated") or ""
            ).upper()
            basis = (
                "CONSOLIDATED"
                if raw_basis in ("C", "CONSOLIDATED", "YES", "TRUE")
                else "STANDALONE"
                if raw_basis in ("S", "STANDALONE", "NO", "FALSE")
                else None
            )
            if basis is None:
                raise InputError("Financial statement basis unknown; no default assumed")
            parsed = parse_xbrl(result.content, symbol, pub, link, basis, current, origin_verified=True)
            store.import_actuals(parsed, current)
            imported.extend(parsed)
        except Exception as exc:
            failures.append({"symbol": symbol, "reason": safe_error(exc)})
    return imported, dict(
        status="COMPLETE" if imported and not failures else "PARTIAL" if imported else "UNAVAILABLE",
        metadata_rows=len(metadata),
        imported_records=len(imported),
        failures=failures,
        source=url,
        retrieved_at_utc=current.tz_convert("UTC").isoformat(),
        note="PDF/inline or unknown-taxonomy/basis results require the structured financial import; analyst consensus is not fabricated.",
    )


def post_results_from_intraday(actual, comparison, estimates, candles, now=None):
    current = timestamp(now)
    published = required_timestamp(actual["published_at"])
    if not 0 <= (current - published).total_seconds() <= 3 * 86400:
        return {"status": "NO_RECENT_RESULTS_SIGNAL"}
    frame = pd.DataFrame(candles).copy()
    frame["date"] = frame.date.map(required_timestamp)
    frame["available_at"] = frame.date + pd.Timedelta(minutes=5)
    frame = frame[frame.available_at <= current].sort_values("date")
    before = frame[frame.available_at <= published]
    after = frame[frame.date >= published]
    if before.empty or after.empty:
        return {"status": "INSUFFICIENT_POST_RESULTS_PRICE_DATA"}
    surprise = earnings_surprise(actual, estimates)
    basis = "SURPRISE_VS_DATED_ESTIMATE"
    values = [
        surprise.get(k)
        for k in ("eps_surprise_pct", "net_profit_surprise_pct", "revenue_surprise_pct")
        if surprise.get(k) is not None
    ]
    if not values:
        basis = "OFFICIAL_YOY_GROWTH — not an earnings surprise"
        values = [comparison.get("yoy_revenue_growth_pct"), comparison.get("yoy_net_profit_growth_pct")]
        if any(v is None for v in values):
            return {"status": "FUNDAMENTAL_COMPARISON_UNAVAILABLE", "price_data_available": True}
    fundamental = (
        "POSITIVE"
        if all(v >= 0 for v in values) and any(v > 0 for v in values)
        else "NEGATIVE"
        if all(v <= 0 for v in values) and any(v < 0 for v in values)
        else "MIXED"
    )
    anchor = float(before.close.iloc[-1])
    last = after.iloc[-1]
    reaction = (float(last.close) / anchor - 1) * 100
    direction = "BULLISH" if reaction > 0 else "BEARISH" if reaction < 0 else "NEUTRAL"
    return dict(
        status="OBSERVED_POST_RESULTS_REACTION",
        symbol=actual["symbol"],
        fundamental_assessment=fundamental,
        fundamental_basis=basis,
        scenario=reaction_scenario(fundamental, reaction),
        direction=direction,
        price_change_pct=reaction,
        release_gap_pct=(float(after.open.iloc[0]) / anchor - 1) * 100,
        source_verified=actual.get("source_verified") is True,
        price_confirmed=direction != "NEUTRAL" and fundamental in ("POSITIVE", "NEGATIVE"),
        available_at=last.available_at.tz_convert("UTC").isoformat(),
        published_at=actual["published_at"],
        source_url=actual["source_url"],
        note="Observed response after release; no directional assumption from good/bad headline results.",
    )


def parse_inline_xbrl(
    content, symbol, published_at, source_url, basis="CONSOLIDATED", now=None, origin_verified=False
):
    from html.parser import HTMLParser

    class Facts(HTMLParser):
        def __init__(self):
            super().__init__()
            self.contexts = {}
            self.units = {}
            self.facts = []
            self.context = None
            self.unit = None
            self.fact = None
            self.text_tag = None
            self.skip = 0

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            local = tag.split(":")[-1].lower()
            if local == "context":
                self.context = {"id": a.get("id"), "members": []}
            elif local == "unit":
                self.unit = {"id": a.get("id"), "measures": []}
            elif local == "nonfraction":
                self.fact = {**a, "text": ""}
            elif local == "exclude":
                self.skip += 1
            if local in ("startdate", "enddate", "explicitmember", "measure"):
                self.text_tag = local

        def handle_data(self, text):
            if self.context is not None and self.text_tag in ("startdate", "enddate"):
                self.context[self.text_tag] = self.context.get(self.text_tag, "") + text.strip()
            elif self.context is not None and self.text_tag == "explicitmember":
                self.context["members"].append(text.strip())
            if self.unit is not None and self.text_tag == "measure":
                self.unit["measures"].append(text.strip())
            if self.fact is not None and not self.skip:
                self.fact["text"] += text

        def handle_endtag(self, tag):
            local = tag.split(":")[-1].lower()
            if local == "context" and self.context is not None:
                self.contexts[self.context["id"]] = self.context
                self.context = None
            elif local == "unit" and self.unit is not None:
                self.units[self.unit["id"]] = " ".join(self.unit["measures"])
                self.unit = None
            elif local == "nonfraction" and self.fact is not None:
                self.facts.append(self.fact)
                self.fact = None
            elif local == "exclude":
                self.skip = max(0, self.skip - 1)
            if local == self.text_tag:
                self.text_tag = None

    parser = Facts()
    parser.feed(content.decode("utf-8-sig") if isinstance(content, bytes) else str(content))
    records = {}
    names = {
        "revenuefromoperations": "revenue",
        "revenuefromoperationsgross": "revenue",
        "profitlossforperiod": "net_profit",
        "profitloss": "net_profit",
        "basicearningslosspershare": "eps",
        "basicearningspershare": "eps",
    }
    for fact in parser.facts:
        key = fact.get("name", "").split(":")[-1].lower()
        ctx = parser.contexts.get(fact.get("contextref"))
        unit = parser.units.get(fact.get("unitref"), "")
        if key not in names or not ctx or "INR" not in unit.upper() or fact.get("nil", "").lower() == "true":
            continue
        if not ctx.get("startdate") or not ctx.get("enddate"):
            continue
        try:
            days = (pd.Timestamp(ctx["enddate"]) - pd.Timestamp(ctx["startdate"])).days
        except ValueError:
            continue
        if not 60 <= days <= 110:
            continue
        members = [m.lower() for m in ctx["members"] if m]
        if members and not all(
            (
                "consolidatedmember" in m
                if basis == "CONSOLIDATED"
                else "standalonemember" in m or "standalonemember" in m.replace("_", "")
            )
            for m in members
        ):
            continue
        raw = fact["text"].replace(",", "").replace(" ", "").replace("\n", "").strip()
        negative = raw.startswith("(") and raw.endswith(")")
        raw = raw.strip("()")
        try:
            value = (
                float(raw)
                * 10 ** int(fact.get("scale", "0"))
                * (-1 if fact.get("sign") == "-" or negative else 1)
            )
        except (ValueError, OverflowError):
            continue
        row = records.setdefault(
            ctx["enddate"],
            dict(
                symbol=symbol,
                period_end=ctx["enddate"],
                published_at=published_at,
                source_url=source_url,
                currency="INR",
                basis=basis,
                verification_method="OFFICIAL_HTTP_XBRL" if origin_verified else "USER_SUPPLIED_XML",
            ),
        )
        metric = names[key]
        if metric in row and row[metric] != value:
            raise InputError("Conflicting inline financial facts; review statement basis")
        row[metric] = value
    if not records:
        raise InputError(
            "No unambiguous quarterly INR XML/inline facts; structured import or original-document review required"
        )
    return [normalize_financial(r, now) for r in records.values()]
