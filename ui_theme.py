"""Presentation helpers only. No market-data, ranking, ledger or notification mutations."""

from __future__ import annotations

import base64
import json
import math
from functools import lru_cache
from html import escape
from pathlib import Path

UI_BUILD = "4.0.7"
ASSETS = Path(__file__).resolve().parent / "assets"


def text(value):
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    return escape(str(value if value is not None else ""))


@lru_cache(maxsize=1)
def stylesheet(css_revision):
    faces = []
    directory = ASSETS / "fonts"
    for font in json.loads((directory / "font-sources.json").read_text(encoding="utf-8")):
        encoded = base64.b64encode((directory / font["file"]).read_bytes()).decode("ascii")
        faces.append(
            '@font-face{font-family:"'
            + font["family"]
            + '";font-style:normal;font-weight:100 900;font-display:swap;src:url(data:font/woff2;base64,'
            + encoded
            + ') format("woff2");unicode-range:'
            + font["unicode_range"]
            + ";}"
        )
    return "\n".join(faces) + (ASSETS / "theme.css").read_text(encoding="utf-8")


def apply_theme(st):
    st.html("<style>" + stylesheet((ASSETS / "theme.css").stat().st_mtime_ns) + "</style>")


def brand(st, engine_version):
    st.sidebar.html(
        '<div class="ae-brand"><div class="ae-monogram" aria-hidden="true"><span>AE</span></div><div><strong>AI Stock Engine</strong><span>STOCK OPTIONS INTELLIGENCE</span></div></div>'
    )
    st.sidebar.caption("Engine " + engine_version + " · Learning week")


def session_badge(calendar, now):
    if calendar.session_open(now):
        return "Market open", "positive", "NSE regular session"
    if not calendar.verified(now.date()):
        return "Calendar needed", "warning", "Load the official NSE calendar"
    return "Market closed", "neutral", "NSE regular session is closed"


def sidebar_status(st, calendar, now, mode):
    label, tone, note = session_badge(calendar, now)
    st.sidebar.html(
        '<div class="ae-session"><span class="ae-dot '
        + tone
        + '"></span><strong>'
        + text(label)
        + '</strong><span class="ae-session-date">'
        + text(now.strftime("%d %b · %H:%M IST"))
        + "</span></div>"
    )
    st.sidebar.caption(note)


def masthead(st, page, engine_version, mode, calendar, now):
    label, tone, _ = session_badge(calendar, now)
    category = (
        "SIMULATION & EVALUATION"
        if page
        in (
            "Paper Trading",
            "Paper Trial & Daily Review",
            "Backtest",
            "Performance & Logs",
            "Model & Journal Research",
        )
        else "RESEARCH WORKSPACE"
    )
    st.html(
        '<div class="ae-masthead"><div><span class="ae-eyebrow">'
        + category
        + '</span><h1>AI Stock Engine <span class="ae-version">'
        + text(engine_version)
        + '</span></h1></div><div class="ae-top-tags"><span class="ae-tag '
        + tone
        + '"><i></i>'
        + text(label)
        + '</span><span class="ae-tag">Broker read-only</span></div></div>'
    )
    if mode == "OFFLINE_DEMO":
        st.html(
            '<div class="ae-mode-note"><span class="ae-note-mark" aria-hidden="true">D</span><div><strong>Demo workspace</strong><span>Synthetic examples for learning. Switch the data source to Live data to inspect your actual research.</span></div></div>'
        )
    else:
        st.html(
            '<div class="ae-live-note"><span class="ae-dot positive"></span><strong>Live data · read-only</strong><span>Quotes and source health are verified separately. Paper trades remain simulated.</span></div>'
        )


def stat(st, label, value, note, tone="neutral", icon="◈"):
    st.html(
        '<div class="ae-stat '
        + text(tone)
        + '"><div class="ae-stat-label"><span>'
        + text(label)
        + '</span><span class="ae-stat-icon" aria-hidden="true">'
        + text(icon)
        + '</span></div><div class="ae-stat-value">'
        + text(value)
        + '</div><div class="ae-stat-note">'
        + text(note)
        + "</div></div>"
    )


def overview_stats(st, readiness, state, ranked, trial):
    checked = [r for r in readiness if r.get("check") != "Live broker verification"]
    actual_broker = any(r.get("check") == "Profile" for r in readiness)
    passed = sum(r.get("status") == "PASS" for r in checked)
    analyses = state.get("analyses", [])
    qualified = int(ranked.decision.eq("TRADE WATCH").sum()) if not ranked.empty else 0
    a, b, c, d = st.columns(4, gap="medium")
    with a:
        stat(
            st,
            "Readiness",
            f"{passed} / {len(checked)}" if actual_broker else "Not checked",
            "Endpoint checks · freshness is separate"
            if actual_broker
            else "Run the independent connection checks",
            "positive" if checked and passed == len(checked) and actual_broker else "neutral",
            "✓",
        )
    with b:
        stat(
            st,
            "Stocks screened",
            f"{len(analyses):,}" if analyses else "—",
            "Synthetic fixtures · research only"
            if state.get("mode") == "OFFLINE_DEMO" and analyses
            else "Completed-candle research universe"
            if analyses
            else "Your next step: run a research scan",
            icon="S",
        )
    with c:
        stat(
            st,
            "Qualified in saved scan",
            str(qualified) if analyses and not ranked.empty else "Not available" if analyses else "—",
            "Up to 3 distinct stock alerts per day",
            "positive" if qualified else "neutral",
            "◎",
        )
    with d:
        stat(
            st,
            "Paper trial",
            "Configured" if trial and trial.get("enabled") is True else "Paused" if trial and trial.get("enabled") is False else "Not verified" if trial else "Set up",
            "Starts " + trial["sessions"][0] + " · virtual money"
            if trial and isinstance(trial.get("sessions"), list) and trial["sessions"]
            else "Five verified trading sessions",
            "positive" if trial and trial.get("enabled") is True else "neutral",
            "◇",
        )


