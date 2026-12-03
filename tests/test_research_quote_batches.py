import pytest

from engine import ResearchMarketData


def test_quote_batches_keep_missing_quotes_missing_and_propagate_failures(monkeypatch):
    monkeypatch.setattr("contracts.clock.sleep", lambda seconds: None)
    class Broker:
        def __init__(self):
            self.calls = []
            self.fail = False

        def quote(self, keys):
            self.calls.append(len(keys))
            if self.fail and keys == ["200"]:
                raise ValueError("provider error")
            return {k: {"last_price": 1} for k in keys if k != "101"}
    broker = Broker()
    feed = ResearchMarketData(broker)
    keys = [str(i) for i in range(201)]
    result = feed.quote(keys + ["0"])
    assert broker.calls == [100, 100, 1]
    assert set(result) == set(keys) - {"101"}
    broker.fail = True
    with pytest.raises(ValueError, match="provider error"):
        feed.quote(*keys)
