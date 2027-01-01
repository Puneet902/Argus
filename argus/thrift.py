"""Saves tokens in everyday work, without the agent having to do anything.

Claude Code and Antigravity call this around every shell command. Logs, long search results and
generated files in a diff get shorter. Anything the agent asked to read stays whole: cutting it
would only make the agent ask again. The full output is always saved to a file. Commands that keep
failing the same way go to `argus.loops`.

This starts after every command, so it loads the rest of Argus only when there is work to do.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePath
from typing import Any

from argus import loops

SHORT_REPLIES = """
Save the user's tokens in every reply, in normal conversation too. Give the answer first and stop
when it is said: no greeting, no repeating the request, no list of what you are about to do, no
summary of a diff the user can see, no offer of more help. A simple question gets a few plain
sentences, without headings or tables. Never shorten code, commands, error messages, numbers,
warnings about risk or data loss, or anything the user asked you to explain. Think as carefully as
before; only say less."""

MATCHERS = {"claude-code": "Bash|PowerShell", "antigravity": "run_command"}
_SMALL = 3_000
_CLAUDE_CUTS = 30_000
_PER_FILE, _MAX_FOUND, _MAX_WIDTH = 8, 120, 300

_QUIET = {
    "echo",
    "printf",
    "wait",
    "cd",
    "pushd",
    "popd",
    "export",
    "set",
    "source",
    ".",
    "true",
    "mkdir",
    "touch",
    "rm",
    "cp",
    "mv",
    "sleep",
    "clear",
}
# After a pipe, these print what the program before them found.
_PASS_ON = {"cut", "sort", "uniq", "tee"}
_WRAPPERS = {"sudo", "time", "env", "npx", "bunx", "uvx", "winpty", "call", "&"}
_RUN_WRAPPERS = {"uv", "poetry", "pipenv", "pdm", "hatch", "rye"}
_SEARCH = {
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "ag",
    "ack",
    "find",
    "fd",
    "ls",
    "dir",
    "tree",
    "findstr",
    "select-string",
}
_SEARCH |= {"get-childitem", "gci", "sls"}
_NOISE = {
    "pytest",
    "tox",
    "nox",
    "jest",
    "vitest",
    "mocha",
    "playwright",
    "cypress",
    "rspec",
    "phpunit",
    "tsc",
    "eslint",
    "ruff",
    "mypy",
    "pyright",
    "webpack",
    "vite",
    "gradle",
    "gradlew",
    "mvn",
    "mvnw",
    "make",
    "cmake",
    "ninja",
    "msbuild",
    "pip",
    "pip3",
    "ansible",
    "terraform",
}
# These say a lot for some words only: `npm install` is noise, `npm view` is an answer.
_NOISE_WORDS = {
    **dict.fromkeys(("npm", "pnpm", "yarn", "bun"), {"install", "i", "ci", "add", "test", "build"}),
    **dict.fromkeys(("cargo", "go", "dotnet"), {"build", "test", "install", "check", "restore"}),
    **dict.fromkeys(("docker", "podman"), {"build", "pull", "push", "logs"}),
    **dict.fromkeys(("uv", "poetry", "pdm"), {"sync", "install", "add", "pip", "lock"}),
    **dict.fromkeys(("bundle", "composer", "brew", "apt", "apt-get"), {"install", "update"}),
    "flutter": {"build", "test", "pub"},
    "kubectl": {"logs"},
}
# These show an answer, even for a program that is noisy otherwise.
_ANSWERS = {"--help", "-h", "--version", "list", "show", "freeze", "--json", "output", "state"}
_FOUND = re.compile(r"^((?:[A-Za-z]:)?[^\s:][^:]*):(\d+:.*)$")
_GENERATED = re.compile(
    r"(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|[^/]+\.lock|bun\.lockb?|"
    r"go\.sum|[^/]+\.min\.(?:js|css)|[^/]+\.map|[^/]+\.snap)$|(?:^|/)node_modules/"
)


def _segments(command: str, *, powershell: bool) -> list[list[list[str]]]:
    """Commands, each as the stages of its pipe, each as words."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=";|&()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = "`" if powershell else "\\"
    commands: list[list[list[str]]] = [[[]]]
    for word in lexer:
        if word in {"|", "|&"}:
            commands[-1].append([])
        elif word and not word.strip(";&|()") and word != "&":
            commands.append([[]])
        else:
            commands[-1][-1].append(word)
    return [c for c in commands if any(c)]


