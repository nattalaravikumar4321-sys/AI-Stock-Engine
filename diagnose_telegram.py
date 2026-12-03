"""Run locally: prints safe Telegram setup status; never sends a message or prints secrets."""

import json

from notifications import TelegramNotifier, diagnose_telegram


def main():
    try:
        result = diagnose_telegram(TelegramNotifier())
    except Exception:
        result = {
            "status": "LOCAL_SETTINGS_ERROR",
            "note": "Local Telegram settings could not be read. Raw error hidden to protect credentials.",
        }
    print(json.dumps(result, indent=2))
    return 0 if result.get("token_valid") else 1


if __name__ == "__main__":
    raise SystemExit(main())
