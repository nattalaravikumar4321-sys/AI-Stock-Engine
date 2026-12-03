# Phone and in-app alerts

Alerts use no capital budget and recommend no quantity. You decide sizing and actual trades externally. The global maximum is three unique stocks per IST trading day, not three per refresh. A qualifying alert needs fresh cash/option quotes, complete four-timeframe evidence, a confirmed trigger and source/risk checks. Quiet days can have zero alerts.

## Telegram setup on your PC

1. Open Telegram and contact the official [@BotFather](https://t.me/BotFather). Use `/newbot`, choose its name and keep its token private.
2. Open your new bot in Telegram and send `/start`.
3. In the local dashboard, Settings & Alerts, enter the bot token in its password field and save it. You can save the token first while leaving chat ID blank; existing settings are retained.
4. Click “Find my bot chat IDs after I send /start”. Copy your own chat ID into the local chat-ID field and save. Confirm the destination belongs to you.
5. Enable in-app alerts and Telegram delivery, save preferences and click “Send a Telegram setup test to my configured chat”. Allow notifications for Telegram and this chat on your phone.
6. Run a full live research refresh, or install the local scheduler below. Check delivery status in Settings & Alerts.

The token/chat ID are stored in local `.env`, excluded from release artifacts. Never paste either token or token-bearing URLs into ChatGPT. No actual phone test was performed during development. Telegram usage follows the [official bot documentation](https://core.telegram.org/bots/features#botfather) and [sendMessage API](https://core.telegram.org/bots/api#sendmessage).

## Troubleshoot discovery in 4.0.2

The earlier 4.0.1 chat lookup returned “No chat IDs” for every error. That message did not establish that the token worked or that no message existed. Upgrade the complete application, preserving .env/data, and open Settings & Alerts.

The page separately shows whether a bot token/chat ID was saved. Click **Check Telegram connection (no messages sent)**. The diagnostic authenticates the saved token, displays the exact bot username and checks webhook/chat-update status. Use **Open my verified bot in Telegram**, send a NEW `/start` there, then repeat discovery. Fields clear after saving for privacy; blank fields retain the existing local values. The token stored in the local .env takes precedence over a stale inherited Telegram environment variable.

| Status | What it means / next step |
|---|---|
| TOKEN_MISSING | Enter and save the bot token locally first |
| TOKEN_FORMAT_INVALID | Recopy the complete token only, including numbers and colon |
| TOKEN_REJECTED / TOKEN_OR_ENDPOINT_REJECTED | Telegram did not accept the saved credential; check the current token from BotFather |
| NETWORK_ERROR / TIMEOUT | Check this PC's network/TLS/firewall/proxy route to api.telegram.org; not proof of a bad token |
| WEBHOOK_ACTIVE | Another webhook integration is active; nothing was changed. Investigate it before removing it |
| POLLING_CONFLICT | Another integration/polling process conflicts with chat lookup |
| NO_CHAT_UPDATES | Token authenticated; send a NEW message to the exact displayed bot and recheck. Another consumer can take updates |
| CHAT_FOUND | Copy the intended chat ID, save, and send the explicit setup test |

You can also run `.\.venv\Scripts\python.exe diagnose_telegram.py` locally. It outputs status, public bot username and discovered chat IDs, with no token/message contents. Share the status and HTTP code for troubleshooting; never send credentials or token-bearing URLs. Connection checks do not place orders, send Telegram messages, alter webhooks, advance an update offset or require Zerodha/live market hours.

These checks follow the [official Telegram Bot API](https://core.telegram.org/bots/api#getme). Actual delivery is verified only by the explicit setup test and its arrival in your own chat.

## Automatic refreshes

After local setup/login/calendar verification, run from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_scheduler.ps1 -EnableTelegram
```

Tasks use explicit IST time offsets: 08:00 and 09:05 provisional reports, intraday every five minutes from 09:35, and 14:45 BTST research. Set your preferences in the app first; saved preferences override command-line notification switches. NSE calendar/session checks prevent alerts outside regular trading. Concurrent full app/scheduler research jobs are rejected by an OS-released local lock. A slow cycle can skip a scheduled refresh; this is not a subsecond execution system.

The Windows user must be logged in and the machine awake/online. Renew expired Zerodha tokens locally; the scheduler cannot bypass login. Task installation/execution must be verified on Windows; no scheduler was installed by this release process.

Remove tasks with:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_scheduler.ps1 -Remove
```

## In-app notification behavior

While the dashboard is open, a ten-second fragment polls local alert records, shows a notification toast and daily count. Detailed payloads and delivery status are in Settings & Alerts. An open Streamlit page is not phone push delivery when your computer is off. Telegram is the included phone-notification channel.

The durable outbox sends an alert once after claiming it transactionally. Old-session, closed-session and alerts older than two minutes expire. An ambiguous acknowledgement is not retried automatically; this avoids duplicate messages but may lose a notification. FAILED/UNKNOWN/SENDING records require local inspection; local records remain available. No guarantee of Telegram/network delivery is implied.

## Paper trial

The stock-alert channel and paper trial are separate opt-ins. Use DAILY_ROUTINE.md to arm the virtual trial and install `install_scheduler.ps1 -EnablePaperTrial -EnableTelegram` for both. The paper module does not require Telegram to simulate trades. Daily review ZIPs are local exports to share in this conversation; no automatic ChatGPT analysis or daily P&L Telegram broadcast is implied.
