from datetime import date

import pandas as pd
import pytest

from alerts import emit_local_alerts
from contracts import Calendar
from institutional_flows import fetch_institutional_flows, summarise_flows
from news_catalysts import fetch_company_news
from options_intelligence import discover_stock_options
from unified_intelligence import Weights, build_unified_shortlist

NOW = "2026-11-13 10:00+05:30"
CAL = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")


def analysis(symbol="TEST"):
    return dict(
        symbol=symbol,
        bullish_score=8,
        bearish_score=2,
        trend="UP",
        breakout20=True,
        volume_ratio=1.7,
        close=108,
        ema20=106,
        atr14=3,
        high=110,
        low=104,
        candle_date="2026-11-12",
        freshness="FRESH",
        calendar_verified=True,
        mode="LIVE_READ_ONLY",
    )


def context():
    return dict(direction="BULLISH", freshness="FRESH", timestamp_utc=NOW, complete=True, triggered=True)


def test_unified_determinism_unique_direction_score_and_fail_closed(monkeypatch):
    monkeypatch.setattr(Calendar, "load", lambda: CAL)
    rows = [analysis("ABC"), analysis("DEF"), analysis("GHI"), analysis("JKL"), analysis("ABC")]
    sectors = {r["symbol"]: context() for r in rows}
    intraday = sectors.copy()
    a, meta = build_unified_shortlist(rows, context(), sectors, [], intraday, now=NOW)
    b, _ = build_unified_shortlist(rows, context(), sectors, [], intraday, now=NOW)
    pd.testing.assert_frame_equal(a, b)
    assert len(a) == 3 and a.symbol.nunique() == 3
    assert (a.decision == "TRADE WATCH").all()
    assert all(sum(parts.values()) == 100 for parts in a.score_breakdown)
    assert (a.direction == "BULLISH").all() and (a.option_bias == "CALL").all()
    missing, _ = build_unified_shortlist(rows, now=NOW)
    assert (missing.decision == "WAIT").all() and (missing.evidence_coverage_pct < 100).all()


def test_unified_weak_extended_stale_and_missing_price():
    row = analysis()
    row.update(freshness="STALE", close=140)
    frame, _ = build_unified_shortlist(
        [row], context(), {"TEST": context()}, [], {"TEST": context()}, now=NOW
    )
    assert frame.iloc[0].decision == "WAIT" and "Extended" in frame.iloc[0].wait_reasons
    row["close"] = None
    frame, _ = build_unified_shortlist([row], now=NOW)
    assert frame.iloc[0].decision == "DATA UNAVAILABLE"
    with pytest.raises(ValueError):
        Weights(trend=50)
    with pytest.raises(ValueError):
        build_unified_shortlist([], limit=4)


def test_flow_completeness_and_public_fetch_shape(tmp_path):
    rows = [
        dict(date=str(d.date()), category="DII", net_cr=100) for d in pd.bdate_range("2026-11-02", periods=7)
    ]
    full, _ = summarise_flows(rows, CAL)
    assert full.iloc[0].net_5_sessions_cr == 500
    incomplete, _ = summarise_flows([r for i, r in enumerate(rows) if i != 4], CAL)
    assert pd.isna(incomplete.iloc[0].net_5_sessions_cr)
    unknown, _ = summarise_flows(rows, Calendar())
    assert pd.isna(unknown.iloc[0].net_5_sessions_cr)

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"date": "12-Nov-2026", "category": "DII", "netValue": 100}]

    class Session:
        def get(self, *a, **k):
            return Resp()

    frame, meta = fetch_institutional_flows(session=Session(), cache_file=tmp_path / "flows.csv")
    assert isinstance(frame, pd.DataFrame) and meta["provisional"]


def test_news_dates_entity_and_dedup():
    class Resp:
        content = b"""<rss><channel>
        <item><title>ABC earnings</title><link>https://news.example/1</link><pubDate>Thu, 12 Nov 2026 10:00:00 GMT</pubDate></item>
        <item><title>ABC earnings</title><link>https://news.example/2</link><pubDate>Thu, 12 Nov 2026 10:00:00 GMT</pubDate></item>
        <item><title>ABCD unrelated</title><link>https://news.example/3</link><pubDate>Thu, 12 Nov 2026 10:00:00 GMT</pubDate></item>
        <item><title>ABC old event</title><link>https://news.example/4</link><pubDate>Thu, 01 Oct 2026 10:00:00 GMT</pubDate></item>
        <item><title>ABC undated</title><link>https://news.example/5</link></item>
        <item><title>ABC future</title><link>https://news.example/6</link><pubDate>Thu, 19 Nov 2026 10:00:00 GMT</pubDate></item>
        </channel></rss>"""

        def raise_for_status(self):
            pass

    class Session:
        def get(self, *a, **k):
            return Resp()

    frame, _ = fetch_company_news(["ABC"], Session(), now=NOW)
    assert len(frame) == 1 and frame.iloc[0].directional_score == 0
    assert frame.iloc[0].verification_status == "UNVERIFIED"
    empty, _ = fetch_company_news(["AB"], Session(), now=NOW)
    assert empty.empty


def test_next_expiry_and_index_exclusion():
    class Fake:
        def instruments(self, exchange):
            if exchange == "NSE":
                return [dict(exchange="NSE", tradingsymbol="TEST", instrument_type="EQ")]
            return [
                dict(
                    exchange="NFO",
                    name=n,
                    tradingsymbol=f"{n}{d}CE",
                    instrument_type="CE",
                    expiry=d,
                    strike=100,
                    lot_size=lot,
                    instrument_token=i,
                )
                for i, (n, d, lot) in enumerate(
                    [("TEST", "2026-11-26", 250), ("TEST", "2026-12-31", 500), ("NIFTY", "2026-11-26", 75)], 1
                )
            ]

    f, expiry = discover_stock_options(Fake(), "TEST", date(2026, 11, 13), 1)
    assert str(expiry) == "2026-12-31" and f.iloc[0].lot_size == 500
    with pytest.raises(ValueError):
        discover_stock_options(Fake(), "NIFTY", date(2026, 11, 13))


def test_alert_optin_dedup_and_quiet_hours(tmp_path):
    row = dict(
        symbol="TEST", direction="BULLISH", decision="TRADE WATCH", setup_type="BREAKOUT", as_of_utc=NOW
    )
    from test_complete_research import eligible

    row = eligible("TEST")
    row["as_of_utc"] = NOW
    row["option_evidence"]["quote_timestamp"] = NOW
    row["option_evidence"]["spot_timestamp"] = NOW
    assert emit_local_alerts([row], False, NOW, CAL, tmp_path) == 0
    assert emit_local_alerts([row], True, NOW, CAL, tmp_path) == 1
    assert emit_local_alerts([row], True, NOW, CAL, tmp_path) == 0
    assert emit_local_alerts([{**row, "symbol": "OTHER"}], True, "2026-11-13 20:00+05:30", CAL, tmp_path) == 0
