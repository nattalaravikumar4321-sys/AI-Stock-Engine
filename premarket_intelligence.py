"""Durable progress and evidence from a single scheduled pre-market workflow."""
import json
import os
from pathlib import Path
from datetime import timedelta
from uuid import uuid4

from contracts import IST, timestamp


STAGES = {
    "scan": "F&O universe and five-session technical scan",
    "indices": "Indian indices and sector rotation",
    "filings": "Company announcements and disclosures",
    "world": "Global markets, FX, commodities and sentiment",
    "events": "Corporate calendar",
    "earnings": "Results and earnings research",
    "plan": "Stocks selected for deeper checks",
    "contracts": "Futures positioning and preliminary option contracts",
    "rank": "Preliminary stock-option watchlist",
}
LIVE = "Live breadth, intraday charts, option liquidity, IV and Greeks"

CONTROL_GROUPS = [
    ("Global market intelligence", [
        ("Global indices, FX and commodities", "world"),
        ("Overnight macro and geopolitical context", "world"),
    ]),
    ("Indian market intelligence", [
        ("Previous-session indices and India VIX", "indices"),
        ("Sector strength and rotation", "indices"),
        ("NSE pre-open data validation", "auction"),
    ]),
    ("News and stock intelligence", [
        ("NSE company announcements", "filings"),
        ("Upcoming corporate events", "events"),
        ("Company results and earnings", "earnings"),
        ("NSE F&O universe and five-session scan", "scan"),
    ]),
    ("Strategy and execution intelligence", [
        ("Deep-check candidate plan", "plan"),
        ("Futures and preliminary option contracts", "contracts"),
        ("Top Three ranking", "rank"),
        ("Live chart and option validation", "live"),
    ]),
]


def morning_control_model(run, live_available=False):
    """Build a UI model only from durable workflow state; no invented progress."""
    stages = run.get("stages", {})

    def stage_status(key):
        if key == "live":
            return "Completed" if live_available else "Awaiting market"
        if key == "auction":
            world = stages.get("world", {})
            item = next(
                (row for row in world.get("items", []) if row.get("title") == "NSE pre-open auction"),
                None,
            )
            return (item or {}).get("status") or "Awaiting session"
        return stages.get(key, {}).get("status", "Pending")

    groups = []
    tasks = []
    for title, definitions in CONTROL_GROUPS:
        rows = [{"label": label, "status": stage_status(key)} for label, key in definitions]
        groups.append({"title": title, "tasks": rows})
        tasks.extend(rows)
    completed = sum(row["status"] == "Completed" for row in tasks)
    scan_items = stages.get("scan", {}).get("items", [])
    scan_row = scan_items[0].get("rows", [{}])[0] if scan_items and scan_items[0].get("rows") else {}
    strategy_checks = [
        row for row in scan_items
        if row.get("title") != "Eligible stock universe"
    ]
    return {
        "groups": groups,
        "completed": completed,
        "total": len(tasks),
        "progress": completed / len(tasks) if tasks else 0,
        "stocks_scanned": scan_row.get("scanned"),
        "eligible_stocks": scan_row.get("eligible"),
        "strategy_checks_completed": sum(row.get("status") == "Completed" for row in strategy_checks),
        "strategy_checks_total": len(strategy_checks),
        "potential_opportunities": len(run.get("shortlist", [])) if "shortlist" in run else None,
        "final_shortlist_status": "Ready" if run.get("shortlist") else stages.get("rank", {}).get("status", "Pending"),
    }


def render_morning_control(st, run, live_available=False):
    model = morning_control_model(run, live_available)
    st.subheader("Morning intelligence control centre")
    st.caption("Live workflow status from this PC · no illustrative or estimated completion values")
    st.progress(
        model["progress"],
        text=f"{model['completed']} of {model['total']} workflow checks completed · {model['progress']:.0%}",
    )
    for group in model["groups"]:
        st.markdown("**" + group["title"] + "**")
        for task in group["tasks"]:
            status = task["status"]
            icon = "✅" if status == "Completed" else "🟠" if status == "In progress" else "◷"
            left, right = st.columns([4, 1])
            left.write(icon + " " + task["label"])
            right.caption(status)
        st.divider()
    a, b, c, d = st.columns(4)
    scanned = model["stocks_scanned"]
    eligible = model["eligible_stocks"]
    a.metric("Stocks scanned", "—" if scanned is None else f"{scanned} / {eligible or '?'}")
    b.metric(
        "Strategy checks",
        f"{model['strategy_checks_completed']} / {model['strategy_checks_total']}",
    )
    c.metric("Preliminary opportunities", model["potential_opportunities"] if model["potential_opportunities"] is not None else "—")
    d.metric("Final shortlist", model["final_shortlist_status"])


