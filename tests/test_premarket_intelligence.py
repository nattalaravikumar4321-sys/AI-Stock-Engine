import json
from datetime import date
from unittest.mock import Mock

from autopilot import due_jobs
from contracts import timestamp
from premarket_intelligence import Run, auction_observations, evidence
from test_autopilot import CAL


def test_research_runs_before_eight_independent_of_campaign():
    assert [k for _,k in due_jobs("2026-11-16 07:50+05:30",[],CAL)] == ["premarket"]
    assert due_jobs("2026-11-15 07:50+05:30",[],CAL)==[]


def test_durable_stages_do_not_credit_stale_or_failed_sources(tmp_path):
    now=timestamp("2026-11-16 07:50+05:30")
    log=Run(tmp_path,now,CAL)
    log.begin("indices")
    assert json.loads(log.path.read_text())["stages"]["indices"]["status"]=="In progress"
    log.finish("indices",{"market_rows":[{"index":"NIFTY 50","close":20000,"latest_date":"2026-11-12"}]})
    assert all(i["status"]=="Data unavailable" for i in log.data["stages"]["indices"]["items"])
    log.begin("world")
    log.fail("Source request failed")
    assert json.loads(log.path.read_text())["stages"]["world"]["status"]=="Failed"
    assert Run(tmp_path,now,CAL).data["attempt"]==2
    assert evidence("world",{"flows":[{"latest_net_cr":123}],"flows_meta":{"status":"UNAVAILABLE"}})[-1]["status"]=="Data unavailable"


def test_auction_filters_date_and_eligible_symbols():
    now=timestamp("2026-11-16 09:06+05:30")
    def row(symbol, at):
        return {"metadata":{"symbol":symbol},"detail":{"preOpenMarket":{"lastUpdateTime":at,"IEP":102,"prevClose":100}}}
    http=Mock()
    http.get.return_value.json.return_value={"data":[row("A","16-Nov-2026 09:05:00"),row("B","13-Nov-2026 09:05:00"),row("C","16-Nov-2026 09:05:00")]}
    rows=auction_observations(now,{"A","B"},http)
    assert len(rows)==1 and rows[0]["indicative_gap_pct"]==2


def test_recorded_view_renders_with_expanders(tmp_path):
    from streamlit.testing.v1 import AppTest
    now=timestamp("2026-11-16 08:00+05:30")
    run=Run(tmp_path,now,CAL)
    run.begin("world")
    app=AppTest.from_string(f"import streamlit as st\nfrom pathlib import Path\nfrom premarket_intelligence import render_premarket\nfrom contracts import timestamp\nrender_premarket(st,Path({str(tmp_path)!r}),timestamp({now.isoformat()!r}))").run()
    assert not app.exception
    assert any("US equity indices" in item.label for item in app.expander)


def test_previous_session_option_books_and_bounded_retry(tmp_path):
    import sqlite3
    from premarket_intelligence import previous_option_books, retry_due
    db=tmp_path/"books.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE quotes(contract TEXT,at TEXT,payload TEXT)")
        for at in ("2026-11-12T09:00:00+00:00","2026-11-13T09:00:00+00:00","2026-11-13T09:50:00+00:00"):
            row={"underlying":"TEST","quote_timestamp":at,"oi":250}
            conn.execute("INSERT INTO quotes VALUES(?,?,?)",("TESTCE",at,json.dumps(row)))
    books=previous_option_books(db,date(2026,11,13),{"TEST"})
    assert len(books)==1 and "09:50" in books[0]["quote_timestamp"]
    now=timestamp("2026-11-16 08:00+05:30")
    record=Run(tmp_path,now,CAL)
    record.data.update(finished=now.isoformat(),retry_needed=True)
    record.save()
    assert not retry_due(tmp_path,now) and retry_due(tmp_path,timestamp("2026-11-16 08:01+05:30"))
    Run(tmp_path,now,CAL)
    assert not retry_due(tmp_path,timestamp("2026-11-16 08:05+05:30"))
