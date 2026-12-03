"""Premium-objective calculator presentation. Does not submit orders or edit trials."""

from user_ui import details
from contracts import InputError
from premium_objective import premium_scenario, quoted_premium_scenario


def render_premium_research(st, costs, quote=None, now=None, calendar=None):
    with st.expander("₹10 premium-move research", expanded=True):
        st.caption(
            "Study your chosen premium target before costs. This calculator does not predict a move or change alerts/paper exits."
        )
        points = st.number_input(
            "Desired option-premium points", min_value=0.05, value=10.0, key="move_points"
        )
        stop = st.number_input(
            "Research premium stop (0 = not specified)", min_value=0.0, value=0.0, key="move_stop"
        )
        if quote is None:
            st.info("Manual hypothetical example. These values are not market quotes.")
            entry = st.number_input(
                "Hypothetical entry premium ₹", min_value=0.05, value=50.0, key="move_entry"
            )
            lot = st.number_input(
                "Hypothetical quantity for arithmetic", min_value=1, value=1, key="move_lot"
            )
        if st.button("Calculate premium objective"):
            try:
                if quote is None:
                    result = premium_scenario(entry, points, stop or None, lot, costs)
                else:
                    result = quoted_premium_scenario(quote, points, stop or None, costs, now, calendar)
                details(st, result, "Premium objective estimate")
            except InputError as exc:
                st.error(str(exc))