def setup_checklist(st, readiness, trial, notifier):
    passed = {r["check"] for r in readiness if r.get("status") == "PASS"}
    items = [
        ("Market calendar", "Official regular-session dates", "Official regular-session calendar" in passed),
        ("Zerodha access", "Profile and permitted data endpoints", "Profile" in passed),
        ("Telegram settings", "Credentials saved; delivery test is separate", notifier.configured),
        ("Paper trial", "A separate virtual account", bool(trial and isinstance(trial.get("sessions"), list) and len(trial["sessions"]) == 5 and isinstance(trial.get("enabled"), bool))),
    ]
    rows = "".join(
        '<div class="ae-check-row"><span class="ae-check '
        + ("done" if ok else "")
        + '" aria-hidden="true">'
        + ("✓" if ok else "·")
        + "</span><div><strong>"
        + text(name)
        + "</strong><span>"
        + text(note)
        + "</span></div><em>"
        + ("Ready" if ok else "Pending")
        + "</em></div>"
        for name, note, ok in items
    )
    st.html('<div class="ae-checklist">' + rows + "</div>")


def daily_flow(st):
    rows = [
        ("08:00", "Prepare", "Provisional premarket research"),
        ("09:35", "Confirm", "Qualified setup and quote checks"),
        ("15:20", "Manage", "Paper exit attempts at valid quotes"),
        ("16:00", "Review", "Export your daily paper results"),
    ]
    st.html(
        '<div class="ae-timeline">'
        + "".join(
            '<div class="ae-time-row"><time>'
            + hour
            + '</time><span class="ae-timeline-dot" aria-hidden="true"></span><div><strong>'
            + name
            + "</strong><span>"
            + note
            + "</span></div></div>"
            for hour, name, note in rows
        )
        + "</div>"
    )


def money(value):
    try:
        amount = float(value)
        return "₹" + f"{amount:,.2f}" if math.isfinite(amount) else "Unavailable"
    except (ValueError, TypeError):
        return "Unavailable"


def opportunity_card(st, row):
    direction = row.get("direction", "NEUTRAL")
    tone = "positive" if direction == "BULLISH" else "negative" if direction == "BEARISH" else "neutral"
    decision = row.get("decision", "WAIT")
    status = "positive" if decision == "TRADE WATCH" else "warning"
    score = float(row.get("score") or 0)
    reasons = [r.strip() for r in str(row.get("wait_reasons") or "").split(" | ") if r.strip()]
    short = " · ".join(reasons[:2]) or "Research gates met; review the complete evidence and option risks."
    levels = "".join(
        "<div><span>" + label + "</span><strong>" + text(money(row.get(key))) + "</strong></div>"
        for label, key in [
            ("Stock trigger", "confirmation_trigger"),
            ("Invalidation", "invalidation"),
            ("2R reference", "target_zone_reference"),
        ]
    )
    st.html(
        '<article class="ae-opportunity '
        + tone
        + '"><div class="ae-card-top"><span class="ae-rank">'
        + f"{int(row.get('rank', 0)):02d}"
        + '</span><span class="ae-tag '
        + status
        + '">'
        + text(decision)
        + '</span></div><div class="ae-stock-name"><h3>'
        + text(row.get("symbol"))
        + '</h3><span class="ae-direction '
        + tone
        + '">'
        + text(row.get("option_bias", "WAIT"))
        + ' research</span></div><p class="ae-company">'
        + text(row.get("company") or row.get("sector") or "NSE stock options")
        + '</p><div class="ae-score-line"><span>Evidence score</span><strong>'
        + f"{score:.0f}"
        + '<small>/100</small></strong></div><div class="ae-score-track" role="meter" aria-label="Evidence score, not profit probability" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'
        + str(min(100, max(0, score)))
        + '"><span style="width:'
        + str(min(100, max(0, score)))
        + '%"></span></div><div class="ae-card-meta">Tier '
        + text(row.get("quality", "—"))
        + " · "
        + f"{float(row.get('evidence_coverage_pct') or 0):.0f}"
        + '% evidence coverage</div><div class="ae-card-levels">'
        + levels
        + '</div><p class="ae-card-reason">'
        + text(short)
        + "</p></article>"
    )
    if reasons:
        with st.expander("Why " + str(row.get("symbol")) + " is waiting"):
            for reason in reasons:
                st.write("• " + reason)
