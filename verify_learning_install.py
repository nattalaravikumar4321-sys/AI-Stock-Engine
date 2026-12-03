"""Offline installation preflight, with no broker authentication or order calls."""

from __future__ import annotations

import ast
from hashlib import sha256
import json
from pathlib import Path
import sys


def verify(target, source):
    target, source = Path(target), Path(source)
    manifest = json.loads((source / "LEARNING_RELEASE.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or path.parts[0] in ("data", ".venv", "certs") or name in (".env", ".access_token"):
            raise ValueError("Unexpected path in release")
        if sha256((source / name).read_bytes()).hexdigest() != expected:
            raise ValueError("Downloaded release is incomplete: " + name)
        if name.endswith(".py"):
            ast.parse((source / name).read_text(encoding="utf-8-sig"), filename=name)
    tree = ast.parse((target / "version.py").read_text(encoding="utf-8-sig"))
    version = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in n.targets))
    expected = (manifest["compatible_403_files"] if version == "4.0.3" else
                manifest["compatible_404_files"] if version == "4.0.4" else
                manifest["compatible_405_files"] if version == "4.0.5" else
                manifest["protected_current_files"] if version == manifest["version"] else None)
    if expected is None:
        raise ValueError("This update requires a recognized installed engine 4.0.3, 4.0.4, 4.0.5 or the current release")
    for name, digest in expected.items():
        if sha256((target / name).read_bytes()).hexdigest() != digest:
            raise ValueError("Installed source differs from the recognized version: " + name)
    sys.path.insert(0, str(source))
    from activate_learning_week import check_activation
    check_activation(target / "data/paper_trial")
    print("Release, installed engine and flat trial verified. History will be preserved.")


if __name__ == "__main__":
    try:
        verify(sys.argv[1], sys.argv[2])
    except Exception as exc:
        from contracts import InputError
        print(str(exc) if isinstance(exc, (InputError, ValueError)) else "Local source or ledger verification failed; no installation was performed.")
        raise SystemExit(1)
