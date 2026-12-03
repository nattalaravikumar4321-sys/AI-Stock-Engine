"""Shared modes, timestamp lineage, session calendar, safe errors and broker boundary."""

from __future__ import annotations

import json
import logging
import re
import time as clock
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
BASE = Path(__file__).resolve().parent


class Mode(StrEnum):
    OFFLINE_DEMO = "OFFLINE_DEMO"
    LIVE_READ_ONLY = "LIVE_READ_ONLY"
    REPLAY_BACKTEST = "REPLAY_BACKTEST"
    PAPER_SIM = "PAPER_SIM"


def timestamp(value=None):
    t = pd.Timestamp(value if value is not None else datetime.now(UTC))
    if pd.isna(t):
        raise InputError("Missing timestamp")
    return t.tz_localize(IST) if t.tzinfo is None else t


class InputError(ValueError):
    """Safe fixed local validation messages, distinct from arbitrary provider errors."""


def required_timestamp(value):
    """An observation/expiry must be supplied; only optional `now` may use the clock."""
    if value is None or pd.isna(value) or (isinstance(value, str) and not value.strip()):
        raise InputError("Required market timestamp is missing")
    return timestamp(value)


def safe_error(exc):
    """Never surface arbitrary upstream text which may contain token URLs."""
    if isinstance(exc, InputError):
        return str(exc)[:350]
    name = type(exc).__name__
    if name in ("TokenException", "PermissionException"):
        return "Authentication or permission failed. Run local login.py and check market-data subscription."
    if name in ("Timeout", "ReadTimeout", "ConnectionError", "NetworkException"):
        return "Market-data network request failed; retry later."
    return f"{name}: data request or validation failed. Check source health and input format."


class RedactionFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        message = re.sub(
            r'(?i)("(?:access_token|request_token|api_key|api_secret|telegram_bot_token|bot_token|authorization)"\s*:\s*")[^"]*',
            r"\1[REDACTED]",
            message,
        )
        message = re.sub(r"(?i)(authorization\s*[=:]\s*)(?:Bearer|token)\s+[^\s,]+", r"\1[REDACTED]", message)
        record.msg = re.sub(
            r"(?i)((?:access_token|request_token|api_key|api_secret|telegram_bot_token|bot_token|authorization)\s*[=:]\s*)[^\s&,]+",
            r"\1[REDACTED]",
            message,
        )
        record.msg = re.sub(r"(?i)(https?://api\.telegram\.org/bot)[^/\s\"]+", r"\1[REDACTED]", record.msg)
        record.args = ()
        record.exc_info = None
        return True


def log_event(event, **fields):
    directory = BASE / "data"
    directory.mkdir(exist_ok=True)
    logger = logging.getLogger("ai_stock_engine")
    if not logger.handlers:
        handler = logging.FileHandler(directory / "engine.jsonl", encoding="utf-8")
        handler.addFilter(RedactionFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    logger.info(
        json.dumps({"timestamp_utc": datetime.now(UTC).isoformat(), "event": event, **fields}, default=str)
    )


@dataclass(frozen=True)
class Calendar:
    """User-imported official regular-session calendar. No guessed holiday list."""

    start: date | None = None
    end: date | None = None
    holidays: frozenset[date] = field(default_factory=frozenset)
    source: str = "WEEKDAY_APPROXIMATION — UNVERIFIED"

    def verified(self, day):
        return self.start is not None and self.end is not None and self.start <= day <= self.end

    def trading_day(self, day):
        return day.weekday() < 5 and day not in self.holidays

    def session_open(self, now=None, require_verified=True):
        t = timestamp(now).tz_convert(IST)
        return (
            (not require_verified or self.verified(t.date()))
            and self.trading_day(t.date())
            and time(9, 15) <= t.time() < time(15, 30)
        )

    def previous_session(self, day, include=False):
        result = day if include else day - timedelta(days=1)
        for _ in range(370):
            if self.trading_day(result):
                return result
            result -= timedelta(days=1)
        raise InputError("No session found")

    @classmethod
    def load(cls, path=None):
        p = Path(path or BASE / "data/calendar.json")
        if not p.exists():
            return cls()
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data):
        start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
        if start > end or not str(data.get("source", "")).startswith("https://www.nseindia.com/"):
            raise InputError("Calendar needs date coverage and an official NSE source URL")
        holidays = frozenset(date.fromisoformat(d) for d in data["holidays"])
        if any(d < start or d > end for d in holidays):
            raise InputError("Holiday outside calendar coverage")
        return cls(start, end, holidays, data["source"])


