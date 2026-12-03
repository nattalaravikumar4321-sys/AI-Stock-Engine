"""OS-released local locks serialize app/scheduler state and full research jobs."""

import os
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from contracts import BASE, InputError


@contextmanager
def local_lock(path, timeout=5.0):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    if handle.tell() == 0:
        handle.write(b"0")
        handle.flush()
    deadline = time.monotonic() + timeout
    acquired = False
    try:
        while not acquired:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise InputError("Another local research job is running; wait for it to finish") from exc
                time.sleep(0.05)
        yield
    finally:
        if acquired:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def exclusive_workflow(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        with local_lock(BASE / "data/research_workflow.lock", timeout=0):
            return operation(*args, **kwargs)

    return run
