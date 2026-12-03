# Data sources and limits — 4.0.0

| Input | Source / route | Operational limit |
|---|---|---|
| NSE cash/stock-option universe, daily/5m candles, spot/options/depth | Existing authorized Zerodha Kite subscription | Local token and endpoint entitlements must be verified; no credentials supplied here |
| Futures OI | Kite same active stock-FUT contract, `oi=True` | Six consecutive completed sessions; no fabricated expired-contract history or rollover join |
| Option OI change | Local real quote observations | First snapshot unavailable; capture horizon disclosed, not automatically exchange day change |
| NSE regular-session holidays | Official NSE free calendar/import | Complete coverage required; no special-session support |
| Sector membership | Free official NSE index-constituent CSVs; optional official CSV import | Deterministic priority when memberships overlap; unknown stocks remain gaps |
| Sector/Indian index history | Kite index tokens, including FINNIFTY and VIX | Completed daily data; index context only |
| Breadth | Current eligible stock-option underlyings' Kite quotes | Explicit eligible-universe breadth, not all NSE listings |
| Company schedules | NSE board-meeting and corporate-action endpoints | Coverage is not exhaustive; unscheduled events/calls need original sourced records |
| Issuer disclosures | Official NSE announcements, original links and review log | Keyword category is triage; zero automatic directional sentiment |
| Company IR/BSE/other official records | Optional HTTPS registered ICS/CSV feeds/imports | Site-specific schemas may need a configured mapping; no claim of universal automatic scraping |
| Financial actuals | Official NSE metadata plus supported XBRL/inline-XBRL; structured CSV import | Unknown basis/units/contexts, conflicting facts or PDF-only results are unavailable rather than guessed |
| Analyst estimates | Optional authorized dated CSV | No paid consensus integration required; missing estimates stay missing |
| Delivery percentage | Best-effort free NSE historical delivery endpoint/imported OHLCV | Only complete matching five-session rows count; unavailable does not imply zero |
| FII/DII | Official provisional aggregate cash-market endpoint/CSV history | Actual rows only; complete 5/20-session aggregates required; never individual-stock institutional identity |
| World indices, DXY, yields, crude, gold, USD/INR | Optional public Yahoo reader via yfinance | Lagged/non-exchange feed; local source timestamps/availability govern usability |
| GIFT NIFTY | Existing best-effort public reader | Unofficial and may be unavailable; no precise opening forecast |
| Economic events | Free BLS ICS; optional official RBI/Fed/ECB/MOSPI calendars | Partial coverage; missing timezones rejected, date-only times not fabricated |
| Official macro releases | RBI/Fed/ECB RSS | Publication discovery, not an exhaustive upcoming calendar |
| Macro/company news | Google News RSS discovery | Recent three-day default; unverified headlines carry zero directional score |
| Prior trades/full historical options | User-authorized local imports or forward captures | Not bundled; actual journals, early private chats and historical memberships unavailable here |

Free endpoints can reject automated requests, change schema or be delayed. A subscription does not guarantee every historical endpoint entitlement. Source failures and age are shown in the app/report. Final option/cash quotes are refreshed after slower research requests; critical stale inputs produce WAIT. No extra paid provider or OpenAI API key is needed.

Standard option Greeks are indicative Black-Scholes estimates (European approximation, dividends ignored), not exchange-published Greeks. Volume/price/futures-OI accumulation and distribution are proxies; aggregate FII/DII cannot identify an individual stock's buyer. Scenario premium estimates are model sensitivities, never historical options P&L.

No historical option values are reconstructed from spot for performance claims. Forward snapshots use the current master captured at that time; this cannot establish eligibility before the capture date. Numerical accuracy and full-strategy profitability remain unverified without a real authorized point-in-time dataset.

Original sources: [NSE announcements](https://www.nseindia.com/companies-listing/corporate-filings-announcements), [NSE board meetings](https://www.nseindia.com/companies-listing/corporate-filings-board-meetings), [Kite API](https://kite.trade/docs/connect/v3/), [BLS calendar](https://www.bls.gov/schedule/news_release/bls.ics).
