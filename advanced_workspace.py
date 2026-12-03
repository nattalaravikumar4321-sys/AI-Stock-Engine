import os
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from catalyst_scoring import score_catalysts
from contracts import safe_error
from user_ui import data_table, friendly_error, label, time_text
from corporate_intelligence import fetch_corporate_announcements
from engine import get_kite, load_nse_equity_universe, scan
from gift_nifty import fetch_gift_nifty
from global_market import build_global_context
from institutional_flows import fetch_institutional_flows
from intraday_analysis import analyze_intraday
from live_feed import LiveFeedManager
from market_context import build_market_context
from news_catalysts import fetch_company_news
from opportunity_engine import rank_opportunities
from options_intelligence import build_options_snapshot
from sector_intelligence import build_sector_context


def rank_candidates(frame, limit=3):
    return rank_opportunities({"analyses": frame.to_dict("records")}, limit=limit)


BASE_DIR = Path(__file__).resolve().parent

st.subheader("Independent source tools")
st.caption(
    "Optional read-only research tools. Their results do not replace the primary Top Three checks or the automatic paper trial."
)

research_tab, intraday_tab, options_tab = st.tabs(
    ["Pre-Market Research", "Intraday Engine", "Options Intelligence"]
)

with research_tab:
    st.header("Advanced Technical Research Scanner")
    st.caption(
        "Daily historical candles only; scores are screening labels, not probabilities or trade recommendations."
    )
    mode = st.radio(
        "Data source",
        ["sample", "zerodha"],
        horizontal=True,
        format_func=lambda x: (
            "Synthetic sample data (offline)" if x == "sample" else "Zerodha historical NSE equity candles"
        ),
        key="research_mode",
    )

    if mode == "sample":
        st.warning("Synthetic data only — not NSE market data.")
        limit, scan_all, refresh, symbols_text = 4, False, False, ""
        scope = "Sample"
        fno_only = False
    else:
        st.info("Dynamically discovers NSE shares from Kite instrument masters; no hardcoded ticker list.")
        universe_type = st.radio(
            "Universe",
            ["NSE F&O underlying stocks", "All NSE EQ shares"],
            horizontal=True,
            index=0,
            key="research_universe",
        )
        fno_only = universe_type == "NSE F&O underlying stocks"
        scope = st.radio(
            "Scan scope",
            ["Selected symbols", "First N discovered symbols", "Entire discovered universe"],
            horizontal=True,
            index=0,
            key="research_scope",
        )
        scan_all = scope == "Entire discovered universe"
        if scope == "Selected symbols":
            symbols_text = st.text_input(
                "NSE symbols (comma-separated)", "RELIANCE, INFY, TCS", key="research_symbols"
            )
            limit = 5
        else:
            symbols_text = ""
            limit = 5 if scan_all else st.number_input("Maximum shares", 1, 2500, 5, 5, key="research_limit")
        refresh = st.checkbox(
            "Refresh NSE instrument master from Zerodha", value=False, key="research_refresh"
        )
        st.caption("Begin with a small batch. Historical daily candles are fetched one stock at a time.")

    if st.button("Run advanced research scan", type="primary", key="run_research"):
        progress = st.progress(0, text="Preparing scan...")
        status = st.empty()
        live_metrics = st.empty()

        def update_progress(done, total, symbol, success_count, failure_count):
            progress.progress(done / total if total else 1.0, text=f"Processed {done}/{total}: {symbol}")
            status.write(f"Last processed: **{symbol}**")
            a, b, c = live_metrics.columns(3)
            a.metric("Processed", f"{done}/{total}")
            b.metric("Successful", success_count)
            c.metric("Failed", failure_count)

        try:
            selected = (
                [s.strip().upper() for s in symbols_text.split(",") if s.strip()]
                if mode == "zerodha" and scope == "Selected symbols"
                else None
            )
            results, failures, meta = scan(
                mode=mode,
                max_symbols=int(limit),
                scan_all=scan_all,
                refresh_universe=refresh,
                selected_symbols=selected,
                progress_callback=update_progress,
                fno_only=(mode == "zerodha" and fno_only),
            )
            progress.progress(1.0, text="Scan complete")
            if mode == "zerodha":
                a, b, c = st.columns(3)
                a.metric("NSE EQ instruments discovered", meta["universe_count"])
                b.metric("Selected", meta["selected_count"])
                c.metric("Analysed", len(results))
                st.caption(
                    f"Universe: {meta.get('universe_type', 'NSE EQ shares')} | Instrument master: {meta['universe_source']}"
                )

            if results.empty:
                st.error("No valid stocks analysed. See failures below.")
            else:
                bullish = int((results.direction == "BULLISH").sum())
                bearish = int((results.direction == "BEARISH").sum())
                watch = int((results.direction == "WATCH").sum())
                a, b, c, d = st.columns(4)
                a.metric("Stocks analysed", len(results))
                b.metric("Bullish screens", bullish)
                c.metric("Bearish screens", bearish)
                d.metric("Watch", watch)
                latest_date = pd.to_datetime(results["candle_date"], errors="coerce").max()
                if pd.notna(latest_date):
                    st.caption(
                        f"Latest candle: {latest_date.date()} (daily historical data; not a live quote)."
                    )
                st.subheader("Top 3 ranked research candidates")
                shortlist, shortlist_meta = rank_candidates(results, limit=3)
                if not shortlist.empty:
                    data_table(st, shortlist, width="stretch", hide_index=True)
                st.caption(shortlist_meta["score_note"] + " " + shortlist_meta["selection_note"])
                st.subheader("Full technical scan")
                data_table(st, results, width="stretch", hide_index=True)
                st.download_button(
                    "Export research CSV",
                    results.to_csv(index=False),
                    "nse_advanced_technical_scan.csv",
                    "text/csv",
                )
                st.subheader("Indicator interpretation")
                st.markdown(
                    "- **EMA20/EMA50:** trend structure.\n"
                    "- **RSI14:** momentum; extreme values are not automatic signals.\n"
                    "- **ADX14 / +DI / -DI:** trend strength and directional pressure.\n"
                    "- **ATR14 / ATR%:** volatility context, not a stop-loss recommendation.\n"
                    "- **Volume ratio:** latest volume divided by 20-session average.\n"
                    "- **20-session breakout/breakdown:** close beyond the previous 20 completed sessions' high/low.\n"
                    "- **EMA retest:** daily candle touches near EMA20 and closes back across it."
                )
                st.info(
                    "Rolling VWAP is a 20-session daily-candle approximation, not intraday VWAP. No live ticks or option-chain analysis is included in this research tab."
                )
            if failures:
                st.warning(f"{len(failures)} instruments skipped.")
                data_table(st, pd.DataFrame(failures), width="stretch", hide_index=True)
            st.caption(
                "Coverage boundary: daily historical technical screen only. Do not use this screen alone to enter an options trade."
            )
        except Exception as exc:
            progress.empty()
            st.error(friendly_error(exc))
            st.info("Check local credentials, subscription, network and instrument master.")

    st.divider()
    st.subheader("Market Regime Context — NSE Indices")
    st.caption(
        "Read-only daily technical context for NIFTY 50, BANK NIFTY and India VIX. "
        "This is not a global-news, sector-breadth or FII/DII feed."
    )
    if st.button("Analyse NSE market context", key="run_market_context"):
        try:
            load_dotenv(BASE_DIR / ".env")
            kite = get_kite()
            with st.spinner("Fetching daily index candles from Zerodha..."):
                context_df, context_meta = build_market_context(kite)
            if not context_df.empty:
                data_table(st, context_df, width="stretch", hide_index=True)
            if context_meta["status"] == "COMPLETE":
                st.success("All three NSE index context series were analysed.")
            else:
                st.warning("Market context is partial. Missing indices are not estimated.")
                if context_meta["failures"]:
                    data_table(st, pd.DataFrame(context_meta["failures"]), width="stretch", hide_index=True)
            st.caption(context_meta["scope_note"])
            if not context_df.empty:
                st.download_button(
                    "Export NSE market context CSV",
                    context_df.to_csv(index=False),
                    "nse_market_context.csv",
                    "text/csv",
                    key="download_market_context",
                )
        except Exception as exc:
            st.error(friendly_error(exc))
            st.info("Check Zerodha authentication, historical-data access and instrument master.")

    st.divider()
    st.divider()
    st.header("Institutional flows & company events")
    st.caption("Exchange-sourced research context only. No order execution.")

    if st.button("Fetch FII / DII cash-market flows", key="fetch_fii_dii"):
        try:
            with st.spinner("Fetching official NSE institutional activity..."):
                flow_df, flow_meta = fetch_institutional_flows()
            if not flow_df.empty:
                data_table(st, flow_df, width="stretch", hide_index=True)
                st.download_button(
                    "Export FII/DII summary",
                    flow_df.to_csv(index=False),
                    "fii_dii_summary.csv",
                    "text/csv",
                    key="download_fii_dii",
                )
            st.info(flow_meta.get("note", "NSE daily FII/FPI figures are provisional."))
            st.caption(f"Source: {flow_meta.get('source')} | {flow_meta.get('source_url')}")
        except Exception as exc:
            st.error(friendly_error(exc))
            st.warning("No values were estimated. Retry later or verify the official NSE report.")

    phase2_symbols = st.text_input(
        "Company symbols to monitor (comma-separated; blank = latest feed)",
        "RELIANCE, INFY, TCS",
        key="phase2_symbols",
    )
    if st.button("Fetch corporate announcements & catalyst flags", key="fetch_corporate"):
        try:
            symbols = [x.strip().upper() for x in phase2_symbols.split(",") if x.strip()] or None
            with st.spinner("Fetching NSE corporate filings..."):
                filings, filing_meta = fetch_corporate_announcements(symbols=symbols)
            scored_filings = score_catalysts(filings)
            if not scored_filings.empty:
                data_table(st, scored_filings, width="stretch", hide_index=True)
                st.download_button(
                    "Export corporate catalyst CSV",
                    scored_filings.to_csv(index=False),
                    "corporate_catalysts.csv",
                    "text/csv",
                    key="download_catalysts",
                )
            else:
                st.info("No matching announcements returned by the exchange feed.")
            st.caption(f"{filing_meta.get('source')}: {filing_meta.get('source_url')}")
            st.warning(filing_meta.get("note", "Keyword tags are triage only; read the original filing."))
        except Exception as exc:
            st.error(friendly_error(exc))
            st.warning("No announcements were invented. Verify the official NSE filings page.")

    if st.button("Fetch company news headlines", key="fetch_company_news"):
        try:
            symbols = [x.strip().upper() for x in phase2_symbols.split(",") if x.strip()]
            with st.spinner("Searching recent company news headlines..."):
                news_df, news_meta = fetch_company_news(symbols)
            if not news_df.empty:
                data_table(st, news_df, width="stretch", hide_index=True)
                st.download_button(
                    "Export news leads CSV",
                    news_df.to_csv(index=False),
                    "company_news_leads.csv",
                    "text/csv",
                    key="download_news_leads",
                )
            else:
                st.info("No news headlines returned for these symbols.")
            st.warning(news_meta["note"])
        except Exception as exc:
            st.error(friendly_error(exc))
            st.warning("No news has been invented. Retry later or search publisher sites manually.")

    st.divider()
    st.subheader("Global Market Intelligence — Free Daily Data")
    st.caption(
        "Daily global index and macro observations via Yahoo Finance/yfinance. "
        "This feed may be delayed or unavailable and is not a live trading feed."
    )
    if st.button("Analyse global market context", key="run_global_context"):
        try:
            with st.spinner("Fetching global indices and macro observations..."):
                global_df, global_meta = build_global_context()
            if not global_df.empty:
                data_table(st, global_df, width="stretch", hide_index=True)
                st.download_button(
                    "Export global market context CSV",
                    global_df.to_csv(index=False),
                    "global_market_context.csv",
                    "text/csv",
                    key="download_global_context",
                )

            sentiment = global_meta["global_sentiment"]
            a, b, c, d = st.columns(4)
            a.metric("Global sentiment", sentiment["label"])
            b.metric("Breadth score", "N/A" if sentiment["score"] is None else f"{sentiment['score']:+.1f}")
            c.metric("Indices advancing", sentiment["advancing"])
            d.metric("Indices declining", sentiment["declining"])
            st.caption(sentiment["explanation"])

            if global_meta["status"] == "COMPLETE":
                st.success("All configured global and macro observations were retrieved.")
            else:
                st.warning(
                    f"Partial global data: {global_meta['returned_instruments']} of "
                    f"{global_meta['requested_instruments']} instruments returned."
                )
                if global_meta["failures"]:
                    data_table(st, pd.DataFrame(global_meta["failures"]), width="stretch", hide_index=True)

            st.info(global_meta["gift_nifty_note"])
            st.caption(global_meta["data_note"])
        except Exception as exc:
            st.error(friendly_error(exc))
            st.info(
                "The optional global-data source could not be loaded. Check source availability and the project setup."
            )

    st.divider()

    st.divider()
    st.subheader("Indian Sector Intelligence — Zerodha Historical Indices")
    st.caption(
        "Ranks NSE sector indices by 5-session and 20-session excess return versus NIFTY 50. "
        "Uses your existing Zerodha connection and daily candles; scores are descriptive, not signals."
    )
    if st.button("Analyse Indian sector strength", key="run_sector_context"):
        try:
            load_dotenv(BASE_DIR / ".env")
            kite = get_kite()
            with st.spinner("Fetching NSE sector-index daily candles from Zerodha..."):
                sector_df, sector_meta = build_sector_context(kite)
            if not sector_df.empty:
                data_table(st, sector_df, width="stretch", hide_index=True)
                st.download_button(
                    "Export sector strength CSV",
                    sector_df.to_csv(index=False),
                    "nse_sector_strength.csv",
                    "text/csv",
                    key="download_sector_context",
                )
                leaders = sector_df[sector_df["relative_bias"] == "LEADING"]["sector"].head(3).tolist()
                laggards = sector_df[sector_df["relative_bias"] == "LAGGING"]["sector"].head(3).tolist()
                a, b = st.columns(2)
                a.metric("Leading sectors", len(leaders))
                b.metric("Lagging sectors", len(laggards))
                if leaders:
                    st.success("Leading: " + ", ".join(leaders))
                if laggards:
                    st.warning("Lagging: " + ", ".join(laggards))
            if sector_meta["status"] == "COMPLETE":
                st.success("All configured sector and benchmark index series were analysed.")
            else:
                st.warning(
                    f"Partial sector data: {sector_meta['returned_series']} of "
                    f"{sector_meta['requested_series']} series returned."
                )
                if sector_meta["failures"]:
                    data_table(st, pd.DataFrame(sector_meta["failures"]), width="stretch", hide_index=True)
            st.caption(sector_meta["methodology"])
        except Exception as exc:
            st.error(friendly_error(exc))
            st.info("Check Zerodha authentication and historical index-data access.")

    st.subheader("GIFT NIFTY — Optional Public Quote")
    st.caption("Unofficial public webpage reader. It may be delayed, blocked or unavailable.")
    if st.button("Fetch GIFT NIFTY quote", key="run_gift_nifty"):
        try:
            with st.spinner("Fetching public GIFT NIFTY quote..."):
                gift_data = fetch_gift_nifty()
            a, b, c = st.columns(3)
            a.metric("GIFT NIFTY", f"{gift_data['price']:,.2f}")
            b.metric("Change", f"{gift_data['change']:+,.2f}")
            c.metric("Change %", f"{gift_data['change_pct']:+.2f}%")
            st.write(
                f"**Source timestamp (IST):** {gift_data['observed_at_ist']}  \\n"
                f"**Data age:** {gift_data['data_age_minutes']} minutes  \\n"
                f"**Freshness:** {gift_data['freshness']}  \\n"
                f"**GIFT futures previous close:** {gift_data['previous_close']}"
            )
            if gift_data["freshness"] == "STALE":
                st.error("GIFT NIFTY quote is stale. Do not use it as a current market cue.")
            elif gift_data["freshness"] == "DELAYED":
                st.warning("GIFT NIFTY quote is delayed. Verify on another source.")
            else:
                st.success("Timestamped GIFT NIFTY quote parsed from the public page.")
            st.caption(gift_data["note"])
            st.markdown(f"[Open source page]({gift_data['source_url']})")
            st.download_button(
                "Export GIFT NIFTY quote CSV",
                pd.DataFrame([gift_data]).to_csv(index=False),
                "gift_nifty_public_quote.csv",
                "text/csv",
                key="download_gift_nifty",
            )
        except Exception as exc:
            st.error(friendly_error(exc))
            st.info(
                "No quote was created. The public page may be unavailable or its layout may have changed."
            )


