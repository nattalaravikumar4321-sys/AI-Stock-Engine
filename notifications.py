"""Opt-in Telegram delivery from local settings. Never log bot credentials or raw URLs."""

from __future__ import annotations

import os
import re

import requests
from dotenv import dotenv_values

from contracts import BASE


def alert_text(payload):
    option = payload.get("option_evidence") or {}
    return "\n".join(
        [
            f"AI Stock Engine · {payload['symbol']} · {payload['direction']}",
            f"Research: {payload.get('setup_type')} | score {payload.get('score')} (not probability)",
            f"Conditional spot trigger: {payload.get('confirmation_trigger')} | invalidation: {payload.get('invalidation')}",
            f"2R spot reference: {payload.get('target_zone_reference')}",
            f"Option research: {option.get('tradingsymbol', 'unavailable')} | lot {option.get('lot_size')} | bid/ask {option.get('bid')}/{option.get('ask')}",
            f"Quote: {option.get('quote_timestamp')} | spread {option.get('spread_pct')}%",
            f"As of: {payload.get('as_of_utc')}",
            "Capital/position size/actual trade: your decision. No quantity suggested. Read-only; not a guaranteed outcome.",
        ]
    )


class TelegramNotifier:
    def __init__(self, token=None, chat_id=None, session=None):
        local = dotenv_values(BASE / ".env")
        self.token = _setting(
            token if token is not None else local.get("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
        )
        self.chat_id = _setting(
            chat_id if chat_id is not None else local.get("TELEGRAM_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID")
        )
        self.session = session or requests.Session()

    @property
    def configured(self):
        return bool(self.token and self.chat_id)

    def send(self, payload):
        if not self.configured:
            return {"status": "NOT_CONFIGURED"}
        return self.send_text(alert_text(payload))

    def send_text(self, message):
        if not self.configured:
            return {"status": "NOT_CONFIGURED"}
        try:
            response = self.session.post(
                "https://api.telegram.org/bot" + self.token + "/sendMessage",
                json={"chat_id": self.chat_id, "text": str(message)[:4000], "disable_web_page_preview": True},
                timeout=15,
            )
            if response.status_code == 429:
                return {"status": "RETRY_LATER", "note": "Telegram rate limit; do not spam retries"}
            if response.status_code in (400, 401, 403, 404):
                notes = {
                    400: "Check the saved chat ID; open your exact bot and send /start first.",
                    401: "Telegram rejected the saved token. Run the connection check.",
                    403: "Bot access to the destination chat was denied. Check that the bot is started and not blocked.",
                    404: "Telegram did not recognize the saved bot API address. Run the connection check.",
                }
                return {
                    "status": "REJECTED",
                    "http_status": response.status_code,
                    "note": notes[response.status_code],
                }
            response.raise_for_status()
            body = response.json()
            if body.get("ok") is not True:
                return {"status": "REJECTED", "note": "Check bot/chat settings locally"}
            return {"status": "SENT", "message_id": body.get("result", {}).get("message_id")}
        except requests.Timeout:
            return {
                "status": "UNKNOWN",
                "note": "Delivery acknowledgement unknown; automatic duplicate retry disabled",
            }
        except Exception:
            return {
                "status": "FAILED",
                "note": "Telegram request failed; raw exception suppressed to protect bot credentials",
            }


def _setting(value):
    return str(value or "").strip().strip("\"'")


def valid_bot_token(value):
    # Structural check only; getMe determines actual authentication.
    return bool(re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{20,128}", _setting(value)))


def _telegram_get(notifier, method):
    try:
        response = notifier.session.get(
            "https://api.telegram.org/bot" + notifier.token + "/" + method,
            timeout=12,
            allow_redirects=False,
        )
        code = int(response.status_code)
        try:
            body = response.json()
        except (ValueError, TypeError):
            return {
                "status": "INVALID_RESPONSE",
                "http_status": code,
                "note": "Telegram returned an unreadable response. Check local network/proxy access.",
            }, None
        if not isinstance(body, dict):
            return {
                "status": "INVALID_RESPONSE",
                "http_status": code,
                "note": "Unexpected Telegram response structure.",
            }, None
        error = body.get("error_code")
        if code == 401 or error == 401:
            return {
                "status": "TOKEN_REJECTED",
                "http_status": code,
                "note": "Telegram rejected the saved token. Save the complete current BotFather token locally.",
            }, None
        if code == 404 or error == 404:
            return {
                "status": "TOKEN_OR_ENDPOINT_REJECTED",
                "http_status": code,
                "note": "Telegram did not recognize the saved bot API address. Recopy the complete current token without surrounding text.",
            }, None
        if code == 409 or error == 409:
            return {
                "status": "POLLING_CONFLICT",
                "http_status": code,
                "note": "Another bot integration or polling process conflicts with chat discovery. Check webhook status and other bot software.",
            }, None
        if code == 429 or error == 429:
            return {
                "status": "RATE_LIMITED",
                "http_status": code,
                "note": "Telegram rate limit. Wait before checking again.",
            }, None
        if code >= 400 or body.get("ok") is not True:
            return {
                "status": "API_REJECTED",
                "http_status": code,
                "note": "Telegram rejected this setup check; raw provider text is hidden.",
            }, None
        return None, body.get("result")
    except requests.Timeout:
        return {
            "status": "TIMEOUT",
            "note": "Telegram did not respond in time. Check internet access and retry once later.",
        }, None
    except requests.RequestException:
        return {
            "status": "NETWORK_ERROR",
            "note": "This PC could not complete the Telegram connection. Check DNS, firewall, proxy and TLS access to api.telegram.org.",
        }, None
    except Exception:
        return {
            "status": "CHECK_FAILED",
            "note": "Setup check failed. Raw exception hidden to protect credentials.",
        }, None


def diagnose_telegram(notifier):
    """Read-only setup checks. Return fixed messages, public bot username and chat IDs only."""
    result = {"token_saved": bool(notifier.token), "chat_id_saved": bool(notifier.chat_id), "chats": []}
    if not notifier.token:
        return {
            **result,
            "status": "TOKEN_MISSING",
            "note": "No saved token was found. Enter it locally and click Save Telegram settings locally first.",
        }
    if not valid_bot_token(notifier.token):
        return {
            **result,
            "status": "TOKEN_FORMAT_INVALID",
            "note": "Saved token format is incomplete or contains extra text/whitespace. Copy only the full numbers:characters token from BotFather.",
        }
    error, bot = _telegram_get(notifier, "getMe")
    if error:
        return {**result, "stage": "getMe", **error}
    if not isinstance(bot, dict) or bot.get("is_bot") is not True:
        return {
            **result,
            "status": "INVALID_RESPONSE",
            "stage": "getMe",
            "note": "Bot identity could not be verified from the response.",
        }
    username = bot.get("username")
    if isinstance(username, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", username):
        result["bot_username"] = "@" + username
    result["token_valid"] = True
    error, webhook = _telegram_get(notifier, "getWebhookInfo")
    if error:
        return {**result, "stage": "getWebhookInfo", **error}
    if not isinstance(webhook, dict):
        return {**result, "status": "INVALID_RESPONSE", "note": "Webhook status unavailable."}
    result["webhook_active"] = bool(webhook.get("url"))
    if result["webhook_active"]:
        return {
            **result,
            "status": "WEBHOOK_ACTIVE",
            "note": "A webhook is active, so getUpdates chat lookup cannot be used. No webhook was changed. Inspect the other bot integration before removing it.",
        }
    error, updates = _telegram_get(notifier, "getUpdates")
    if error:
        return {**result, "stage": "getUpdates", **error}
    if not isinstance(updates, list):
        return {**result, "status": "INVALID_RESPONSE", "note": "Unexpected chat-update structure."}
    chats = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        for field in ("message", "edited_message", "channel_post", "my_chat_member"):
            item = update.get(field)
            chat = item.get("chat") if isinstance(item, dict) else None
            if not isinstance(chat, dict):
                continue
            ident = str(chat.get("id", ""))
            if re.fullmatch(r"-?[0-9]+", ident):
                chats[ident] = {
                    "chat_id": ident,
                    "type": chat.get("type")
                    if chat.get("type") in ("private", "group", "supergroup", "channel")
                    else "unknown",
                }
    result["chats"] = list(chats.values())
    if result["chats"]:
        return {
            **result,
            "status": "CHAT_FOUND",
            "note": "Copy your intended chat ID into the local field, save, then send the explicit setup test.",
        }
    return {
        **result,
        "status": "NO_CHAT_UPDATES",
        "note": "Token is valid. Open the exact bot username shown above, send a NEW /start message, then check again. Another polling app may consume updates.",
    }


def local_chat_choices(notifier):
    """Compatibility API; new UI uses diagnose_telegram to distinguish empty from failed."""
    return diagnose_telegram(notifier)["chats"]
