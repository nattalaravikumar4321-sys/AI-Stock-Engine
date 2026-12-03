"""Read-only Zerodha WebSocket feed manager for the Intraday Engine tab.

No order APIs are called. The manager retains only the latest tick per token.
"""

from __future__ import annotations

from datetime import datetime
from threading import RLock
from typing import Any

from contracts import IST


class LiveFeedManager:
    def __init__(self):
        self._lock = RLock()
        self._ticker = None
        self._thread_started = False
        self._status = "STOPPED"
        self._message = "Live feed has not been started."
        self._ticks: dict[int, dict[str, Any]] = {}
        self._tokens: list[int] = []
        self._updated_at = None

    def snapshot(self):
        with self._lock:
            return {
                "status": self._status,
                "message": self._message,
                "ticks": [dict(v) for v in self._ticks.values()],
                "tokens": list(self._tokens),
                "updated_at": self._updated_at,
            }

    def start(self, api_key: str, access_token: str, instruments: list[dict]):
        if not api_key or not access_token:
            raise ValueError("Kite API key or access token is missing. Run login.py first.")
        if not instruments:
            raise ValueError("Select at least one NSE symbol to monitor.")
        tokens = [int(x["instrument_token"]) for x in instruments]
        if len(tokens) > 100:
            raise ValueError("The first release supports up to 100 selected symbols per feed.")
        with self._lock:
            if self._ticker is not None and self._status in {"CONNECTING", "CONNECTED"}:
                raise RuntimeError("A live feed is already running. Stop it before restarting.")
            self._ticks.clear()
            self._tokens = tokens
            self._status = "CONNECTING"
            self._message = "Connecting to Zerodha WebSocket..."
            self._updated_at = None

        try:
            from kiteconnect import KiteTicker

            ticker = KiteTicker(api_key, access_token)
            self._ticker = ticker

            def on_connect(ws, response):
                with self._lock:
                    self._status = "CONNECTED"
                    self._message = "WebSocket connected; waiting for market ticks."
                ws.subscribe(tokens)
                ws.set_mode(ws.MODE_FULL, tokens)

            def on_ticks(ws, ticks):
                now = datetime.now(IST).isoformat(timespec="seconds")
                with self._lock:
                    for tick in ticks:
                        token = int(tick.get("instrument_token", 0))
                        self._ticks[token] = {
                            "instrument_token": token,
                            "last_price": tick.get("last_price"),
                            "last_quantity": tick.get("last_quantity"),
                            "average_price": tick.get("average_price"),
                            "volume": tick.get("volume"),
                            "buy_quantity": tick.get("buy_quantity"),
                            "sell_quantity": tick.get("sell_quantity"),
                            "ohlc_open": (tick.get("ohlc") or {}).get("open"),
                            "ohlc_high": (tick.get("ohlc") or {}).get("high"),
                            "ohlc_low": (tick.get("ohlc") or {}).get("low"),
                            "ohlc_close": (tick.get("ohlc") or {}).get("close"),
                            "timestamp": str(tick.get("exchange_timestamp") or tick.get("timestamp") or ""),
                            "retrieved_at_ist": now,
                            "source": "Zerodha WebSocket",
                            "freshness": "TIMESTAMP_AVAILABLE — verify age"
                            if tick.get("exchange_timestamp") or tick.get("timestamp")
                            else "TIMESTAMP_MISSING",
                        }
                    self._updated_at = now
                    self._message = f"Received {len(ticks)} tick update(s)."

            def on_close(ws, code, reason):
                with self._lock:
                    self._status = "STOPPED"
                    self._message = f"WebSocket closed (code={code}). Restart locally if needed."

            def on_error(ws, code, reason):
                with self._lock:
                    self._status = "ERROR"
                    self._message = f"WebSocket error (code={code}). Check local login and connection."

            def on_reconnect(ws, attempts_count):
                with self._lock:
                    self._status = "RECONNECTING"
                    self._message = f"Connection interrupted; reconnect attempt {attempts_count}."

            def on_noreconnect(ws):
                with self._lock:
                    self._status = "ERROR"
                    self._message = "WebSocket could not reconnect. Stop and start the feed again."

            ticker.on_connect = on_connect
            ticker.on_ticks = on_ticks
            ticker.on_close = on_close
            ticker.on_error = on_error
            ticker.on_reconnect = on_reconnect
            ticker.on_noreconnect = on_noreconnect
            ticker.connect(threaded=True)
            return self.snapshot()
        except Exception:
            with self._lock:
                self._status = "ERROR"
                self._message = (
                    "Could not start WebSocket. Check authentication, network and Kite connection limits."
                )
            raise

    def stop(self):
        ticker = self._ticker
        if ticker is not None:
            try:
                ticker.close()
            finally:
                with self._lock:
                    self._ticker = None
                    self._status = "STOPPED"
                    self._message = "Live feed stopped by user."
        else:
            with self._lock:
                self._status = "STOPPED"
                self._message = "Live feed is stopped."
        return self.snapshot()
