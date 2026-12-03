# AI Stock Engine — 4.0.2 UI1 design update

This complete release adds the approved navy/teal design while keeping the research engine at **4.0.2**. Trading logic, strategy fingerprint, broker boundary, Telegram service, paper ledger and scheduler scripts are unchanged. An existing 4.0.2 paper-trial baseline remains valid after this presentation update.

## What changed

- Navy navigation with a clear selected page and the research-data selector near the top.
- Teal actions, white cards, soft backgrounds and distinct bullish/bearish/WAIT colors.
- Bundled Inter and Manrope fonts with their SIL Open Font Licenses. Fonts load from included assets, with no external font service required at runtime.
- Overview metrics, setup checklist, quick navigation and a clearly labelled daily schedule.
- Redesigned shortlist cards with evidence scores, conditional stock levels and expandable WAIT explanations.
- Readable tables and consistent fields, buttons, expanders and status messages across existing workspaces.
- Market CLOSED and calendar UNVERIFIED are now different UI states. Readiness summaries use the selected mode's results.
- Desktop/laptop/phone layout checks; original workspace labels and credential password controls preserved.

All market values, research decisions and simulations still come from the existing engine. Demo views remain prominently synthetic. No performance is invented for the design.

## Install on your existing Windows setup

1. Stop Streamlit with Ctrl+C. Keep your existing installation/data private.
2. Download and Extract All **AI-Stock-Engine-4.0.2-UI1.zip** into Downloads, separately from your installation.
3. From PowerShell run, adjusting only the extracted source path if necessary:

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Users\Admin\Downloads\AI-Stock-Engine-4.0.2-UI1\AI-Stock-Engine-4.0.2-UI1\upgrade_windows.ps1" -Target "C:\AI-Stock-Engine"
cd "C:\AI-Stock-Engine"
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1
```

Dependencies are unchanged. The upgrade includes assets and .streamlit/config.toml, backs up an existing theme config, and preserves .env, .access_token, .venv, certs, data and any .streamlit/secrets.toml. Keep running the app from your installed project folder so Streamlit reads the included theme.

Open http://localhost:8501; use Ctrl+F5 if the browser still displays old styling. The header intentionally shows engine **4.0.2**; the navy sidebar and new layout identify this UI edition. Select LIVE_READ_ONLY again after restarting and rerun readiness. Saved Telegram settings and paper-trial data remain local; they are not bundled into the release.

Windows upgrade execution and your post-upgrade live session must still be checked on your PC. The included browser previews use synthetic fixtures, not your account or actual market signals.
