from copy import deepcopy
from datetime import date

import pytest

from contracts import Calendar, InputError
from premium_objective import premium_scenario, quoted_premium_scenario
from risk import Costs

NOW = "2026-11-13 10:30+05:30"
CAL = Calendar(date(2026, 1, 1), date(2026, 12, 31), source="https://www.nseindia.com/calendar")
ZERO = Costs(0, 0, 0, 0, 0, 0, 0)


def quote():
    return dict(
        tradingsymbol="TEST26NOV100CE",
        option_type="CE",
        expiry="2026-11-26",
        bid=49.9,
        ask=50,
        lot_size=250,
        bid_qty=500,
        ask_qty=500,
        volume=10000,
        oi=10000,
        quote_timestamp=NOW,
        spot_timestamp=NOW,
        assessment="REVIEW",
    )


def test_ten_points_is_not_a_constant_percentage_or_prediction():
    for entry, pct in [(4, 250), (50, 20), (150, 100 / 15)]:
        r = premium_scenario(entry, 10, lot_size=250, costs=ZERO)
        assert r["required_premium_move_pct"] == pytest.approx(pct)
        assert r["gross_target_pnl"] == 2500
        assert r["estimated_net_target_pnl"] == 2500
        assert r["conditional_break_even_win_rate_pct"] is None
        assert r["estimated_net_reward_risk"] is None


def test_reward_risk_and_cost_adjusted_breakeven():
    r = premium_scenario(50, 10, 30, 250, ZERO)
    assert r["estimated_stop_loss"] == 5000
    assert r["estimated_net_reward_risk"] == 0.5
    assert r["conditional_break_even_win_rate_pct"] == pytest.approx(200 / 3)
    charged = premium_scenario(50, 10, 30, 250)
    assert charged["estimated_net_target_pnl"] < 2500
    assert charged["estimated_stop_loss"] > 5000
    assert charged["conditional_break_even_win_rate_pct"] > 200 / 3
    assert charged["full_premium_and_entry_fee_at_risk"] > 12500


def test_tiny_target_can_be_uneconomic_and_never_has_a_win_probability():
    r = premium_scenario(50, 0.05, 40, 1)
    assert r["estimated_net_target_pnl"] < 0
    assert r["conditional_break_even_win_rate_pct"] is None
    assert "costs" in r["reasons"][0]


@pytest.mark.parametrize(
    "entry,points,stop,lot",
    [
        (0, 10, None, 1),
        (50, 0, None, 1),
        (float("nan"), 10, None, 1),
        (50, float("inf"), None, 1),
        (50, 10, 50, 1),
        (50, 10, -1, 1),
        (50, 10, float("nan"), 1),
        (50, 10, None, 1.5),
        (None, 10, None, 1),
    ],
)
def test_invalid_inputs(entry, points, stop, lot):
    with pytest.raises(InputError):
        premium_scenario(entry, points, stop, lot)


def test_quote_checks_require_live_session_depth_and_fresh_spot_without_mutation():
    q = quote()
    original = deepcopy(q)
    r = quoted_premium_scenario(q, 10, 40, ZERO, NOW, CAL)
    assert r["scenario"]["target_bid_reference"] == 60
    assert q == original
    for key, value in [
        ("quote_timestamp", "2026-11-13 10:20+05:30"),
        ("spot_timestamp", None),
        ("bid_qty", 0),
        ("assessment", "WAIT"),
    ]:
        bad = {**q, key: value}
        result = quoted_premium_scenario(bad, 10, 40, ZERO, NOW, CAL)
        assert result["status"] == "WAIT" and result["scenario"] is None
    assert quoted_premium_scenario(q, now="2026-11-15 10:30+05:30", calendar=CAL)["status"] == "WAIT"
