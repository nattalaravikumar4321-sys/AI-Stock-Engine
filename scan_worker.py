"""Single-user in-process scan worker. Active only while the app process runs."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Event, Lock, Thread

from contracts import BASE, InputError, safe_error, timestamp
from research_service import run_scan


class ScanCancelled(Exception):
    pass


class ScanWorker:
    def __init__(self, path=None):
        self.path = Path(path or BASE / "data/scan_job.json")
        self.lock = Lock()
        self.cancelled = Event()
        self.thread = None
        self.state = {"status": "IDLE"}
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
            if self.state.get("status") == "RUNNING":
                self.state.update(
                    status="INTERRUPTED", note="App process restarted; resume the checkpoint explicitly."
                )

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        tmp.replace(self.path)

    def start(self, **kwargs):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise InputError("A scan is already running; wait or request cancellation")
            self.cancelled.clear()
            self.state = dict(
                status="RUNNING",
                started_at_utc=timestamp().tz_convert("UTC").isoformat(),
                done=0,
                total=None,
                note="In-process worker; keep this app process running",
            )
            self._save()
            self.thread = Thread(target=self._run, args=(kwargs,), daemon=True, name="stock-research-scan")
            self.thread.start()
        return self.snapshot()

    def _progress(self, done, total, symbol, success, failed):
        with self.lock:
            self.state.update(done=done, total=total, symbol=symbol, scanned=success, failed=failed)
            self._save()
        if self.cancelled.is_set():
            raise ScanCancelled()

    def _execute(self, kwargs):
        from locking import exclusive_workflow

        @exclusive_workflow
        def execute():
            full = kwargs.pop("full_research", False)
            state = run_scan(**kwargs, progress=self._progress)
            if full:
                from research_workflow import complete_cycle

                complete_cycle(state, self._progress)

        execute()

    def _run(self, kwargs):
        try:
            self._execute(kwargs)
            status, note = "COMPLETED", "Results saved; open Top Three or refresh this workspace."
        except ScanCancelled:
            status, note = (
                "CANCELLED",
                "Stopped after a completed symbol; partial checkpoint retained for resume.",
            )
        except Exception as exc:
            status, note = "FAILED", safe_error(exc)
        with self.lock:
            self.state.update(
                status=status, note=note, finished_at_utc=timestamp().tz_convert("UTC").isoformat()
            )
            self._save()

    def stop(self):
        self.cancelled.set()

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def wait(self, timeout=None):
        if self.thread:
            self.thread.join(timeout)
        return self.snapshot()


_WORKER = None


def get_worker():
    global _WORKER
    if _WORKER is None:
        _WORKER = ScanWorker()
    return _WORKER
