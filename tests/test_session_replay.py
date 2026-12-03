from copy import deepcopy

import pytest

from session_replay import replay_session, EXPLORATORY, QUALIFIED
from test_complete_research import valid_state, CAL, NOW


@pytest.mark.parametrize("policy", [QUALIFIED, EXPLORATORY])
def test_replay_drives_trial_and_separates_admission(policy):
    state = valid_state()
    state["historical_universe_verified"] = True
    state["timeframes"]["TEST"]["all_four_aligned"] = policy == QUALIFIED
    records = []
    for at, bid, ask in [(NOW, 10, 10.1), ("2026-11-13 10:31+05:30", 10, 10.1), ("2026-11-13 10:32+05:30", 15, 15.1)]:
        q = state["options"]["TEST"][0]
        q.update(quote_timestamp=at, spot_timestamp=at, bid=bid, ask=ask, underlying="TEST", source="Zerodha Kite quote")
        records.append({"as_of_utc": at, "state": deepcopy(state)})
    result = replay_session(records, CAL, policy)
    assert result["closed"] == 1 and result["open"] == result["pending"] == 0
    assert result["trades"][0]["classification"] == ("QUALIFIED" if policy == QUALIFIED else "EXPLORATORY")
    assert result["trades"][0]["recorded_charges"] > 0
    assert not replay_session(records[:1], CAL, policy)["trades"]
