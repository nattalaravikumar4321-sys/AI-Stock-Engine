import pytest

import morning_launcher as launcher


def test_existing_login_server_does_not_spawn_another_process(monkeypatch):
    opened = []
    monkeypatch.setattr(
        launcher, "dotenv_values", lambda path: {"KITE_REDIRECT_URL": "https://localhost:7180/"}
    )
    monkeypatch.setattr(launcher, "listening", lambda port: True)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(launcher, "spawn", lambda args: pytest.fail("Duplicate login server"))
    launcher.ensure_login()
    assert opened == ["https://localhost:7180/login"]


def test_launcher_refuses_nonlocal_login_addresses(monkeypatch):
    monkeypatch.setattr(
        launcher, "dotenv_values", lambda path: {"KITE_REDIRECT_URL": "https://outside.invalid:7180/"}
    )
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: pytest.fail("Nonlocal URL opened"))
    with pytest.raises(ValueError):
        launcher.ensure_login()


def test_existing_dashboard_is_reused_and_supervisor_is_started(monkeypatch):
    started, opened = [], []
    monkeypatch.setattr(launcher, "listening", lambda port: True)
    monkeypatch.setattr(launcher, "spawn", lambda args: started.append(args))
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(launcher, "ensure_login", lambda **kwargs: None)
    launcher.main()
    assert opened == ["http://127.0.0.1:8502"]
    assert len(started) == 1 and started[0][0].endswith("autopilot.py")
