"""Start local dashboard, login and paper supervisor without console windows."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

BASE = Path(__file__).resolve().parent


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def spawn(arguments):
    python = BASE / ".venv/Scripts/pythonw.exe" if os.name == "nt" else Path(sys.executable)
    directory = BASE / "data"
    directory.mkdir(exist_ok=True)
    with (directory / "launcher.log").open("ab") as log:
        return subprocess.Popen(
            [str(python), *arguments],
            cwd=BASE,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )


def ensure_login(open_browser=True):
    url = dotenv_values(BASE / ".env").get("KITE_REDIRECT_URL") or "https://localhost:7180/"
    parsed = urlparse(url)
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname not in ("localhost", "127.0.0.1")
        or parsed.port != 7180
        or parsed.path != "/"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Configured login address must be local loopback, port 7180, path /")
    if not listening(7180):
        spawn([str(BASE / "login.py")])
        for _ in range(20):
            if listening(7180):
                break
            time.sleep(0.5)
    if open_browser:
        webbrowser.open(url.rstrip("/") + "/login")


def main():
    if not listening(8502):
        spawn(
            [
                "-m",
                "streamlit",
                "run",
                str(BASE / "dashboard.py"),
                "--server.address",
                "127.0.0.1",
                "--server.port",
                "8502",
                "--server.headless",
                "true",
            ]
        )
        for _ in range(30):
            if listening(8502):
                break
            time.sleep(0.5)
    webbrowser.open("http://127.0.0.1:8502")
    spawn([str(BASE / "autopilot.py")])
    ensure_login(open_browser=False)


if __name__ == "__main__":
    main()
