import json

import pytest
import requests

from notifications import TelegramNotifier, diagnose_telegram, valid_bot_token

TOKEN = "123456789:" + "A" * 35  # Synthetic credential, no real bot.


class Response:
    def __init__(self, code, data):
        self.status_code, self.data = code, data

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class Session:
    def __init__(self, values):
        self.values = list(values)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url.rsplit("/", 1)[-1], kwargs))
        item = self.values.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def success_updates(updates):
    return Session(
        [
            Response(200, {"ok": True, "result": {"is_bot": True, "username": "example_test_bot"}}),
            Response(200, {"ok": True, "result": {"url": ""}}),
            Response(200, {"ok": True, "result": updates}),
        ]
    )


def test_token_missing_or_incomplete_never_contacts_api():
    session = Session([])
    assert diagnose_telegram(TelegramNotifier("", "", session))["status"] == "TOKEN_MISSING"
    assert (
        diagnose_telegram(TelegramNotifier("123456789:incomplete", "", session))["status"]
        == "TOKEN_FORMAT_INVALID"
    )
    assert not session.calls
    assert valid_bot_token(TOKEN)
    assert not valid_bot_token("Use this token: " + TOKEN)


@pytest.mark.parametrize(
    "code,status",
    [
        (401, "TOKEN_REJECTED"),
        (404, "TOKEN_OR_ENDPOINT_REJECTED"),
        (409, "POLLING_CONFLICT"),
        (429, "RATE_LIMITED"),
        (403, "API_REJECTED"),
        (503, "API_REJECTED"),
    ],
)
def test_http_failures_have_safe_distinct_statuses(code, status):
    session = Session([Response(code, {"ok": False, "error_code": code, "description": "SECRET " + TOKEN})])
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", session))
    assert result["status"] == status and result["http_status"] == code
    assert TOKEN not in json.dumps(result) and "SECRET" not in json.dumps(result)


@pytest.mark.parametrize(
    "error,status",
    [
        (requests.Timeout("secret " + TOKEN), "TIMEOUT"),
        (requests.ConnectionError("https://api.telegram.org/bot" + TOKEN + "/getMe"), "NETWORK_ERROR"),
        (RuntimeError(TOKEN), "CHECK_FAILED"),
    ],
)
def test_network_failure_does_not_expose_credential(error, status):
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", Session([error])))
    assert result["status"] == status and TOKEN not in json.dumps(result)


def test_webhook_is_reported_without_changing_or_revealing_it():
    session = Session(
        [
            Response(200, {"ok": True, "result": {"is_bot": True, "username": "testbot"}}),
            Response(200, {"ok": True, "result": {"url": "https://private.example/hook?secret=PRIVATE"}}),
        ]
    )
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", session))
    assert result["status"] == "WEBHOOK_ACTIVE" and result["token_valid"]
    assert "PRIVATE" not in json.dumps(result) and "private.example" not in json.dumps(result)
    assert [name for name, _ in session.calls] == ["getMe", "getWebhookInfo"]


def test_empty_updates_distinct_from_auth_failure_and_bot_name_visible():
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", success_updates([])))
    assert result["status"] == "NO_CHAT_UPDATES"
    assert result["bot_username"] == "@example_test_bot" and result["token_valid"]


def test_discovery_returns_only_chat_ids_and_types_not_message_contents():
    session = success_updates(
        [
            {
                "message": {
                    "chat": {"id": 1234, "type": "private", "first_name": "PRIVATE_NAME"},
                    "text": "PRIVATE_MESSAGE " + TOKEN,
                }
            },
            {"my_chat_member": {"chat": {"id": -1005, "type": "supergroup"}}},
            {"message": {"chat": {"id": 1234, "type": "private"}}},
        ]
    )
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", session))
    assert result["status"] == "CHAT_FOUND" and len(result["chats"]) == 2
    assert result["chats"][0] == {"chat_id": "1234", "type": "private"}
    assert "PRIVATE_" not in json.dumps(result) and TOKEN not in json.dumps(result)
    assert all(options["allow_redirects"] is False for _, options in session.calls)


@pytest.mark.parametrize("body", [ValueError("secret " + TOKEN), [], {"ok": True, "result": None}])
def test_malformed_provider_response_fails_safely(body):
    result = diagnose_telegram(TelegramNotifier(TOKEN, "", Session([Response(200, body)])))
    assert result["status"] == "INVALID_RESPONSE" and TOKEN not in json.dumps(result)


def test_saved_local_token_wins_over_stale_environment(tmp_path, monkeypatch):
    import notifications

    monkeypatch.setattr(notifications, "BASE", tmp_path)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "STALE_ENVIRONMENT")
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN='" + TOKEN + "'\nTELEGRAM_CHAT_ID='1234'\n")
    notifier = TelegramNotifier()
    assert notifier.token == TOKEN and notifier.chat_id == "1234"
    assert TelegramNotifier(" " + TOKEN + " ", " 5678 ").chat_id == "5678"


def test_dashboard_save_clears_secret_and_discovery_explains_empty(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    import contracts
    import notifications
    import research_service

    monkeypatch.setattr(contracts, "BASE", tmp_path)
    monkeypatch.setattr(notifications, "BASE", tmp_path)
    monkeypatch.setattr(research_service, "STATE", tmp_path / "research.json")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(
        notifications,
        "diagnose_telegram",
        lambda notifier: {
            "status": "NO_CHAT_UPDATES",
            "token_valid": True,
            "bot_username": "@example_test_bot",
            "chats": [],
            "note": "Token is valid; send a new /start to the exact bot.",
        },
    )
    path = Path(__file__).resolve().parents[1] / "dashboard.py"
    app = AppTest.from_file(str(path), default_timeout=30).run()
    app.sidebar.radio[0].set_value("Settings").run()
    app.text_input(key="telegram_token_input").set_value(TOKEN).run()
    next(b for b in app.button if b.label == "Save Telegram settings locally").click().run()
    assert not app.exception
    assert app.text_input(key="telegram_token_input").value == ""
    assert TOKEN in (tmp_path / ".env").read_text()
    next(b for b in app.button if b.label == "Check Telegram connection (no messages sent)").click().run()
    assert not app.exception
    assert any("Token is valid" in str(item.value) for item in app.info)
    assert TOKEN not in str([item.value for item in app.success])


def test_command_line_never_prints_raw_settings_exception(monkeypatch, capsys):
    import diagnose_telegram as command

    def broken():
        raise RuntimeError(TOKEN)

    monkeypatch.setattr(command, "TelegramNotifier", broken)
    assert command.main() == 1
    output = capsys.readouterr().out
    assert TOKEN not in output and json.loads(output)["status"] == "LOCAL_SETTINGS_ERROR"


def test_setup_send_explains_chat_failure_without_returning_raw_provider_text():
    class SendSession:
        def post(self, *args, **kwargs):
            return Response(400, {"ok": False, "description": "chat not found " + TOKEN})

    result = TelegramNotifier(TOKEN, "1234", SendSession()).send(
        {"symbol": "SETUP TEST", "direction": "NO SIGNAL"}
    )
    assert result["status"] == "REJECTED" and result["http_status"] == 400
    assert TOKEN not in json.dumps(result)