def _kind_of(words: list[str]) -> str:
    """What one program prints: nothing, noise, search results, a diff, or something to read."""
    names = [re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", w.lower()) for w in words]
    while names and (names[0] in _WRAPPERS or re.match(r"^\w+=", names[0])):
        names = names[1:]
    if not names:
        return "quiet"
    name, rest = PurePath(names[0].replace("\\", "/")).name, names[1:]
    if name in _RUN_WRAPPERS and rest[:1] == ["run"]:
        return _kind_of(rest[1:])
    if re.fullmatch(r"python[\d.]*|py", name):
        return _kind_of(rest[1:]) if rest[:1] == ["-m"] else "read"
    if name in _QUIET:
        return "quiet"
    if _ANSWERS & set(rest):
        return "search" if name in _SEARCH else "read"
    if name == "git":
        plain = [w for w in rest if not w.startswith("-")]
        if plain[:1] == ["grep"]:
            return "search"
        return "diff" if plain[:1] and plain[0] in {"diff", "show"} else "read"
    if name in _SEARCH:
        return "search"
    if name in _NOISE:
        return "noise"
    words_that_count = {w.split(":")[0] for w in rest if w != "run"}
    return "noise" if _NOISE_WORDS.get(name, set()) & words_that_count else "read"


def kind(command: str, *, powershell: bool = False) -> str:
    """Only a command that is clearly one kind counts. When in doubt it is something to read."""
    if "<<" in command or "$(" in command or "@'" in command:
        return "read"
    try:
        commands = _segments(command, powershell=powershell)
    except ValueError:
        return "read"
    kinds = set()
    for stages in commands:
        while len(stages) > 1 and stages[-1][:1] and stages[-1][0] in _PASS_ON:
            stages = stages[:-1]
        kinds.add(_kind_of(stages[-1]))
    kinds.discard("quiet")
    return kinds.pop() if len(kinds) == 1 else "read"


def _search(lines: list[str]) -> list[str]:
    """Name each file once, show its first matches, and count the rest."""
    out: list[str] = []
    shown, hidden, last, in_file = 0, 0, "", 0

    def close() -> None:
        if in_file > _PER_FILE:
            out.append(f"[{in_file - _PER_FILE} more in this file]")

    for line in lines:
        found = _FOUND.match(line)
        path, text = (found[1], found[2]) if found else ("", line)
        if path != last:
            close()
            last, in_file = path, 0
            if path and shown < _MAX_FOUND:
                out.append(path)
        if path:
            in_file += 1
            if in_file > _PER_FILE:
                continue
        if shown >= _MAX_FOUND:
            hidden += 1
            in_file = 0
            continue
        shown += 1
        out.append(text if len(text) <= _MAX_WIDTH else f"{text[:_MAX_WIDTH]} [line cut]")
    close()
    if hidden:
        out.append(f"[{hidden} more results. Search for something narrower, or open the file.]")
    return out


def _diff(text: str, command: str) -> str:
    """Lock files and built files change by the thousand lines and nobody reads them."""
    out = []
    for part in re.split(r"(?m)^(?=diff --git )", text):
        name = re.match(r"diff --git .* b/(.+)", part)
        lines = part.split("\n")
        path = name[1].strip('"') if name else ""
        if _GENERATED.search(path) and PurePath(path).name not in command and len(lines) > 30:
            part = f"{lines[0]}\n[{len(lines) - 1} lines of a generated file hidden]\n"
        out.append(part)
    return "".join(out)


def shorten(command: str, output: str, *, powershell: bool = False) -> str | None:
    """A shorter version of what a command printed, or None when it should stay as it is."""
    if os.environ.get("ARGUS_OUTPUT", "short").strip().lower() == "full":
        return None
    if len(output) <= _SMALL or "[Shortened by Argus." in output:
        return None
    what = kind(command, powershell=powershell)
    if what == "read":
        return None
    if what == "diff":
        short = _diff(output, command)
    else:
        from argus.quiet import condense, plain_lines

        short = "\n".join(_search(plain_lines(output))) if what == "search" else condense(output)
    return short if len(short) < len(output) * 0.8 else None


def _save(agent: str, folder: str, output: str, short: str, session: str) -> str:
    """Keep the full output, count what was saved, and say where the rest is."""
    import contextlib
    import sqlite3

    from argus.gitrepo import find_root, repo_name
    from argus.quiet import save_log
    from argus.state import SharedState
    from contracts.errors import ArgusError
    from contracts.events import make_event
    from gateway.token_saver import estimate_tokens

    short += f"\n[Shortened by Argus. Full output: {save_log(output)}]"
    # Counting is a bonus. It must never change what the agent gets.
    with contextlib.suppress(ArgusError, sqlite3.Error, OSError):
        root = find_root(Path(folder or "."))
        payload = {
            "kind": "output",
            "tokens": max(0, estimate_tokens(output) - estimate_tokens(short)),
            "before": estimate_tokens(output),
            "session": session,
        }
        event = make_event(
            agent_id=agent,
            repo=repo_name(root) if root else "local",
            event_type="tokens.saved",
            payload=payload,
        )
        state = SharedState()
        state.publish("argus.tokens", event)
        state.close()
    return short


def handle(raw: str, agent: str) -> dict[str, Any]:
    data = json.loads(raw)
    if agent == "antigravity":
        return _antigravity(data)
    command, folder = (data.get("tool_input") or {}).get("command"), str(data.get("cwd") or "")
    session, event = str(data.get("session_id") or ""), data.get("hook_event_name")
    if not isinstance(command, str):
        return {}
    if event == "PreToolUse":
        why = loops.refuse(agent, session, folder, command)
        return _say(event, permissionDecision="deny", permissionDecisionReason=why) if why else {}
    if event == "PostToolUseFailure":
        if data.get("is_interrupt"):
            return {}
        note = loops.failed(agent, session, folder, command, str(data.get("error") or ""))
        return _say(event, additionalContext=note) if note else {}
    loops.worked(session, folder, command)
    reply = data.get("tool_response")
    if not isinstance(reply, dict) or reply.get("isImage"):
        return {}
    output = reply.get("stdout")
    # Claude Code itself cuts anything longer down to a preview, so that saving is not ours.
    if not isinstance(output, str) or len(output) >= _CLAUDE_CUTS:
        return {}
    short = shorten(command, output, powershell=data.get("tool_name") == "PowerShell")
    if short is None:
        return {}
    short = _save(agent, folder, output, short, session)
    return _say("PostToolUse", updatedToolOutput={**reply, "stdout": short})


def _say(event: str, **words: Any) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": event, **words}}


def _antigravity(data: dict[str, Any]) -> dict[str, Any]:
    args = (data.get("toolCall") or {}).get("args") or {}
    command, output = args.get("CommandLine"), data.get("result")
    folders = data.get("workspacePaths") or [""]
    folder, session = str(data.get("cwd") or folders[0]), str(data.get("conversationId") or "")
    if not isinstance(command, str):
        return {}
    if data.get("hookEventName") == "PreToolUse":
        why = loops.refuse("antigravity", session, folder, command)
        return {"decision": "deny", "reason": why} if why else {}  # `main` adds the "allow".
    if not isinstance(output, str):
        return {}
    # The first lines say how the command ended. They always stay.
    top, mark, body = output.partition("Command output:\n")
    if not mark:
        top, body = "", output
    note = None
    if ended := re.search(r"exited with code (-?\d+)", top):
        if int(ended[1]):
            note = loops.failed("antigravity", session, folder, command, body or top)
        else:
            loops.worked(session, folder, command)
    short = shorten(command, body, powershell=os.name == "nt")
    if short is not None:
        output = top + mark + _save("antigravity", folder, body, short, session)
    elif not note:
        return {}
    return {"overwriteResult": f"{output}\n\n{note}" if note else output}


def main() -> int:
    agent = sys.argv[1] if len(sys.argv) > 1 else "claude-code"
    raw, answer = "", {}
    # A mistake in here must never stop the agent: the command then runs as if Argus wasn't there.
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        answer = handle(raw, agent)
    except Exception as exc:
        print(f"Argus left this command alone: {type(exc).__name__}", file=sys.stderr)
    # Antigravity takes an empty answer before a command as a no. "allow" is not an approval: it
    # still asks the person whenever it would have asked.
    if not answer and agent == "antigravity" and re.search(r'"hookEventName"\s*:\s*"Pre', raw):
        answer = {"decision": "allow"}
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