def compact(rows, fields):
    return [{k: row[k] for k in fields if row.get(k) is not None} for row in rows if isinstance(row, dict)]


def evidence(stage, s):
    items = []

    def add(title, rows, source, influence, meta=None, complete=True):
        meta = meta or {}
        status = str(meta.get("status", "")).upper()
        bad = any(x in status for x in ("UNAVAILABLE", "STALE", "FAILED", "PARTIAL", "BLOCKED"))
        if rows and complete and not bad:
            result = "Completed"
        else:
            result = "Failed" if status == "FAILED" else "Data unavailable"
        items.append(dict(title=title, status=result, rows=rows, source=meta.get("source") or source,
                          note=meta.get("missing_reason") or meta.get("note") or influence,
                          influence=influence, retrieved=meta.get("retrieved_at_utc"), failures=meta.get("failures") or []))

    if stage == "scan":
        m = s.get("scan_metadata", {})
        a = s.get("analyses", [])
        add("Eligible stock universe", [dict(eligible=m.get("eligible_count"), scanned=m.get("scanned"), failed=m.get("failed"))] if m else [],
            "Zerodha instrument master", "Defines the universe searched.", complete=bool(a) and len(a)==m.get("eligible_count") and not m.get("failed"))
        for title, fields in [("Five-session momentum and volume", ["return5_pct","relative_volume5","volume_spike_sessions5"]),
                              ("Support, resistance, breakout and reversal", ["lowest5","highest5","breakout5","breakdown5","reversal_candidate"]),
                              ("Trend indicators and participation proxies", ["ema20","ema50","rsi14","adx14","participation_proxy"])]:
            rows=compact([r for r in a if r.get("weekly_ready") and any(r.get(k) is not None for k in fields)], ["symbol","weekly_as_of",*fields])
            add(title,rows,"Zerodha completed daily candles","Inputs to momentum, participation and price-structure scores.",complete=len(rows)==len(a))
    elif stage == "indices":
        for name in ("NIFTY 50","NIFTY BANK","SENSEX","INDIA VIX"):
            add(name,[r for r in s.get("market_rows",[]) if r.get("index")==name and r.get("close") is not None],"Zerodha completed daily candles","Index direction and volatility provide context.")
        add("Sector strength and rotation",s.get("sectors_rows",[]),"Zerodha sector indices","Relative strength supports or challenges the stock direction.",s.get("sectors_meta"))
    elif stage == "world":
        health=s.get("environment_health",{})
        rows=s.get("global_rows",[])
        for title, tickers in (("US equity indices",["^DJI","^IXIC","^GSPC"]),("Asia",["^N225","^HSI","000001.SS"]),
                               ("Europe",["^FTSE","^GDAXI"]),("Crude oil, gold and USD/INR",["CL=F","GC=F","INR=X"])):
            found=[r for r in rows if r.get("ticker") in tickers and r.get("status")=="OK" and r.get("change_pct") is not None and "STALE" not in str(r.get("freshness","")).upper()]
            add(title,found,"Yahoo Finance daily observations","Prior closes provide global context.",complete=len(found)==len(tickers))
        items.append(dict(title="NSE pre-open auction", rows=s.get("auction_rows",[]),source="NSE pre-open market",
                          status=s.get("auction_status","Awaiting market opening"), note=s.get("auction_error"),
                          influence="Indicative gap versus previous close for eligible shares with a dated auction price."))
        gift=s.get("gift") or {}
        add("GIFT Nifty", [gift] if gift.get("price") and gift.get("session_date")==s.get("scan_session") and health.get("gift",{}).get("status") not in ("UNAVAILABLE","STALE") else [],
            "GIFT Nifty public feed","Reported move informs provisional opening bias.",health.get("gift"))
        add("Global sentiment",[health["global"]["global_sentiment"]] if health.get("global",{}).get("global_sentiment",{}).get("score") is not None else [],
            "Global equity index closes","Context for the preliminary outlook.")
        for title,key,meta in [("Economic and geopolitical headlines","macro_news_rows",health.get("macro_news")),("Economic events","macro_rows",health.get("macro")),
                               ("Government releases","official_release_rows",s.get("official_release_health")),("FII and DII flows","flows",s.get("flows_meta"))]:
            add(title,s.get(key,[]),"Published public sources","Context and event risk; inspect the source date.",meta)
    elif stage=="filings":
        filings=s.get("filings",[])
        for title,terms in [("Orders and acquisitions",("order win","order received","acquisition","awarded")),("Disclosed institutional activity",("institutional","shareholding","bulk deal","block deal"))]:
            matching=[r for r in filings if any(t in (str(r.get("subject",""))+" "+str(r.get("category",""))).lower() for t in terms)]
            add(title,matching,"NSE official company announcements","Disclosure context; a headline alone does not confirm a trade.",s.get("health",{}).get("filings"))
        directional=[r for r in filings if isinstance(r.get("directional_score"),(int,float)) and r["directional_score"]!=0]
        add("Positive and negative company catalysts",directional,"Classified NSE company announcements","Uses the saved directional assessment when present.",s.get("health",{}).get("filings"))
        add("Filings, order wins, acquisitions and disclosures",s.get("filings",[]),"NSE official filings","Review headlines for company-specific catalysts and risks.",s.get("health",{}).get("filings"))
    elif stage=="events":
        add("Upcoming events",s.get("event_calendar",{}).get("next30",[]),"Official corporate calendar","Dated events can block an entry.",s.get("event_health"))
    elif stage=="earnings":
        rows=[{"symbol":sym,**v["actual"]} for sym,v in s.get("earnings",{}).items() if isinstance(v.get("actual"),dict) and v["actual"]]
        add("Reported company results",rows,"Company results and official filings","Results can support a catalyst or raise event risk.",s.get("earnings_health"))
    elif stage=="plan":
        add("Selected research universe",[{"symbol":x} for x in s.get("collection_plan",{}).get("symbols",[])],"Ranked discovery and rotation","Prioritizes stocks for chart and derivative checks.")
    elif stage=="contracts":
        for title, key in [("Same-contract futures OI and buildup","futures"),("Preliminary CALL/PUT strikes and expiries","preliminary_contracts")]:
            rows=[]
            for symbol in s.get("collection_plan",{}).get("symbols",[]):
                v=s.get(key,{}).get(symbol)
                h=s.get("derivative_health",{}).get(symbol+(":future" if key=="futures" else ":option"),{})
                if v and h and h.get("status") not in ("UNAVAILABLE","STALE"):
                    rows.extend({"stock":symbol,**r} for r in (v if isinstance(v,list) else [v]))
            add(title,rows,"Zerodha NFO master and futures history","Contracts are provisional until live books pass liquidity checks.")
        history=s.get("previous_option_books",[])
        for side in ("CE","PE"):
            chosen=[r for r in history if r.get("option_type")==side and r.get("oi") is not None]
            add("Previous session "+side+" activity and open interest",
                compact(chosen,["underlying","tradingsymbol","strike","expiry","volume","oi","quote_timestamp"]),
                "Locally captured Zerodha option books","Last observed contract OI and volume from the previous session.")
        for title,required,fields in [("Previous option liquidity",["bid","ask"],["bid","ask","bid_qty","ask_qty","spread_pct"]),
                                      ("Previous implied volatility and Greeks",["iv_pct","delta"],["iv_pct","delta","gamma","theta_per_day","vega_per_1pct"])]:
            add(title,compact([r for r in history if all(r.get(k) is not None for k in required)],["underlying","tradingsymbol","quote_timestamp",*fields]),
                "Locally captured Zerodha option books","Historical research context. A fresh executable quote is required after open.")
    return items