def lineage(symbol, token, source, observed_at, now=None, max_age_seconds=120, calendar=None):
    current = timestamp(now).tz_convert(UTC)
    t = timestamp(observed_at).tz_convert(UTC) if observed_at is not None else None
    age = (current - t).total_seconds() if t is not None else None
    fresh = age is not None and 0 <= age <= max_age_seconds
    return dict(
        symbol=symbol,
        instrument_token=token,
        exchange="NSE",
        timestamp_utc=t.isoformat() if t is not None else None,
        timestamp_ist=t.tz_convert(IST).isoformat() if t is not None else None,
        source=source,
        retrieved_at_utc=current.isoformat(),
        freshness="FRESH" if fresh else "STALE_OR_MISSING",
        session_date=t.tz_convert(IST).date().isoformat() if t is not None else None,
        status="OK" if fresh else "DATA UNAVAILABLE",
        missing_reason=None if fresh else "Missing, future or stale source timestamp",
    )


def completed_daily(candles, now=None, calendar=None):
    frame = pd.DataFrame(candles).copy()
    if frame.empty or "date" not in frame:
        raise InputError("No dated candles")
    cal = calendar or Calendar.load()
    current = timestamp(now).tz_convert(IST)
    dates = frame["date"].map(required_timestamp).map(lambda x: x.tz_convert(IST))
    mask = dates.map(
        lambda d: (
            cal.trading_day(d.date())
            and (d.date() < current.date() or (d.date() == current.date() and current.time() >= time(15, 30)))
        )
    )
    return frame[mask].reset_index(drop=True)


class ReadOnlyKite:
    """Allowlist exposed market-data calls. SDK order methods never escape this facade."""

    METHODS = frozenset({"profile", "ltp", "quote", "ohlc", "instruments", "historical_data"})

    def __init__(self, client):
        self.__client = client
        self.__last = 0.0

    def __getattr__(self, name):
        if name not in self.METHODS:
            raise AttributeError("Only read-only market-data methods are available")
        method = getattr(self.__client, name)

        def call(*args, **kwargs):
            if name == "historical_data":
                # Kite's SDK formats only exact datetime.datetime objects. A
                # pandas Timestamp otherwise reaches HTTP with an offset and
                # fractional seconds, outside the endpoint's accepted format.
                positional = list(args)
                kwargs = kwargs.copy()
                for index, key in ((1, "from_date"), (2, "to_date")):
                    if len(positional) > index:
                        positional[index] = (
                            required_timestamp(positional[index])
                            .tz_convert(IST)
                            .strftime("%Y-%m-%d %H:%M:%S")
                        )
                    elif key in kwargs:
                        kwargs[key] = (
                            required_timestamp(kwargs[key]).tz_convert(IST).strftime("%Y-%m-%d %H:%M:%S")
                        )
                args = tuple(positional)
            for attempt in range(3):
                clock.sleep(max(0, 0.36 - (clock.monotonic() - self.__last)))
                self.__last = clock.monotonic()
                try:
                    return method(*args, **kwargs)
                except Exception as exc:
                    log_event("source_failure", method=name, error_type=type(exc).__name__, attempt=attempt)
                    retryable = getattr(exc, "code", None) in (429, 500, 502, 503, 504) or type(
                        exc
                    ).__name__ in ("Timeout", "ReadTimeout", "ConnectionError", "NetworkException")
                    if not retryable or attempt == 2:
                        raise
                    clock.sleep(2**attempt)

        return call
