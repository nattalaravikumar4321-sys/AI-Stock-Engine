"""Optional local ML research with purged chronological evaluation; no calibrated profit probabilities."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from backtest import prepare_bars
from contracts import InputError, required_timestamp, timestamp

FEATURES = ["return5_pct", "return20_pct", "vol_ratio", "range_ratio", "ema_gap", "realized_vol20"]


def model_dataset(data, horizon=5):
    if horizon < 1 or horizon > 20:
        raise InputError("Model horizon must be 1–20 sessions")
    frame = prepare_bars(data)
    c = frame.close
    v = frame.volume
    x = pd.DataFrame(
        {
            "return5_pct": c.pct_change(5) * 100,
            "return20_pct": c.pct_change(20) * 100,
            "vol_ratio": v / v.shift().rolling(20).mean(),
            "range_ratio": (frame.high - frame.low) / c,
            "ema_gap": c / c.ewm(span=20, adjust=False).mean() - 1,
            "realized_vol20": np.log(c / c.shift()).rolling(20).std() * np.sqrt(252),
        }
    )
    x["date"] = frame.date
    x["label_available_at"] = frame.date.shift(-horizon) + pd.Timedelta(hours=15, minutes=30)
    future = c.shift(-horizon) / c - 1
    x["target"] = (future > 0).astype(float).where(future.notna())
    x["forward_return"] = future
    return x.replace([np.inf, -np.inf], np.nan)


def _fit(x, y, l2=1.0, iterations=400):
    if len(np.unique(y)) < 2:
        raise InputError("Training labels contain only one class")
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale < 1e-9] = 1
    z = np.c_[np.ones(len(x)), (x - mean) / scale]
    coef = np.zeros(z.shape[1])
    for _ in range(iterations):
        raw = np.clip(z @ coef, -30, 30)
        p = 1 / (1 + np.exp(-raw))
        penalty = l2 * coef / len(z)
        penalty[0] = 0
        coef -= 0.1 * ((z.T @ (p - y)) / len(z) + penalty)
    return dict(mean=mean.tolist(), scale=scale.tolist(), coef=coef.tolist())


def _margin(model, x):
    return np.c_[np.ones(len(x)), (x - np.array(model["mean"])) / np.array(model["scale"])] @ np.array(
        model["coef"]
    )


def train_walk_forward(data, source, synthetic=False, horizon=5, min_train=80, test_size=20):
    if not str(source).strip():
        raise InputError("Dataset source/provenance required")
    dataset = (
        model_dataset(data, horizon)
        .dropna(subset=FEATURES + ["target", "label_available_at"])
        .reset_index(drop=True)
    )
    if len(dataset) < min_train + test_size:
        raise InputError("Insufficient labeled history for purged chronological evaluation")
    predictions = []
    folds = []
    for start in range(min_train, len(dataset), test_size):
        test = dataset.iloc[start : start + test_size]
        first = required_timestamp(test.iloc[0].date)
        train = dataset.iloc[:start]
        train = train[train.label_available_at < first]
        if len(train) < max(40, min_train - horizon - 1):
            continue
        model = _fit(train[FEATURES].to_numpy(float), train.target.to_numpy(float))
        margins = _margin(model, test[FEATURES].to_numpy(float))
        guess = (margins >= 0).astype(int)
        truth = test.target.to_numpy(int)
        majority = int(train.target.mean() >= 0.5)
        folds.append(
            dict(
                train_end=str(train.date.iloc[-1]),
                last_training_outcome_available=str(train.label_available_at.max()),
                test_start=str(test.date.iloc[0]),
                test_end=str(test.date.iloc[-1]),
                test_count=len(test),
                accuracy=float((guess == truth).mean()),
                naive_majority_accuracy=float((truth == majority).mean()),
            )
        )
        predictions.extend(
            dict(
                date=str(r.date),
                label_available_at=str(r.label_available_at),
                direction="BULLISH" if p else "BEARISH",
                actual_direction="BULLISH" if y else "BEARISH",
                raw_model_margin=float(m),
            )
            for r, p, y, m in zip(test.itertuples(), guess, truth, margins)
        )
    if not predictions:
        raise InputError("No valid purged test fold")
    final = _fit(dataset[FEATURES].to_numpy(float), dataset.target.to_numpy(float))
    accuracy = sum(p["direction"] == p["actual_direction"] for p in predictions) / len(predictions)
    final.update(
        features=FEATURES,
        horizon=horizon,
        trained_through=str(dataset.date.iloc[-1]),
        last_label_available_at=str(dataset.label_available_at.max()),
        source=source,
        synthetic=synthetic,
        evaluation=dict(
            sample_size=len(predictions),
            direction_accuracy=accuracy,
            folds=folds,
            predictions=predictions,
            parameter_note="Fixed logistic regression L2=1; no search over test folds",
        ),
        status="EXPERIMENTAL_RESEARCH_MODEL",
        limitations="Gross future stock direction, not options profitability. Raw margins are not calibrated probabilities. Survivorship, source revisions and sample size remain limitations.",
    )
    return final


def infer_model(model, data, now=None):
    if model.get("synthetic"):
        return {"status": "DEMO_MODEL_NOT_ALLOWED_FOR_LIVE"}
    current = timestamp(now)
    if required_timestamp(model["last_label_available_at"]) > current:
        return {"status": "MODEL_NOT_AVAILABLE_AT_SIGNAL_TIME"}
    features = model_dataset(data).dropna(subset=FEATURES)
    if features.empty:
        return {"status": "INSUFFICIENT_FEATURES"}
    features = features[features.date + pd.Timedelta(hours=15, minutes=30) <= current]
    if features.empty:
        return {"status": "NO_COMPLETED_FEATURE_BAR"}
    row = features.iloc[-1]
    if required_timestamp(row.date) > current:
        return {"status": "FUTURE_INPUT_REJECTED"}
    margin = float(_margin(model, np.array([row[FEATURES].to_numpy(float)]))[0])
    return dict(
        status="EXPERIMENTAL_RESEARCH_MODEL",
        direction="BULLISH" if margin >= 0 else "BEARISH",
        raw_model_margin=margin,
        feature_as_of=str(row.date),
        note="Not a profit probability; never bypasses fundamental data/risk gates",
    )


def journal_lessons(data, min_sample=20):
    frame = pd.DataFrame(data).copy()
    if not {"net_pnl", "provenance"}.issubset(frame):
        raise InputError("Journal requires net_pnl and explicit provenance")
    frame = frame[
        frame.provenance.isin(
            ["USER_RECORDED_ACTUAL_TRADE", "SIMULATED_FROM_HISTORICAL_QUOTES", "SIMULATED_FROM_LIVE_QUOTES"]
        )
    ]
    frame["net_pnl"] = pd.to_numeric(frame.net_pnl, errors="coerce")
    frame = frame.dropna(subset=["net_pnl"])
    if len(frame) < min_sample:
        return {"status": "INSUFFICIENT_VERIFIED_RECORDS", "sample_size": len(frame), "hypotheses": []}
    hypotheses = []
    for column in ("extended_entry", "liquidity_failed", "stop_rule_breached", "late_trigger"):
        if column not in frame:
            continue
        for value, group in frame.groupby(column):
            if len(group) < 5:
                continue
            hypotheses.append(
                dict(
                    rule_tag=column,
                    observed_value=str(value),
                    sample_size=len(group),
                    net_pnl_mean=float(group.net_pnl.mean()),
                    hit_rate=float((group.net_pnl > 0).mean()),
                    promotion_status="HYPOTHESIS_ONLY — requires point-in-time replay and out-of-sample confirmation",
                    causal_claim=False,
                )
            )
    return {
        "status": "OBSERVATIONAL_REVIEW",
        "sample_size": len(frame),
        "hypotheses": hypotheses,
        "note": "No historical trades were invented; journal associations are not causal rules or a live strategy upgrade.",
    }


def save_model(model, directory):
    p = Path(directory)
    p.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(model, sort_keys=True, allow_nan=False)
    ident = sha256(raw.encode()).hexdigest()[:20]
    dest = p / (ident + ".json")
    dest.write_text(raw, encoding="utf-8")
    return dest