class Run:
    def __init__(self, directory, now, calendar=None):
        self.previous_session = str(calendar.previous_session(now.date())) if calendar else None
        self.path=Path(directory)/"premarket"/(now.date().isoformat()+".json")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        attempt=1
        if self.path.exists():
            previous=json.loads(self.path.read_text(encoding="utf8"))
            attempt+=previous.get("attempt",0)
            archive=self.path.parent/"attempts"
            archive.mkdir(exist_ok=True)
            (archive/(self.path.stem+"-"+str(attempt-1)+".json")).write_text(json.dumps(previous),encoding="utf8")
        self.data=dict(session=str(now.date()), started=now.isoformat(), attempt=attempt,
                       stages={k:{"status":"Pending","items":[]} for k in STAGES})
        self.active=None
        self.save()

    def save(self):
        tmp=self.path.with_suffix("."+uuid4().hex+".tmp")
        tmp.write_text(json.dumps(self.data,default=str,allow_nan=False),encoding="utf8")
        os.replace(tmp,self.path)

    def begin(self,key):
        self.active=key
        self.data["stages"][key]["status"]="In progress"
        self.save()

    def finish(self,key,state,ranked=None):
        items=evidence(key,state)
        # Check dates on individual records; a successful fetch can return an old close.
        if self.previous_session and key in ("scan","indices","contracts","world"):
            for item in items:
                for row in item["rows"]:
                    if key in ("scan","indices") or item["title"] in ("FII and DII flows","Same-contract futures OI and buildup"):
                        day=row.get("latest_date") or row.get("weekly_as_of") or row.get("as_of")
                        if day and str(day)[:10] != self.previous_session:
                            item.update(status="Data unavailable",note="Includes observations outside the previous NSE trading session. See the reported dates.")
                            break
        if key=="rank":
            rows=json.loads(ranked.head(3).to_json(orient="records"))
            items=[dict(title="Ranked candidates",status="Completed" if rows else "Data unavailable",rows=rows,source="Seven-factor research ranking",influence="Provisional until live confirmation.")]
            self.data["shortlist"]=rows
        if key=="world":
            self.data["outlook"]=state.get("regime",{})
        status="Completed" if items and all(i["status"]=="Completed" for i in items) else "Data unavailable"
        self.data["stages"][key]=dict(status=status,items=items,checked=timestamp().tz_convert(IST).isoformat())
        self.active=None
        self.save()

    def fail(self,reason):
        if self.active:
            self.data["stages"][self.active]["status"]="Failed"
        self.data["failure"]=reason
        self.save()


