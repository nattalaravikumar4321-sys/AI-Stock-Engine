"""Read-only live local automation status for every dashboard workspace."""

import json
import math
import os
import subprocess
from pathlib import Path

from contracts import BASE, timestamp
from user_ui import details, label, time_text


def status(directory=None, now=None):
    root = Path(directory or BASE / "data")
    p = root / "autopilot_status.json"
    if not p.exists():
        return {
            "state": "NOT_STARTED",
            "note": "Open the AI Stock Engine desktop shortcut after the one-time automation setup.",
        }
    try:
        result = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(result, dict) or not isinstance(result.get("state"), str):
            raise ValueError("Invalid status")
        if not isinstance(result.get("heartbeat_utc"), str) or not result["heartbeat_utc"].strip():
            raise ValueError("Missing heartbeat")
        for key in ("last_research", "last_paper", "last_review", "last_error", "paper_message_counts"):
            if result.get(key) is not None and not isinstance(result[key], dict):
                raise ValueError("Invalid status section")
        if result.get("readiness") is not None and (not isinstance(result["readiness"], list) or any(not isinstance(row, dict) or "status" not in row for row in result["readiness"])):
            raise ValueError("Invalid connection checks")
        age = (timestamp(now) - timestamp(result["heartbeat_utc"])).total_seconds()
        if not math.isfinite(age):
            raise ValueError("Invalid heartbeat")
    except (OSError, ValueError, TypeError, KeyError):
        return {"state": "STATUS_UNAVAILABLE", "note": "The latest automation status could not be read. Running checks and trades cannot be confirmed. Open the desktop shortcut and check again."}
    if not 0 <= age <= 120:
        return {
            **result,
            "state": "STOPPED_OR_PC_ASLEEP",
            "note": "Automation heartbeat is stale. Open the desktop shortcut; check internet and Windows power settings.",
        }
    return result


def ensure_worker(directory=None, now=None):
    """Self-heal a missing Windows worker when the dashboard is opened directly."""
    if os.name != "nt":
        return False
    root = Path(directory or BASE / "data")
    current = status(root, now)
    if current["state"] not in ("NOT_STARTED", "STOPPED_OR_PC_ASLEEP", "STATUS_UNAVAILABLE"):
        return False
    python = BASE / ".venv/Scripts/pythonw.exe"
    worker = BASE / "autopilot.py"
    if not python.is_file() or not worker.is_file():
        return False
    root.mkdir(parents=True, exist_ok=True)
    log = (root / "launcher.log").open("ab")
    try:
        subprocess.Popen(
            [str(python), str(worker)],
            cwd=BASE,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    finally:
        log.close()
    return True


def render(st):
    if not st.session_state.get("worker_start_attempted"):
        st.session_state["worker_start_attempted"] = True
        if ensure_worker():
            st.toast("Automatic analysis worker is starting.", icon="⚙️")

    @st.fragment(run_every="10s")
    def panel():
        s = status()
        marker = (
            s.get("readiness_at"),
            (s.get("last_research") or {}).get("at_ist"),
            (s.get("last_review") or {}).get("date"),
        )
        if any(marker) and st.session_state.get("autopilot_refresh_marker") != marker:
            st.session_state["autopilot_refresh_marker"] = marker
            st.rerun()
        with st.expander(
            "Automatic paper trial · " + label(s["state"]),
            expanded=s["state"] in ("ZERODHA_LOGIN_OR_CONNECTION_REQUIRED", "OFFICIAL_CALENDAR_REQUIRED", "STATUS_UNAVAILABLE", "STOPPED_OR_PC_ASLEEP", "FIVE_SESSION_TRIAL_FINISHED"),
        ):
            st.caption(
                "Runs on this PC while Windows is awake and online. Daily minimum: one observed paper entry fill; preferred target: three stocks. All trades remain simulated."
            )
            if s.get("research_stage"):
                st.write(s["research_stage"])
            if s.get("readiness"):
                passed = sum(r["status"] == "PASS" for r in s["readiness"])
                st.write(
                    f"Automatic connection checks: {passed}/{len(s['readiness'])} passed; source freshness is checked separately."
                )
            if "baseline_matches" in s:
                if s["baseline_matches"] is True:
                    st.success("Trading rules match the saved paper trial.")
                elif s["baseline_matches"] is False:
                    st.warning(
                        "The paper baseline needs review. New paper entries are blocked; existing exit management remains active."
                    )
            if s.get("last_research"):
                st.write("Last research completed: " + time_text(s["last_research"].get("at_ist")))
            if s.get("last_paper"):
                st.write("Last paper check: " + time_text(s["last_paper"].get("at_utc")))
                st.caption("Paper simulation only. A completed check does not mean a trade was opened.")
            if s.get("last_review"):
                st.write("Daily paper review saved: " + s["last_review"]["date"])
            counts = s.get("paper_message_counts", {})
            if counts:
                st.write(
                    "Paper notification delivery: "
                    + ", ".join(f"{label(key)}: {value}" for key, value in counts.items())
                )
                if any(counts.get(key, 0) for key in ("UNKNOWN", "FAILED", "REJECTED", "SENDING")):
                    st.warning(
                        "Some paper messages have unconfirmed or failed delivery. Review the dashboard records; uncertain deliveries are not automatically resent."
                    )
            if s.get("note"):
                st.info(s["note"])
            if s.get("last_error"):
                st.warning("Most recent job issue: " + s["last_error"]["note"])
            with st.expander("Connection & schedule details"):
                details(st, s)

    panel()
