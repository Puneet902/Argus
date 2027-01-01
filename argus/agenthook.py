"""Runs the claim check each time a coding agent says it is finished.

Claude Code, Codex and Antigravity call this at the start of a session and at every stop, with JSON
on stdin.
When a claim is false, the agent is sent back once with the facts. After that the person is told.
The start of a session also asks for shorter replies, and `argus.thrift` shortens command output.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from argus.gitrepo import GitError, find_root, repo_name
from argus.proof import fingerprint
from argus.savings import credited
from argus.state import SharedState
from argus.thrift import MATCHERS, SHORT_REPLIES
from argus.truth import Checked, Verdict, check_claims, gather, head
from contracts.events import make_event
from gateway.redaction import redact_secrets

STARTED, CHECKED = "session.started", "truth.checked"
_TOPIC = "argus.agent.events"
_EVENTS = ("SessionStart", "Stop")
_TOOLS = {
    "claude-code": ("PreToolUse", "PostToolUse", "PostToolUseFailure"),
    "antigravity": ("PreToolUse", "PostToolUse"),
}
_FILES = {
    "claude-code": ".claude/settings.local.json",
    "codex": ".codex/hooks.json",
    "antigravity": ".agents/hooks.json",
}
AGENTS = tuple(_FILES)
_TRANSCRIPT_BYTES = 2_000_000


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


def _last_words(path: str) -> str:
    """Antigravity does not send the answer itself, only where the conversation is saved."""
    file = Path(path).expanduser()
    if not path or not file.is_file():
        return ""
    with file.open("rb") as stream:
        stream.seek(max(0, file.stat().st_size - _TRANSCRIPT_BYTES))
        lines = stream.read().decode("utf-8", "replace").splitlines()
    for line in reversed(lines):
        try:
            step = json.loads(line)
        except ValueError:
            continue  # The first line may be cut in half.
        if not isinstance(step, dict):
            continue
        if step.get("type") == "USER_INPUT":
            return ""  # It stopped without saying anything.
        if step.get("type") == "PLANNER_RESPONSE" and isinstance(step.get("content"), str):
            return str(step["content"])
    return ""


def _from_antigravity(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("rootConversationId", data.get("conversationId")) != data.get("conversationId"):
        return {}  # A helper agent. The one that reports to the person is checked.
    if data.get("fullyIdle") is False:
        return {}  # Still working in the background.
    folders = data.get("workspacePaths")
    folder = data.get("cwd") or (folders[0] if isinstance(folders, list) and folders else None)
    if not folder:
        return {}
    event = data.get("hookEventName")
    said = _last_words(str(data.get("transcriptPath") or "")) if event == "Stop" else ""
    return {
        "hook_event_name": event,
        "session_id": data.get("conversationId"),
        "cwd": folder,
        "stop_hook_active": data.get("continuationActive"),
        "last_assistant_message": said,
    }


def handle(raw: str, agent: str) -> dict[str, Any]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {}
    if agent != "antigravity":
        return _handle(data, agent)
    answer = _handle(_from_antigravity(data), agent)
    # It has no way to show the person a message, so that part is only in `argus score`.
    if answer.get("decision") == "block":
        return {"decision": "continue", "reason": answer["reason"]}
    if text := answer.get("hookSpecificOutput", {}).get("additionalContext"):
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}
    return {}


def _and_savings(
    answer: dict[str, Any], state: SharedState, repo: str, session: str
) -> dict[str, Any]:
    """Tell the person what was saved. The agent never sees this line, so it costs nothing."""
    if answer.get("decision") == "block" or not session:
        return answer
    since = datetime.now(UTC) - timedelta(days=7)
    events = state.events("tokens.saved", repo=repo, since=since)
    saved = sum(credited(e)[1] for e in events if e.payload.get("session") == session)
    if not saved:
        return answer
    line = f"Argus saved you about {saved:,} tokens in this session."
    said = answer.get("systemMessage")
    return {**answer, "systemMessage": f"{said} {line}" if said else line}


def _ask_for_short_replies(data: dict[str, Any]) -> dict[str, Any]:
    if os.environ.get("ARGUS_REPLIES", "short").strip().lower() == "normal":
        return {}
    if data.get("source") == "resume":
        return {}  # It is still in the conversation.
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": SHORT_REPLIES.strip(),
        }
    }


def _handle(data: dict[str, Any], agent: str) -> dict[str, Any]:
    if not data:
        return {}
    root = find_root(Path(str(data.get("cwd") or Path.cwd())))
    if root is None:
        return {}
    state = SharedState()
    try:
        repo = repo_name(root)
        if data.get("hook_event_name") == "SessionStart":
            _start(state, repo, root, agent, str(data.get("session_id") or ""))
            return _ask_for_short_replies(data)
        if data.get("hook_event_name") == "Stop":
            answer = _stop(state, repo, root, agent, data)
            return _and_savings(answer, state, repo, str(data.get("session_id") or ""))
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


def _shortener(agent: str) -> dict[str, Any]:
    """Runs around every shell command, and only around those."""
    args = ["-P", "-m", "argus.thrift", agent]
    if agent == "claude-code":
        hook = {"type": "command", "command": sys.executable, "args": args, "timeout": 20}
    else:
        line = " ".join([f'"{sys.executable}"', *args])
        hook = {"type": "command", "command": line, "timeout": 20}
    return {"matcher": MATCHERS[agent], "hooks": [hook]}


def _is_ours(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    words = f"{entry.get('command', '')} {' '.join(map(str, entry.get('args', [])))}"
    return "argus truth --hook" in words or "-m argus.thrift" in words


def _switch_antigravity(settings: dict[str, Any], *, on: bool) -> dict[str, Any]:
    """Antigravity gives every tool its own named entry."""
    rest = {name: value for name, value in settings.items() if name != "argus"}
    if not on:
        return rest
    command = " ".join([f'"{sys.executable}"', "-P -m argus truth --hook --agent antigravity"])
    entry = {"type": "command", "command": command, "timeout": 60}
    agent = "antigravity"
    events = {name: [entry] for name in _EVENTS}
    return {**rest, "argus": {**events, **{name: [_shortener(agent)] for name in _TOOLS[agent]}}}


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
    if agent == "antigravity":
        settings = _switch_antigravity(settings, on=on)
    else:
        settings = _switch_grouped(settings, hooks, path, agent, on=on)
    changed = json.dumps(settings, sort_keys=True) != before
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
    return path, changed


def _switch_grouped(
    settings: dict[str, Any], hooks: dict[str, Any], path: Path, agent: str, *, on: bool
) -> dict[str, Any]:
    new = dict(hooks)
    tools = _TOOLS.get(agent, ())
    for name in (*_EVENTS, *tools):
        groups = _without_ours(hooks.get(name, []), path)
        if on:
            groups.append(_shortener(agent) if name in tools else {"hooks": [_entry(agent)]})
        if groups:
            new[name] = groups
        else:
            new.pop(name, None)
    settings = {**settings, "hooks": new}
    if not new:
        del settings["hooks"]
    return settings
