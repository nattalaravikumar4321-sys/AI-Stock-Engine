# AI Stock Engine v1.0.2 — NSE Market Context patch

## What this patch adds
- A new `market_context.py` module.
- A separate dashboard action for NIFTY 50, BANK NIFTY and INDIA VIX daily technical context.
- Explicit partial-data reporting; missing index values are never fabricated.
- Tests for index discovery, trend classification and missing data.

## Install
1. Stop Streamlit (`Ctrl+C`).
2. Back up your current `dashboard.py`.
3. Copy the supplied `dashboard.py` over the project dashboard.
4. Copy `market_context.py` into the project root.
5. Copy `tests/test_market_context.py` into your existing `tests` folder.
6. Do not replace `engine.py`, `stock_ranking.py`, `.env`, `.access_token`, or certificates.

## Verify
From `C:\AI-Stock-Engine`:
```powershell
.\.venv\Scripts\python.exe -m py_compile dashboard.py market_context.py
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q tests
.\.venv\Scripts\python.exe -m streamlit run dashboard.py
```

In Pre-Market Research, use **Analyse NSE market context**.
This patch adds index technical context only. It does not yet add global-market feeds,
company news, sector constituents/breadth, FII/DII data, or derivatives positioning.
It does not change stock ranking weights or generate trade entries.
