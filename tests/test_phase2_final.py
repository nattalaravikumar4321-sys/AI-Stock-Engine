import pandas as pd

from catalyst_scoring import score_catalysts
from institutional_flows import summarise_flows
from news_catalysts import fetch_company_news


def test_partial_institutional_history_does_not_claim_full_windows():
    data = pd.DataFrame([{"date": "2026-11-12", "category": "DII", "net_cr": -100}])
    summary, _ = summarise_flows(data)
    assert pd.isna(summary.iloc[0]["net_5_sessions_cr"])
    assert pd.isna(summary.iloc[0]["net_20_sessions_cr"])


def test_news_feed_parser_and_unverified_flag():
    class Resp:
        content = b"""<?xml version='1.0'?><rss><channel><item><title>ABC announces results</title><link>https://example.com/a</link><pubDate>Thu, 12 Nov 2026 10:00:00 GMT</pubDate><source>Example News</source></item></channel></rss>"""

        def raise_for_status(self):
            pass

    class Session:
        def get(self, *a, **k):
            return Resp()

    frame, meta = fetch_company_news(["ABC"], session=Session(), now="2026-11-13 10:00+05:30")
    assert frame.iloc[0]["verification_status"] == "UNVERIFIED"
    assert meta["status"] == "LIVE"


def test_media_headlines_are_not_directionally_scored():
    news = pd.DataFrame(
        [
            {
                "symbol": "ABC",
                "headline": "ABC stock rises sharply",
                "published_at": "today",
                "article_url": "https://example.com",
            }
        ]
    )
    result = score_catalysts(pd.DataFrame(), news)
    assert result.iloc[0]["catalyst_score"] == 0
    assert "UNVERIFIED" in result.iloc[0]["evidence_status"]