def render_premarket(st, directory, now):
    from user_ui import data_table, time_text, value_text, money

    st.header("Pre-market intelligence")
    st.caption("Scheduled live-source research · All times in India. Daily closes and pre-open observations keep their source timestamps.")
    folder = Path(directory) / "premarket"
    days = sorted((p.stem for p in folder.glob("????-??-??.json")), reverse=True)
    today = str(now.date())
    selected = st.selectbox("Session (IST)", list(dict.fromkeys([today, *days])))
    @st.fragment(run_every="10s")
    def panel():
        path = folder / (selected + ".json")
        if not path.exists():
            st.info("Pending · No scheduled research run recorded for this date. Morning collection starts at 07:50 IST on regular NSE trading days when automation and local data access are available.")
            if days:
                st.caption("Choose an earlier session to inspect its saved findings.")
            return
        try:
            run = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            st.warning("The saved run could not be read. The dashboard will check again.")
            return
        live_file = Path(directory) / "premarket_live" / (selected+".json")
        live = json.loads(live_file.read_text(encoding="utf8")) if live_file.exists() else {}
        render_morning_control(st, run, bool(live))
        stages = run["stages"]
        checks = []
        for key, stage in stages.items():
            if stage["items"]:
                checks.extend(stage["items"])
            elif key != "rank":
                checks.extend(dict(item,status=stage["status"]) for item in evidence(key,{}))
            else:
                checks.append(dict(title=STAGES[key],status=stage["status"]))
        done = sum(c["status"]=="Completed" for c in checks)
        st.progress(done/len(checks),text=f"{done} of {len(checks)} morning checks complete · {done/len(checks):.0%}")
        ranked = run.get("shortlist",[])
        scan = stages["scan"]["items"]
        scan_info = scan[0]["rows"][0] if scan and scan[0]["rows"] else {}
        col1,col2,col3 = st.columns(3)
        col1.metric("Stocks scanned", scan_info.get("scanned") if scan_info.get("scanned") is not None else "—")
        if run.get("scan_progress") and stages["scan"]["status"]=="In progress":
            progress=run["scan_progress"]
            st.caption(f"Scanning {progress['checked']} of {progress['universe']} stocks · {progress['failed']} failed")
        col2.metric("Preliminary candidates", len(ranked) if "shortlist" in run else "—")
        col3.metric("Collection attempt",run["attempt"])
        retrieved=max((timestamp(c["retrieved"]).tz_convert(IST).isoformat() for c in checks if c.get("retrieved") and c["status"]=="Completed"),default=None)
        if retrieved:
            st.caption("Latest recorded source refresh · "+time_text(retrieved))
        refresh=max((v["checked"] for v in stages.values() if v.get("checked") and any(i["status"]=="Completed" for i in v["items"])),default=None)
        st.caption(f"Started {time_text(run['started'])} · Finished {time_text(run.get('finished'))} · Latest successful check {time_text(refresh)}")
        if run.get("retry_needed") and run.get("attempt")==1:
            st.caption("Incomplete core data · One additional collection pass is eligible after 60 seconds until 09:05 IST.")
        if run.get("failure"):
            st.warning(run["failure"] + " · Failed scheduled jobs can retry after 60 seconds while their window is open.")
        elif any(v["status"]=="In progress" for v in stages.values()):
            st.caption("In progress reflects the last recorded backend step.")
        outlook=run.get("outlook",{})
        if outlook:
            st.subheader("Market outlook")
            st.write(f"Market regime · {value_text(outlook.get('regime'))}   |   Opening bias · {value_text(outlook.get('opening_bias'))}")
            for line in (outlook.get("evidence") or []) + (outlook.get("limitations") or []):
                st.write("• " + str(line))
            sectors=next((i["rows"] for i in stages["indices"]["items"] if i["title"]=="Sector strength and rotation" and i["status"]=="Completed"),[])
            sectors=sorted((r for r in sectors if isinstance(r.get("relative_strength_score"),(int,float))),key=lambda r:r["relative_strength_score"])
            if len(sectors)>1:
                st.write(f"Strongest sector · {sectors[-1]['sector']}   |   Weakest sector · {sectors[0]['sector']}")
            regime=outlook.get("regime")
            strategy={"BULLISH":"Review confirmed upside breakouts and bullish retests.",
                      "BEARISH":"Review confirmed breakdowns and bearish momentum.",
                      "SIDEWAYS":"Watch range boundaries and wait for a confirmed move.",
                      "HIGH_VOLATILITY":"Review spread, invalidation distance and liquidity before any entry."}
            st.write("Strategy context · "+strategy.get(regime,"Wait for market and sector confirmation."))
            for stage_key in ("events","filings","world"):
                item=next((i for i in stages[stage_key]["items"] if i["status"]=="Completed" and i["title"] in ("Upcoming events","Filings, order wins, acquisitions and disclosures","Economic and geopolitical headlines")),None)
                if item:
                    data_table(st,item["rows"][:3],title=item["title"])
        if ranked:
            st.subheader("Preliminary stock-option watchlist")
            for rank,r in enumerate(ranked,1):
                with st.expander(f"{rank}. {r['symbol']} · {r.get('option_bias','Awaiting direction')} · {r.get('score','—')}/100"):
                    st.write(f"Setup · {value_text(r.get('setup_type'))}   |   Direction · {value_text(r.get('direction'))}")
                    st.caption("The evidence score measures support for the setup. Stock levels are conditional research references.")
                    data_table(st,[{"Entry trigger":money(r.get("confirmation_trigger")), "Invalidation":money(r.get("invalidation")), "2R reference":money(r.get("target_zone_reference"))}])
                    data_table(st,[{"Factor":k.replace("_"," ").title(),"Score contribution":v} for k,v in (r.get("score_breakdown") or {}).items()])
                    st.write(r.get("wait_reasons") or "Review live entry confirmation.")
                    st.caption(r.get("event_risk") or "Event risk unverified.")
        st.subheader("Analysis checklist")
        if run.get("option_history_issue"):
            st.warning("Previous-session option archive · "+run["option_history_issue"])
        for c in checks:
            mark="✓ " if c["status"]=="Completed" else ""
            with st.expander(f"{mark}{c['title']} · {c['status']}"):
                if c.get("source"):
                    st.caption(c["source"]+" · "+c.get("influence",""))
                if c.get("retrieved"):
                    st.caption("Source last retrieved "+time_text(c["retrieved"]))
                if c.get("note") and c.get("note")!=c.get("influence"):
                    st.write(c["note"])
                if c.get("failures"):
                    st.write(value_text(c["failures"]))
                if c.get("rows"):
                    data_table(st,c["rows"])
                elif c["status"]=="Data unavailable":
                    st.write("No complete usable evidence was returned. Check the next scheduled refresh.")
                else:
                    st.write(c["status"])
        live_status = "After-open observations" if live else ("Awaiting market opening" if selected==today and now.strftime("%H:%M")<"09:15" else "Data unavailable")
        with st.expander(LIVE+" · "+live_status):
            if live:
                st.caption("Last after-open workflow "+time_text(live["checked"]))
                data_table(st,[live["breadth"]],title="Breadth in the eligible universe")
                data_table(st,live["candidates"],title="Chart and option checks")
            else:
                st.write("No completed after-open confirmation has been recorded here for this session.")
    panel()