@st.cache_resource
def get_feed_manager():
    return LiveFeedManager()


with intraday_tab:
    st.header("Intraday research & live prices")
    st.warning(
        "Research-only release: intraday indicator analysis is enabled. Signals are WATCH labels, not trade recommendations. No order placement is available."
    )
    st.markdown(
        "Monitor live prices and review completed five-minute candles. This independent tool does not open trial positions."
    )

    symbols_input = st.text_input(
        "NSE symbols to monitor (comma-separated; max 100)", "RELIANCE, INFY, TCS", key="live_symbols"
    )
    col_start, col_stop, col_refresh = st.columns(3)
    start_clicked = col_start.button("Start live feed", type="primary", key="start_live_feed")
    stop_clicked = col_stop.button("Stop live feed", key="stop_live_feed")
    refresh_clicked = col_refresh.button("Refresh tick display", key="refresh_live_ticks")
    feed = get_feed_manager()

    if stop_clicked:
        feed.stop()
    if start_clicked:
        try:
            load_dotenv(BASE_DIR / ".env")
            kite = get_kite()
            universe, source = load_nse_equity_universe(kite, refresh=False)
            requested = list(dict.fromkeys(x.strip().upper() for x in symbols_input.split(",") if x.strip()))
            if not requested:
                raise ValueError("Enter at least one NSE symbol.")
            selected = universe[universe["tradingsymbol"].isin(requested)]
            missing = sorted(set(requested) - set(selected["tradingsymbol"]))
            if missing:
                raise ValueError("Unknown NSE EQ symbol(s): " + ", ".join(missing))
            instruments = selected[["instrument_token", "tradingsymbol"]].to_dict("records")
            feed.start(
                os.getenv("KITE_API_KEY", ""),
                (BASE_DIR / ".access_token").read_text(encoding="utf-8").strip(),
                instruments,
            )
            st.success(f"WebSocket start requested for {', '.join(requested)}. Instrument source: {source}.")
        except Exception as exc:
            st.error(friendly_error(exc))

    snapshot = feed.snapshot()
    status_col, update_col = st.columns(2)
    status_col.metric("Feed status", label(snapshot["status"]))
    update_col.metric("Last price update", time_text(snapshot["updated_at"]) if snapshot["updated_at"] else "Waiting for prices")
    st.caption(snapshot["message"])
    if snapshot["ticks"]:
        tick_df = pd.DataFrame(snapshot["ticks"])
        token_to_symbol = {}
        try:
            load_dotenv(BASE_DIR / ".env")
            kite = get_kite()
            eq, _ = load_nse_equity_universe(kite, refresh=False)
            token_to_symbol = dict(zip(eq.instrument_token.astype(int), eq.tradingsymbol))
        except Exception:
            pass
        tick_df.insert(1, "symbol", tick_df["instrument_token"].map(token_to_symbol).fillna("UNKNOWN"))
        st.subheader("Latest market ticks")
        data_table(st, tick_df, width="stretch", hide_index=True)
        st.download_button(
            "Export latest ticks CSV", tick_df.to_csv(index=False), "intraday_latest_ticks.csv", "text/csv"
        )
    else:
        st.info(
            "No ticks received yet. During market hours, use Refresh tick display to view updates. Outside market hours, the connection may succeed but no fresh ticks may arrive."
        )
    st.caption(
        "Tick display is not a trading signal. Stop the feed when finished; do not leave unnecessary WebSocket connections running."
    )

    st.divider()
    st.subheader("Intraday Signal Intelligence — 5-minute candles")
    st.caption(
        "Calculates session VWAP, first-15-minute opening range, same-time-slot relative volume, EMA 9/20 momentum and breakout/retest context. No entries, stop-losses, targets or orders are generated."
    )
    analysis_symbols_text = st.text_input(
        "Symbols for intraday analysis (comma-separated; max 10)",
        "RELIANCE, INFY, TCS",
        key="intraday_analysis_symbols",
    )
    if st.button("Analyse latest intraday session", type="primary", key="run_intraday_analysis"):
        requested = list(
            dict.fromkeys(x.strip().upper() for x in analysis_symbols_text.split(",") if x.strip())
        )
        if not requested:
            st.error("Enter at least one NSE symbol.")
        elif len(requested) > 10:
            st.error("Analyse up to 10 symbols in one run.")
        else:
            try:
                load_dotenv(BASE_DIR / ".env")
                kite = get_kite()
                eq, source = load_nse_equity_universe(kite, refresh=False)
                selected = eq[eq["tradingsymbol"].isin(requested)]
                missing = sorted(set(requested) - set(selected["tradingsymbol"]))
                if missing:
                    st.error("Unknown NSE EQ symbol(s): " + ", ".join(missing))
                else:
                    from_dt = datetime.now().astimezone() - timedelta(days=30)
                    to_dt = datetime.now().astimezone()
                    rows, errors = [], []
                    progress = st.progress(0, text="Fetching 5-minute candles...")
                    for i, (_, instrument) in enumerate(selected.iterrows(), start=1):
                        symbol = instrument["tradingsymbol"]
                        try:
                            candles = kite.historical_data(
                                int(instrument["instrument_token"]), from_dt, to_dt, "5minute"
                            )
                            if not candles:
                                raise ValueError("No 5-minute candles returned by Zerodha")
                            rows.append(
                                analyze_intraday(
                                    pd.DataFrame(candles),
                                    symbol=symbol,
                                    candle_source="Zerodha Kite historical_data API (5minute)",
                                )
                            )
                        except Exception as exc:
                            errors.append({"symbol": symbol, "error": safe_error(exc)})
                        progress.progress(i / len(selected), text=f"Analysed {i}/{len(selected)}: {symbol}")
                    progress.empty()
                    if rows:
                        result_df = pd.DataFrame(rows)
                        st.success(f"Analysed {len(rows)} symbol(s).")
                        st.caption(
                            "Candle source: Zerodha Kite historical_data API (5minute). "
                            f"Instrument-master source (symbol/token lookup only): {source}."
                        )
                        if (result_df.get("session_missing_candles", pd.Series(dtype=int)) > 0).any():
                            st.warning(
                                "Missing 5-minute intervals detected in one or more sessions. "
                                "Review session_missing_candles and data_quality before interpreting signals."
                            )
                        if "session_status" in result_df.columns:
                            partial = result_df[result_df["session_status"] == "SESSION_PARTIAL"]
                            if not partial.empty:
                                st.warning(
                                    "One or more completed sessions are partial. Missing end-of-session slots are included "
                                    "in session_missing_full_slots; do not treat these results as full-session analysis."
                                )
                            elif (result_df["session_status"] == "SESSION_COMPLETE").all():
                                st.success(
                                    "All analysed symbols have all 75 expected five-minute regular-session slots."
                                )
                            else:
                                st.info(
                                    "Session is still in progress; completeness is assessed only through the latest completed candle."
                                )
                        if (~result_df.get("opening_range_ready", pd.Series(dtype=bool))).any():
                            st.warning(
                                "Opening range unavailable for one or more symbols because one or more "
                                "required 09:15, 09:20 or 09:25 candles are missing."
                            )
                        data_table(st, result_df, width="stretch", hide_index=True)
                        st.download_button(
                            "Export intraday analysis CSV",
                            result_df.to_csv(index=False),
                            "intraday_signal_analysis.csv",
                            "text/csv",
                            key="download_intraday_analysis",
                        )
                        st.info(
                            "Bullish Watch / Bearish Watch are confluence labels only, not probabilities or instructions to trade. Relative volume is compared with the same 5-minute slot across available prior sessions; it is unavailable when fewer than three prior observations exist."
                        )
                    if errors:
                        st.warning("Some symbols could not be analysed.")
                        data_table(st, pd.DataFrame(errors), width="stretch", hide_index=True)
            except Exception as exc:
                st.error(friendly_error(exc))


