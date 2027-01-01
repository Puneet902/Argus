"""Notices when an agent runs the same failing command again and again.

The third time a command fails the same way, the agent is told to stop and think. If it then runs
it again and no file has changed, that run is refused once. It is never refused twice in a row, as
something outside the project may have changed. Only fingerprints are kept, never the output.
"""

from __future__ import annotations

import json
import os
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

CAUGHT, STOPPED = "loop.caught", "loop.stopped"
_LIMIT = 3
_KEEP_FILES = 30
# What differs between two runs that failed in the same way: times, addresses and our own log file.
_CHANGES = re.compile(
    r"\x1b\[[0-9;]*m|\[Shortened by Argus[^\n]*|\b0x[0-9a-f]+\b|\b\d{4}-\d\d-\d\d\b|"
    r"\b1\d{9}(?:\d{3})?(?:\.\d+)?\b|\b\d{1,2}:\d\d(?::\d\d)?(?:[.,]\d+)?\b|\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds?|m)\b",
    re.IGNORECASE,
)


def _on() -> bool:
    return os.environ.get("ARGUS_LOOPS", "on").strip().lower() != "off"


def _print(*parts: str) -> str:
    return sha256("\0".join(parts).encode("utf-8", "replace")).hexdigest()[:24]


def _file(session: str) -> Path:
    home = os.environ.get("ARGUS_HOME")
    return (Path(home) if home else Path.home() / ".argus") / "loops" / f"{_print(session)}.json"


def _read(path: Path) -> dict[str, Any]:
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return seen if isinstance(seen, dict) else {}


def _write(path: Path, seen: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        old = sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime)
        for file in old[: -(_KEEP_FILES - 1)]:
            file.unlink(missing_ok=True)
    draft = path.with_suffix(f".{os.getpid()}")
    draft.write_text(json.dumps(seen), encoding="utf-8")
    draft.replace(path)  # Two commands can end at once. A half-written file would be worse.


def _code(folder: str) -> str | None:
    from argus.gitrepo import find_root
    from argus.proof import fingerprint

    root = find_root(Path(folder or "."))
    return fingerprint(root) if root else None


def _tell(agent: str, folder: str, what: str, command: str, times: int) -> None:
    """For the report. Writing it down must never get in the way."""
    import contextlib
    import sqlite3

    from argus.gitrepo import find_root, repo_name
    from argus.state import SharedState
    from contracts.errors import ArgusError
    from contracts.events import make_event
    from gateway.redaction import redact_secrets

    with contextlib.suppress(ArgusError, sqlite3.Error, OSError):
        root = find_root(Path(folder or "."))
        payload = {"command": redact_secrets(command)[:200], "times": times}
        repo = repo_name(root) if root else "local"
        state = SharedState()
        state.publish(
            "argus.loops", make_event(agent_id=agent, repo=repo, event_type=what, payload=payload)
        )
        state.close()


def worked(session: str, folder: str, command: str) -> None:
    path = _file(session)
    if path.exists():
        seen = _read(path)
        if seen.pop(_print(folder, command), None):
            _write(path, seen)


def failed(agent: str, session: str, folder: str, command: str, output: str) -> str | None:
    """Remember a failure. Returns what to tell the agent when it is going in circles."""
    if not _on() or not session or not output.strip():
        return None
    path, key = _file(session), _print(folder, command)
    seen, error = _read(path), _print(" ".join(_CHANGES.sub("", output).split()))
    last = seen.get(key) or {}
    times = last.get("times", 0) + 1 if last.get("error") == error else 1
    code = _code(folder) if times >= _LIMIT else None
    seen[key] = {"times": times, "error": error, "code": code}
    _write(path, seen)
    if times < _LIMIT or (times - _LIMIT) % 2:
        return None
    if times == _LIMIT:
        _tell(agent, folder, CAUGHT, command, times)
        return (
            f"Argus: this command has now failed {times} times with the same result, so the last "
            "changes did not help. Stop and read the error again. Find the cause before you "
            "change anything else, or try a different way."
        )
    return (
        f"Argus: {times} times, and still the same result. Tell the user what you tried and what "
        "is in the way, and ask how to go on."
    )


def refuse(agent: str, session: str, folder: str, command: str) -> str | None:
    """Why this run would only repeat the last one, or None when it may go ahead."""
    path = _file(session)
    if not _on() or not path.exists():
        return None
    seen = _read(path)
    last = seen.get(_print(folder, command)) or {}
    code = last.get("code")
    if last.get("times", 0) < _LIMIT or not code or code != _code(folder):
        return None
    last["code"] = None  # The next try goes through.
    _write(path, seen)
    _tell(agent, folder, STOPPED, command, last["times"])
    return (
        f"Argus stopped this run. The command failed {last['times']} times with the same result, "
        "and no file has changed since, so it would fail again. Change something first. If the "
        "user asked for it, or something outside the project changed, run it again and it will "
        "go through."
    )