def auction_observations(now, symbols, session=None):
    """Keep only timestamped current NSE pre-open observations for eligible stocks."""
    from datetime import time
    from math import isfinite
    from contracts import required_timestamp
    from sources import public_session
    url = "https://www.nseindia.com/api/market-data-pre-open?key=ALL"
    http = session or public_session()
    try:
        response = http.get(url, headers={"User-Agent":"Mozilla/5.0","Accept":"application/json"}, timeout=8)
        response.raise_for_status()
        data = response.json()["data"]
        rows = []
        for record in data:
            meta = record.get("metadata",{})
            book = record.get("detail",{}).get("preOpenMarket",{})
            if meta.get("symbol") not in symbols or not book.get("lastUpdateTime"):
                continue
            observed = required_timestamp(book["lastUpdateTime"]).tz_convert(IST)
            if observed.date()!=now.date() or observed>now or not time(9)<=observed.time()<time(9,15):
                continue
            try:
                price, prior = float(book.get("IEP")), float(book.get("prevClose"))
            except (TypeError, ValueError):
                continue
            if min(price,prior)>0 and isfinite(price) and isfinite(prior):
                rows.append({"symbol":meta["symbol"],"observed_at":observed.isoformat(),"indicative_price":price,
                             "previous_close":prior,"indicative_gap_pct":round(100*(price/prior-1),2)})
        return rows
    finally:
        if session is None:
            http.close()


