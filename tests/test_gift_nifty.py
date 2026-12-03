from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from gift_nifty import parse_gift_nifty_page

FIXTURE = """<html><body>
<p>Gift Nifty is trading at 25,264.50, down 36.50 (-0.14%) as of Nov 12, 20:58 IST on 12 Nov 2026.</p>
<p>Prev Close 25,301.00</p></body></html>"""


def test_parse_quote_and_timestamp():
    now = datetime(2026, 11, 12, 21, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    result = parse_gift_nifty_page(FIXTURE, now)
    assert result["price"] == 25264.50
    assert result["change"] == -36.50
    assert result["change_pct"] == -0.14
    assert result["previous_close"] == 25301.00
    assert result["freshness"] == "FRESH"


def test_stale_quote_flagged():
    now = datetime(2026, 11, 13, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    assert parse_gift_nifty_page(FIXTURE, now)["status"] == "STALE"


def test_missing_quote_raises():
    with pytest.raises(ValueError):
        parse_gift_nifty_page("<html>No quote</html>")
