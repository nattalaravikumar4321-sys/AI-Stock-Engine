"""The automated suite is offline: accidental HTTP requests fail immediately."""

import pytest
import requests


@pytest.fixture(autouse=True)
def deny_external_http(monkeypatch):
    def denied(*a, **k):
        raise AssertionError("External HTTP forbidden in offline suite")

    monkeypatch.setattr(requests.sessions.Session, "request", denied)