def save_confirmation(directory, now, state, ranked):
    """Display observed after-open findings apart from the immutable morning report."""
    path=Path(directory)/"premarket_live"/(now.date().isoformat()+".json")
    path.parent.mkdir(exist_ok=True,parents=True)
    rows=json.loads(ranked.head(3).to_json(orient="records"))
    data={"checked":now.isoformat(),"breadth":state.get("breadth",{}),"candidates":[]}
    for r in rows:
        option=r.get("option_evidence") or {}
        data["candidates"].append({"symbol":r["symbol"],"decision":r.get("decision"),"direction":r.get("direction"),
            "contract":option.get("tradingsymbol"),"quote_timestamp":option.get("quote_timestamp"),
            "bid":option.get("bid"),"ask":option.get("ask"),"IV (%)":option.get("iv_pct"),"delta":option.get("delta"),
            "chart_checked":state.get("health",{}).get("intraday:"+r["symbol"],{}).get("observed_at"),
            "reasons":r.get("wait_reasons")})
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,default=str,allow_nan=False),encoding="utf8")
    os.replace(tmp,path)


def previous_option_books(path, day, symbols):
    import sqlite3
    from contracts import required_timestamp
    if not path.is_file() or not symbols:
        return []
    start=timestamp(day).tz_convert("UTC")
    end=start + timedelta(days=1)
    books=[]
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as connection:
        # 'at' is normalized to UTC when OptionHistory saves a quote.
        cursor=connection.execute(
            "SELECT q.payload FROM quotes q JOIN (SELECT contract,MAX(at) at FROM quotes WHERE at>=? AND at<? GROUP BY contract) latest USING(contract,at)",
            (start.isoformat(),end.isoformat()))
        for payload, in cursor:
            row=json.loads(payload)
            if row.get("underlying") in symbols and required_timestamp(row.get("quote_timestamp")).tz_convert(IST).date()==day:
                books.append(row)
    return books


def retry_due(directory, now):
    path=Path(directory)/"premarket"/(now.date().isoformat()+".json")
    if not path.is_file() or not "07:50" <= now.strftime("%H:%M") < "09:05":
        return False
    try:
        run=json.loads(path.read_text(encoding="utf8"))
        return bool(run.get("finished") and run.get("retry_needed") and run.get("attempt")==1
                    and (now-timestamp(run["finished"])).total_seconds()>=60)
    except (OSError, ValueError, KeyError):
        return False
