# Public comparison and independent build decisions

Reviewed 13 November 2026. This is a public-source capability comparison, not access to a competitor's code, brokerage records or independently audited track record. The accessible [Returns Wealth homepage](https://returnswealth.com/) advertises seven Alpha strategies, hedged spreads/ladders, directional futures, automatic broker execution/stops, six risk filters and live monitoring. It describes order-flow analysis and two-year backtests. Its exact signals, participant attribution, data licenses, costs, latency and live results cannot be established from this page. Return figures and testimonials are promotional claims; illustrative P&L is not an audited track record. No subscription, webinar purchase or test trade was performed. The `/strategies` route was unavailable during review.

| Area | Public description / verification | Supplied baseline | Consolidated independent engine |
|---|---|---|---|
| Alpha architecture | Advertised; internals unknown | Technical ranker | Explainable seven-factor hypothesis, source coverage and hard gates |
| Order flow / smart money | Advertised; attribution unknown | Volume and aggregate flows | Volume/CLV and futures-OI proxies; no institutional-identity claim |
| Liquidity | Advertised risk filter | Basic chain screen | Fresh bid/ask/depth, lot, spread, OI, IV/realized-volatility gates |
| Momentum / direction | Advertised strategies | Daily trend/5m tools | Five-session bull/bear/emerging lists and four-timeframe confirmation |
| Hedged structures | Advertised | No multi-leg engine | Preserved single-stock long CE/PE research; multi-leg execution outside authorized scope |
| Stops / position management | Advertised automatic broker exits | Local paper lifecycle | Event-ledger paper stops/partials/costs; user handles real trades |
| Risk controls | Advertised | Partial | Independent fail-closed source, calendar, event, extension and execution checks |
| Broker connection | Advertised execution | Kite research | Kite read-only, tested execution deny boundary |
| Monitoring / alerts | Advertised | Manual UI | In-app polling, transactional daily-three cap, optional Telegram and local scheduler |
| Historical evaluation | Advertised backtests; audit unavailable | Absent rigorous replay | Next-tradable-timestamp replay, shared-account option simulation, frozen train/test comparison |
| Performance | Unverified claims | No defensible accuracy | No claimed win rate or proven selection advantage without actual data |
| Operating limits | Public claims do not establish reliability | Manual refresh | PC/login/network/source dependency explicit; no uptime/latency guarantee |

These techniques can be implemented independently using authorized Kite data, ordinary quantitative formulas, official public disclosures and user-provided records. Proprietary signals and unlicensed order-book feeds are not copied or inferred. Seven-factor weights, extension thresholds and IV checks remain hypotheses awaiting empirical evaluation.

Regulatory status cannot be inferred from a marketing page, a research score or the phrase institutional-grade. SEBI published its [retail algorithmic trading circular on 4 February 2025](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) and a [timeline extension on 30 September 2025](https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html). These establish relevant primary-source references, not a complete current legal assessment. This local application makes no registration or compliance-certification claim. Distribution of advice, commercialization or future real-order automation would require a separate current legal/exchange review; no such automation is implemented.
