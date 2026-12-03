import pandas as pd

from catalyst_scoring import score_catalysts
from corporate_intelligence import _normalise_rows, classify_subject
from institutional_flows import parse_nse_rows, summarise_flows


def test_parse_fii_dii_rows_and_net():
    df = parse_nse_rows(
        [
            {
                "category": "FII/FPI",
                "date": "12-Nov-2026",
                "buyValue": "1000",
                "sellValue": "700",
                "netValue": "300",
            },
            {
                "category": "DII",
                "date": "12-Nov-2026",
                "buyValue": "800",
                "sellValue": "900",
                "netValue": "-100",
            },
        ]
    )
    assert len(df) == 2
    assert set(df.net_cr) == {300.0, -100.0}
    assert df.provisional.all()


def test_summary_5_and_20_sessions():
    from datetime import date

    from contracts import Calendar

    rows = [
        {"date": str(d.date()), "category": "DII", "net_cr": 100}
        for d in pd.bdate_range("2026-11-02", periods=7)
    ]
    calendar = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
    summary, meta = summarise_flows(pd.DataFrame(rows), calendar)
    assert summary.iloc[0].net_5_sessions_cr == 500
    assert pd.isna(summary.iloc[0].net_20_sessions_cr)
    assert meta["status"] == "OK"


def test_classification_is_triage_not_prediction():
    assert classify_subject("Company receives major order win")[0] == "POSITIVE"
    assert classify_subject("Plant shutdown due to fire incident")[0] == "NEGATIVE"
    assert classify_subject("Outcome of Board Meeting")[0] == "MATERIAL_REVIEW"


def test_corporate_rows_and_scoring():
    frame = _normalise_rows(
        [{"symbol": "ABC", "companyName": "ABC Ltd", "subject": "Order win", "an_dt": "12-Nov-2026"}]
    )
    scored = score_catalysts(frame)
    assert scored.iloc[0].catalyst_score == 2
    assert scored.iloc[0].execution_status.startswith("RESEARCH ONLY")