with options_tab:
    st.header("Stock-option research")
    st.warning(
        "Read-only research. This module discovers stock-option contracts and analyses quotes, "
        "liquidity and indicative Greeks. It does not recommend trades or place orders."
    )
    st.caption(
        "Uses Zerodha NFO instrument master, NSE underlying LTP and NFO quotes. "
        "Quotes may be stale outside market hours; check quote timestamps before interpreting."
    )
    option_symbol = (
        st.text_input("NSE F&O underlying symbol", "RELIANCE", key="options_underlying").strip().upper()
    )
    option_wings = st.slider(
        "Strikes on each side of nearest ATM", min_value=0, max_value=5, value=3, key="options_wings"
    )
    if st.button("Analyse stock options", type="primary", key="run_options_analysis"):
        if not option_symbol:
            st.error("Enter an NSE F&O underlying symbol.")
        else:
            try:
                load_dotenv(BASE_DIR / ".env")
                kite = get_kite()
                with st.spinner(f"Discovering {option_symbol} options and fetching quotes..."):
                    option_df, option_meta = build_options_snapshot(
                        kite, option_symbol, wings=int(option_wings)
                    )
                a, b, c, d = st.columns(4)
                a.metric("Underlying", option_meta["underlying"])
                b.metric("Spot LTP", f"₹{option_meta['spot']:,.2f}")
                c.metric("Nearest expiry", option_meta["expiry"])
                d.metric("Contracts analysed", option_meta["contracts_quoted"])
                st.caption(
                    f"Discovered {option_meta['contracts_discovered']} active contracts for the nearest expiry. "
                    "Spot: Zerodha Kite LTP API. Options: Zerodha Kite quote API."
                )
                if option_df.empty:
                    st.warning("No option quotes were returned for the selected contracts.")
                else:
                    stale_count = int((~option_df["quote_fresh"]).sum())
                    if stale_count:
                        st.warning(
                            f"{stale_count} contract quote(s) are stale or have no reliable quote timestamp. "
                            "This is common after market hours. Do not treat them as live opportunities."
                        )
                    st.info(
                        "Liquidity score is a transparent checklist, not a probability or trade signal. "
                        "Greeks are indicative Black-Scholes estimates (European approximation, dividends ignored). "
                        "Stock options can have different exercise/settlement features; verify contract specifications."
                    )
                    data_table(st, option_df, width="stretch", hide_index=True)
                    st.download_button(
                        "Export options analysis CSV",
                        option_df.to_csv(index=False),
                        "nse_stock_options_analysis.csv",
                        "text/csv",
                        key="download_options_analysis",
                    )
                st.caption(
                    "Risk reference: premium value per lot = displayed LTP × lot size. "
                    "It is an exposure estimate, not a guaranteed maximum loss after fees or execution effects. "
                    "No entry, stop-loss, target or order is generated."
                )
            except Exception as exc:
                st.error(friendly_error(exc))
                st.info(
                    "Check Zerodha authentication, NFO instrument-master availability, "
                    "market-data permissions and network connectivity."
                )
