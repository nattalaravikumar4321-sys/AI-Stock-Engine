import pytest

from live_feed import LiveFeedManager


def test_initial_state_is_stopped():
    feed = LiveFeedManager()
    state = feed.snapshot()
    assert state["status"] == "STOPPED"
    assert state["ticks"] == []


def test_start_requires_credentials():
    feed = LiveFeedManager()
    with pytest.raises(ValueError, match="API key or access token"):
        feed.start("", "", [{"instrument_token": 123}])


def test_start_requires_instruments():
    feed = LiveFeedManager()
    with pytest.raises(ValueError, match="at least one"):
        feed.start("key", "token", [])


def test_start_caps_selected_instruments():
    feed = LiveFeedManager()
    instruments = [{"instrument_token": i} for i in range(101)]
    with pytest.raises(ValueError, match="up to 100"):
        feed.start("key", "token", instruments)


def test_stop_is_safe_before_start():
    feed = LiveFeedManager()
    assert feed.stop()["status"] == "STOPPED"
