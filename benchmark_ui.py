"""Readable strategy comparison; no account writes or strategy activation."""
from pathlib import Path

CAPABILITIES = [
    {"Area": "Bullish and bearish stock options", "Current engine": "CALL and PUT paths; completed charts, market/sector, OI and option checks", "Next evidence": "Verify both directions in actual forward paper results"},
    {"Area": "Reference NIFTY opening-range strategy", "Current engine": "Stock options only; index options intentionally excluded", "Next evidence": "Exact reference rules and independent replay needed; no copied strategy activated"},
    {"Area": "Daily activity", "Current engine": "Minimum 1 observed fill, preferred target 3; observation candidate when no fill", "Next evidence": "Track missed minima and distinguish data failures from rejected setups"},
    {"Area": "Realistic paper accounting", "Current engine": "Subsequent ask fills, bid exits, whole lots, depth, fees and adverse slippage", "Next evidence": "Local quote/feed continuity and current broker tariff reconciliation"},
    {"Area": "Targets and risk", "Current engine": "20% premium stop, one active 40% target, stock exits and scheduled flatten", "Next evidence": "Separate Target 1/Target 2 strategy and configurable loss budgets need validation"},
    {"Area": "Learning and benchmarking", "Current engine": "Journal; CALL/PUT, regime, setup, phase and admission comparisons", "Next evidence": "Historical option data and independent labels for false signals/missed opportunities"},
    {"Area": "December production", "Current engine": "Local single-user live monitoring and paper simulation", "Next evidence": "Windows acceptance, recovery drills, forward evidence and operational review; real orders disabled"},
]


def render_strategy_review(st):
    st.header("Strategy review & launch progress")
    st.info("The reference screenshots show two selected paper exits before costs. They do not establish the strategy's full rules, overall win rate or reliability.")
    st.dataframe(CAPABILITIES, hide_index=True, width="stretch")
    st.subheader("What the reference suggests")
    st.write("One NIFTY PUT example uses an opening-range breakdown, VWAP and a volatility filter. One TATASTEEL PUT example shows downside momentum, volume and yesterday's low. These are observable clues; exact calculations, data timing and the complete trade history are unavailable.")
    st.warning("The stock example warns that one lot exceeds its stated risk limit, then leaves it to the operator. Our project should reject a trade that breaches an explicitly configured limit. It should not copy that override or infer a ₹5,000 limit from someone else's screenshot.")
    st.caption("Current thresholds remain hypotheses. Qualified and exploratory outcomes stay separate, and real broker orders remain disabled.")
    st.subheader("Delivery milestones")
    st.dataframe([
        {"Window": "23–27 Nov", "Focus": "Renew verified dates; correct prospective STT; capture actual forward fills, blockers, costs and daily reviews", "Gate": "24 Nov is a holiday; no simulated holiday session"},
        {"Window": "30 Nov–4 Dec", "Focus": "Reconcile exported results; replay frozen strategy hypotheses using point-in-time option quotes", "Gate": "No training on the final test period; do not tune to one profitable day"},
        {"Window": "7–11 Dec", "Focus": "Windows restart, lost-token, missing-quote and unresolved-exit recovery drills", "Gate": "No duplicate entries; documented support and operational acceptance"},
        {"Window": "December review", "Focus": "Assess readiness for live monitoring and paper deployment", "Gate": "Evidence-based decision; no automatic real-money promotion"},
    ], hide_index=True, width="stretch")
    report = Path(__file__).with_name("STRATEGY_REVIEW_2026_11_23.md")
    if report.exists():
        st.download_button("Download implementation review & roadmap", report.read_text(encoding="utf-8"), report.name, "text/markdown")
