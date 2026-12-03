"""Read-only NSE stock-options discovery and quote analysis for AI Stock Engine v0.9."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from math import erf, exp, isfinite, log, pi, sqrt
from typing import Any

import pandas as pd

from contracts import IST, Calendar, InputError, timestamp
from risk import validate_quote

IST_OFFSET = timedelta(hours=5, minutes=30)


def _as_date(value: Any) -> date | None:
    if value is None or pd.isna(value):
        return None
    try:
        return pd.Timestamp(value).date()
    except Exception:
        return None


def discover_stock_options(
    kite, underlying: str, today: date | None = None, expiry_offset: int = 0
) -> tuple[pd.DataFrame, date]:
    """Discover active NSE stock CE/PE contracts for the nearest future expiry."""
    symbol = str(underlying).strip().upper()
    if not symbol:
        raise InputError("Underlying symbol is required.")
    today = today or datetime.now(IST).date()
    if expiry_offset not in (0, 1):
        raise InputError("Expiry selection must be near (0) or next (1)")
    equities = pd.DataFrame(kite.instruments("NSE"))
    if equities.empty or not {"tradingsymbol", "instrument_type", "exchange"}.issubset(equities.columns):
        raise InputError("No active NSE equity master to establish stock eligibility")
    eligible = equities[(equities["exchange"] == "NSE") & (equities["instrument_type"] == "EQ")]
    if symbol not in set(eligible["tradingsymbol"]):
        raise InputError("No active NSE stock underlying found; index contracts excluded")
    raw = kite.instruments("NFO")
    df = pd.DataFrame(raw)
    required = {
        "exchange",
        "name",
        "tradingsymbol",
        "instrument_token",
        "instrument_type",
        "expiry",
        "strike",
        "lot_size",
    }
    missing = required - set(df.columns)
    if missing:
        raise InputError(f"NFO instrument master missing fields: {sorted(missing)}")

    df["name"] = df["name"].fillna("").astype(str).str.strip().str.upper()
    df["instrument_type"] = df["instrument_type"].fillna("").astype(str).str.upper()
    df["expiry_date"] = pd.to_datetime(df["expiry"], errors="coerce").dt.date
    df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
    df["lot_size"] = pd.to_numeric(df["lot_size"], errors="coerce")
    df["instrument_token"] = pd.to_numeric(df["instrument_token"], errors="coerce")
    df = df[
        (df["exchange"].astype(str) == "NFO")
        & (df["name"] == symbol)
        & df["instrument_type"].isin(["CE", "PE"])
        & df["expiry_date"].notna()
        & (df["expiry_date"] >= today)
        & df["strike"].notna()
        & (df["strike"] > 0)
        & df["lot_size"].notna()
        & (df["lot_size"] > 0)
        & (df["lot_size"] % 1 == 0)
        & df["instrument_token"].notna()
    ].copy()
    if df.empty:
        raise InputError(f"No active NSE stock-option contracts found for {symbol}.")
    expiries = sorted(df["expiry_date"].unique())
    if len(expiries) <= expiry_offset:
        raise InputError("Next expiry not available")
    expiry = expiries[expiry_offset]
    selected = df[df["expiry_date"] == expiry].copy()
    selected["instrument_token"] = selected["instrument_token"].astype("int64")
    selected["lot_size"] = selected["lot_size"].astype("int64")
    selected = selected.drop_duplicates(subset=["tradingsymbol"])
    return selected.sort_values(["strike", "instrument_type"]).reset_index(drop=True), expiry


def select_near_atm_contracts(contracts: pd.DataFrame, spot: float, wings: int = 3) -> pd.DataFrame:
    """Select CE and PE strikes around spot, using strikes present in the master."""
    if not isinstance(contracts, pd.DataFrame) or contracts.empty:
        raise InputError("Option contract table is empty.")
    if not isinstance(spot, (int, float)) or not isfinite(spot) or spot <= 0:
        raise InputError("Underlying spot price must be positive.")
    if wings < 0 or wings > 10:
        raise InputError("wings must be between 0 and 10.")
    strikes = sorted(float(x) for x in contracts["strike"].dropna().unique())
    if not strikes:
        raise InputError("No valid option strikes found.")
    atm_idx = min(range(len(strikes)), key=lambda i: abs(strikes[i] - float(spot)))
    chosen = set(strikes[max(0, atm_idx - wings) : atm_idx + wings + 1])
    return contracts[contracts["strike"].astype(float).isin(chosen)].copy().reset_index(drop=True)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def _bs_price(spot: float, strike: float, t: float, rate: float, vol: float, kind: str) -> float:
    if t <= 0 or vol <= 0:
        return max(spot - strike, 0.0) if kind == "CE" else max(strike - spot, 0.0)
    d1 = (log(spot / strike) + (rate + 0.5 * vol * vol) * t) / (vol * sqrt(t))
    d2 = d1 - vol * sqrt(t)
    if kind == "CE":
        return spot * _norm_cdf(d1) - strike * exp(-rate * t) * _norm_cdf(d2)
    return strike * exp(-rate * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def _implied_volatility(
    price: float, spot: float, strike: float, t: float, rate: float, kind: str
) -> float | None:
    if (
        not all(isfinite(x) for x in (price, spot, strike, t, rate))
        or min(price, spot, strike) <= 0
        or t <= 0
    ):
        return None
    intrinsic = max(spot - strike, 0.0) if kind == "CE" else max(strike - spot, 0.0)
    if price < intrinsic:
        return None
    lo, hi = 0.01, 4.0
    try:
        if _bs_price(spot, strike, t, rate, hi, kind) < price:
            return None
        for _ in range(80):
            mid = (lo + hi) / 2
            if _bs_price(spot, strike, t, rate, mid, kind) < price:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2
    except (ValueError, OverflowError, ZeroDivisionError):
        return None


def _greeks(spot: float, strike: float, t: float, rate: float, iv: float, kind: str) -> dict:
    if t <= 0 or iv <= 0 or spot <= 0 or strike <= 0:
        return {"iv_pct": None, "delta": None, "gamma": None, "theta_per_day": None, "vega_per_1pct": None}
    d1 = (log(spot / strike) + (rate + 0.5 * iv * iv) * t) / (iv * sqrt(t))
    d2 = d1 - iv * sqrt(t)
    pdf = exp(-0.5 * d1 * d1) / sqrt(2 * pi)
    delta = _norm_cdf(d1) if kind == "CE" else _norm_cdf(d1) - 1
    gamma = pdf / (spot * iv * sqrt(t))
    theta_year = -(spot * pdf * iv) / (2 * sqrt(t))
    if kind == "CE":
        theta_year -= rate * strike * exp(-rate * t) * _norm_cdf(d2)
    else:
        theta_year += rate * strike * exp(-rate * t) * _norm_cdf(-d2)
    vega = spot * pdf * sqrt(t)
    return {
        "iv_pct": round(iv * 100, 2),
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "theta_per_day": round(theta_year / 365, 4),
        "vega_per_1pct": round(vega / 100, 4),
    }


def _timestamp_for_quote(q: dict) -> datetime | None:
    for key in ("exchange_timestamp", "timestamp", "last_trade_time"):
        value = q.get(key)
        if value is not None:
            try:
                ts = pd.Timestamp(value).to_pydatetime()
                if ts.tzinfo is None:
                    # Kite timestamps are exchange-local; interpret as IST.
                    from datetime import timezone

                    ts = ts.replace(tzinfo=timezone(IST_OFFSET))
                return ts
            except Exception:
                continue
    return None


def analyse_option_quotes(
    kite,
    contracts: pd.DataFrame,
    spot: float,
    expiry: date,
    now: datetime | None = None,
    risk_free_rate: float = 0.065,
) -> pd.DataFrame:
    """Fetch quotes and calculate liquidity diagnostics and indicative Black-Scholes Greeks."""
    if contracts.empty:
        return pd.DataFrame()
    explicit_now = now
    now = timestamp(now).tz_convert(IST).to_pydatetime()
    rows = []
    keys = [f"NFO:{s}" for s in contracts["tradingsymbol"].astype(str)]
    quotes = {}
    # Kite quote supports up to 500 instruments per request; our UI caps much lower.
    for start in range(0, len(keys), 400):
        quotes.update(kite.quote(keys[start : start + 400]) or {})

    if explicit_now is None:
        now = timestamp().tz_convert(IST).to_pydatetime()
    expiry_dt = datetime.combine(expiry, time(15, 30))
    if now.tzinfo is not None:
        expiry_dt = expiry_dt.replace(tzinfo=IST)
    t_years = max((expiry_dt - now).total_seconds(), 0) / (365.0 * 24 * 3600)

    for _, c in contracts.iterrows():
        key = f"NFO:{c['tradingsymbol']}"
        q = quotes.get(key, {}) or {}
        ltp = float(q.get("last_price") or 0)
        depth = q.get("depth") or {}
        buys = depth.get("buy") or []
        sells = depth.get("sell") or []
        bid = float((buys[0] or {}).get("price") or 0) if buys else 0.0
        ask = float((sells[0] or {}).get("price") or 0) if sells else 0.0
        bid_qty = int((buys[0] or {}).get("quantity") or 0) if buys else 0
        ask_qty = int((sells[0] or {}).get("quantity") or 0) if sells else 0
        mid = (bid + ask) / 2 if bid > 0 and ask >= bid else 0.0
        spread_pct = ((ask - bid) / mid * 100) if mid > 0 else None
        ts = _timestamp_for_quote(q)
        age_min = ((now - ts).total_seconds() / 60) if ts else None
        fresh = bool(age_min is not None and 0 <= age_min <= 2)
        price_for_iv = mid if mid > 0 else ltp
        iv = _implied_volatility(
            price_for_iv, float(spot), float(c["strike"]), t_years, risk_free_rate, str(c["instrument_type"])
        )
        greek = (
            _greeks(float(spot), float(c["strike"]), t_years, risk_free_rate, iv, str(c["instrument_type"]))
            if iv is not None
            else {"iv_pct": None, "delta": None, "gamma": None, "theta_per_day": None, "vega_per_1pct": None}
        )
        lot = int(c["lot_size"])
        premium_risk = ask * lot if ask > 0 else None
        # A transparent liquidity score, not a probability or trade signal.
        score = 0
        if spread_pct is not None:
            score += 3 if spread_pct <= 1.5 else 2 if spread_pct <= 3 else 0
        if int(q.get("volume") or 0) > 0:
            score += 1
        if int(q.get("oi") or 0) > 0:
            score += 1
        if bid_qty > 0 and ask_qty > 0:
            score += 1
        if fresh:
            score += 2
        reasons = validate_quote(
            dict(
                bid=bid,
                ask=ask,
                bid_qty=bid_qty,
                ask_qty=ask_qty,
                lot_size=lot,
                volume=q.get("volume"),
                oi=q.get("oi"),
                quote_timestamp=ts,
                expiry=str(expiry),
            ),
            now,
            require_session=False,
        )
        intrinsic = (
            max(spot - float(c["strike"]), 0)
            if c["instrument_type"] == "CE"
            else max(float(c["strike"]) - spot, 0)
        )
        if iv is None or mid < intrinsic:
            reasons.append("Price or implied volatility sanity failed")
        rows.append(
            {
                "tradingsymbol": c["tradingsymbol"],
                "option_type": c["instrument_type"],
                "expiry": str(expiry),
                "strike": float(c["strike"]),
                "lot_size": lot,
                "ltp": ltp,
                "bid": bid,
                "ask": ask,
                "spread_pct": round(spread_pct, 2) if spread_pct is not None else None,
                "volume": int(q.get("volume") or 0),
                "oi": int(q.get("oi") or 0),
                "bid_qty": bid_qty,
                "ask_qty": ask_qty,
                "quote_timestamp": ts.isoformat() if ts else None,
                "quote_age_minutes": round(age_min, 1) if age_min is not None else None,
                "quote_fresh": fresh,
                "premium_value_per_lot": round(premium_risk, 2) if premium_risk is not None else None,
                **greek,
                "liquidity_score": score,
                "assessment": "REVIEW" if not reasons else "STALE_OR_ILLIQUID",
                "validation_reasons": " | ".join(reasons),
                "spread_absolute": ask - bid if ask and bid else None,
                "intrinsic_value": intrinsic,
                "time_value": mid - intrinsic if mid else None,
                "option_instrument_token": int(c["instrument_token"]),
                "source": "Zerodha Kite quote",
                "retrieved_at_utc": timestamp(now).tz_convert("UTC").isoformat(),
                "freshness": "FRESH" if fresh else "STALE_OR_MISSING",
                "session_valid": Calendar.load().session_open(now),
                "execution_status": "RESEARCH ONLY / WAIT — requires verified session, spot freshness and affordability",
                "expiry_warning": "Stock options: verify physical settlement obligations; expiry/theta and overnight gap risk.",
                "greeks_model": "Indicative Black-Scholes; European approximation; dividends ignored",
            }
        )
    result = pd.DataFrame(rows)
    if not result.empty:
        result = result.sort_values(
            ["assessment", "liquidity_score", "volume"], ascending=[True, False, False]
        ).reset_index(drop=True)
    return result


def build_options_snapshot(
    kite, underlying: str, wings: int = 3, now: datetime | None = None, expiry_offset: int = 0
) -> tuple[pd.DataFrame, dict]:
    """End-to-end read-only option discovery, underlying spot and option quote analysis."""
    symbol = str(underlying).strip().upper()
    if not symbol:
        raise InputError("Enter an NSE F&O underlying symbol.")
    spot_data = kite.ltp([f"NSE:{symbol}"])
    spot_item = (spot_data or {}).get(f"NSE:{symbol}")
    if not spot_item or not spot_item.get("last_price"):
        raise InputError(f"Could not retrieve an NSE spot quote for {symbol}.")
    spot_quote = (kite.quote([f"NSE:{symbol}"]) or {}).get(f"NSE:{symbol}", {})
    spot = float(spot_quote.get("last_price") or spot_item["last_price"])
    contracts, expiry = discover_stock_options(
        kite,
        symbol,
        today=(
            timestamp(now).tz_convert(IST) + timedelta(days=1)
            if timestamp(now).tz_convert(IST).time() >= time(15, 30)
            else timestamp(now).tz_convert(IST)
        ).date(),
        expiry_offset=expiry_offset,
    )
    selected = select_near_atm_contracts(contracts, spot, wings=wings)
    result = analyse_option_quotes(kite, selected, spot, expiry, now=now)
    spot_ts = _timestamp_for_quote(spot_quote)
    spot_age = (timestamp(now) - timestamp(spot_ts)).total_seconds() if spot_ts else None
    spot_fresh = (
        spot_age is not None and 0 <= spot_age <= 120 and float(spot_quote.get("last_price") or 0) > 0
    )
    if not result.empty:
        result["underlying"] = symbol
        result["spot_fresh"] = spot_fresh
        result["spot_timestamp"] = spot_ts.isoformat() if spot_ts else None
        result["trade_watch"] = (result["assessment"] == "REVIEW") & result["session_valid"] & spot_fresh
    meta = {
        "underlying": symbol,
        "spot": spot,
        "expiry": str(expiry),
        "contracts_discovered": len(contracts),
        "contracts_quoted": len(selected),
        "spot_source": "Zerodha Kite LTP API",
        "option_source": "Zerodha Kite quote API",
        "spot_fresh": spot_fresh,
        "spot_timestamp": spot_ts.isoformat() if spot_ts else None,
        "mode": "READ_ONLY",
        "not_a_trade_signal": True,
    }
    return result, meta


def scenario_analysis(spot, strike, expiry, kind, iv, now=None, rate=0.065):
    """Model-only sensitivity grid; never historical P&L or a premium target."""
    from math import isfinite

    if kind not in ("CE", "PE") or not all(isfinite(float(x)) and x > 0 for x in (spot, strike, iv)):
        raise InputError("Valid positive model inputs required")
    start = timestamp(now).tz_convert(IST)
    end = timestamp(datetime.combine(_as_date(expiry), time(15, 30)))
    years = max((end - start).total_seconds(), 0) / (365 * 86400)
    rows = []
    for day in (0, 1):
        for move in (-0.02, 0, 0.02):
            for vol_shift in (-0.05, 0, 0.05):
                rows.append(
                    dict(
                        days_elapsed=day,
                        spot_move_pct=move * 100,
                        iv_shift_points=vol_shift * 100,
                        model_premium=_bs_price(
                            spot * (1 + move),
                            strike,
                            max(years - day / 365, 0),
                            rate,
                            max(iv + vol_shift, 0.01),
                            kind,
                        ),
                        label="MODEL SCENARIO — not a fill or forecast",
                    )
                )
    return pd.DataFrame(rows)
