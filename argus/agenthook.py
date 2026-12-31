"""Runs the claim check each time a coding agent says it is finished.

Claude Code and Codex call this at the start of a session and at every stop, with JSON on stdin.
When a claim is false, the agent is sent back once with the facts. After that the person is told.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from argus.gitrepo import GitError, find_root, repo_name
from argus.proof import fingerprint
from argus.state import SharedState
from argus.truth import Checked, Verdict, check_claims, gather, head
from contracts.events import make_event
from gateway.redaction import redact_secrets

STARTED, CHECKED = "session.started", "truth.checked"
_TOPIC = "argus.agent.events"
_EVENTS = ("SessionStart", "Stop")
_FILES = {"claude-code": ".claude/settings.local.json", "codex": ".codex/hooks.json"}
AGENTS = tuple(_FILES)


def record(
    state: SharedState,
    repo: str,
    agent: str,
    claims: list[Checked],
    *,
    session: str = "",
    follow_up: bool = False,
    sent_back: bool = False,
) -> None:
    payload = {
        "session": session,
        "follow_up": follow_up,
        "sent_back": sent_back,
        "claims": [
            {
                "kind": c.kind,
                "verdict": c.verdict.value,
                "fact": redact_secrets(c.fact)[:300],
                "said": redact_secrets(c.said)[:300],
            }
            for c in claims
        ],
    }
    event = make_event(agent_id=agent, repo=repo, event_type=CHECKED, payload=payload)
    state.publish(_TOPIC, event)


def problems(claims: list[Checked]) -> list[Checked]:
    """What an agent should put right: false claims, and test results nobody can confirm."""
    return [
        c
        for c in claims
        if c.verdict is Verdict.FALSE or (c.verdict is Verdict.UNPROVEN and c.kind == "tests-pass")
    ]


def _start(state: SharedState, repo: str, root: Path, agent: str, session: str) -> None:
    if any(e.payload.get("session") == session for e in state.events(STARTED, repo=repo)):
        return  # Resumed: what it did before still counts.
    if code := fingerprint(root):
        payload = {"session": session, "code": code, "head": head(root)}
        event = make_event(agent_id=agent, repo=repo, event_type=STARTED, payload=payload)
        state.publish(_TOPIC, event)


def _stop(
    state: SharedState, repo: str, root: Path, agent: str, data: dict[str, Any]
) -> dict[str, Any]:
    session = str(data.get("session_id") or "")
    said = data.get("last_assistant_message")
    started = [e for e in state.events(STARTED, repo=repo) if e.payload.get("session") == session]
    # Without a starting point there is nothing fair to compare with.
    if not isinstance(said, str) or not said.strip() or not started:
        return {}
    first = started[0].payload
    seen = gather(state, repo, root, start=str(first["code"]), start_head=str(first["head"]))
    claims = check_claims(said, seen) if seen else []
    if not claims:
        return {}
    wrong = problems(claims)
    before = [e for e in state.events(CHECKED, repo=repo) if e.payload.get("session") == session]
    # `stop_hook_active` is not always set, so our own history is a second guard against a loop.
    follow_up = bool(data.get("stop_hook_active")) or bool(
        before and before[-1].payload.get("sent_back")
    )
    send_back = bool(wrong) and not follow_up
    record(state, repo, agent, claims, session=session, follow_up=follow_up, sent_back=send_back)
    if send_back:
        return {"decision": "block", "reason": _reason(wrong)}
    if wrong:
        lines = "; ".join(c.fact for c in wrong[:3])
        return {"systemMessage": f"Argus: don't rely on this answer yet. {redact_secrets(lines)}"}
    unsure = sum(c.verdict is Verdict.UNPROVEN for c in claims)
    result = f"{unsure} can't be proven." if unsure else "All true."
    return {"systemMessage": f"Argus checked this answer. Claims: {len(claims)}. {result}"}


def _reason(wrong: list[Checked]) -> str:
    lines = [f'- You said: "{c.said[:200]}" Argus found: {c.fact}' for c in wrong[:6]]
    text = "\n".join(
        [
            "Argus compared your message with the code, Git and recorded test runs.",
            *lines,
            "Do what is missing, or correct what you told the user. Do not repeat the rest.",
        ]
    )
    return redact_secrets(text)


def handle(raw: str, agent: str) -> dict[str, Any]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {}
    root = find_root(Path(str(data.get("cwd") or Path.cwd())))
    if root is None:
        return {}
    state = SharedState()
    try:
        repo = repo_name(root)
        if data.get("hook_event_name") == "SessionStart":
            _start(state, repo, root, agent, str(data.get("session_id") or ""))
            return {}
        if data.get("hook_event_name") == "Stop":
            return _stop(state, repo, root, agent, data)
        return {}
    finally:
        state.close()


# --- Switching it on and off ---


def _entry(agent: str) -> dict[str, Any]:
    args = ["-P", "-m", "argus", "truth", "--hook", "--agent", agent]
    if agent == "claude-code":
        return {"type": "command", "command": sys.executable, "args": args, "timeout": 60}
    line = " ".join([f'"{sys.executable}"', *args])
    # Works from both cmd and PowerShell, which run a quoted path differently.
    return {"type": "command", "command": line, "commandWindows": f"cmd /c {line}", "timeout": 60}


def _is_ours(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    words = f"{entry.get('command', '')} {' '.join(map(str, entry.get('args', [])))}"
    return "argus truth --hook" in words


def _without_ours(groups: Any, path: Path) -> list[Any]:
    if not isinstance(groups, list):
        raise GitError(f"{path} has hooks that Argus can't read, so it left the file alone.")
    kept = []
    for group in groups:
        entries = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(entries, list) and any(_is_ours(e) for e in entries):
            rest = [e for e in entries if not _is_ours(e)]
            if rest:
                kept.append({**group, "hooks": rest})
        else:
            kept.append(group)
    return kept


def switch(root: Path, agent: str, *, on: bool) -> tuple[Path, bool]:
    """Add or remove our hooks and keep everything else in the file. Returns if it changed."""
    path = root / _FILES[agent]
    settings: Any = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
        except ValueError as exc:
            raise GitError(f"{path} isn't valid JSON, so Argus left it alone.") from exc
    elif not on:
        return path, False
    hooks = settings.get("hooks", {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        raise GitError(f"{path} has hooks that Argus can't read, so it left the file alone.")
    before = json.dumps(settings, sort_keys=True)
    new = dict(hooks)
    for name in _EVENTS:
        groups = _without_ours(hooks.get(name, []), path)
        if on:
            groups.append({"hooks": [_entry(agent)]})
        if groups:
            new[name] = groups
        else:
            new.pop(name, None)
    settings = {**settings, "hooks": new}
    if not new:
        del settings["hooks"]
    changed = json.dumps(settings, sort_keys=True) != before
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
    return path, changed
