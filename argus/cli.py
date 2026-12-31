"""The `argus` command."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from argus import gitrepo
from audit import verify_chain
from contracts.domain import Decision
from contracts.errors import ArgusError
from contracts.tools import VerifyChangeInput
from gateway.redaction import redact_secrets

if TYPE_CHECKING:
    from argus.service import ArgusService

OK, BLOCKED, FAILED = 0, 1, 2


def _service(args: argparse.Namespace) -> ArgusService:
    # A library prints a deprecation notice on import that means nothing to users.
    with contextlib.redirect_stderr(io.StringIO()):
        from argus.service import ArgusService  # Loaded late so `--help` stays fast.

    return ArgusService(ai=getattr(args, "ai", False))


def _root() -> Path:
    root = gitrepo.find_root(Path.cwd())
    if root is None:
        raise gitrepo.GitError("Run this inside a Git repository.")
    return root


def _clean(text: str) -> str:
    """Code under review is untrusted: no secrets and no terminal control codes in our output."""
    return "".join(c for c in redact_secrets(text) if c.isprintable())


def _github_escape(text: str, *, prop: bool = False) -> str:
    out = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return out.replace(":", "%3A").replace(",", "%2C") if prop else out


def _print_result(result: dict[str, Any], style: str) -> None:
    decision: Decision = result["decision"]
    if style == "json":
        findings = [
            {**f.model_dump(mode="json"), "quoted_line": _clean(f.quoted_line)}
            for f in result["findings"]
        ]
        print(json.dumps({**result, "decision": decision.value, "findings": findings}, indent=2))
        return
    heading = {
        Decision.PASS: "Argus: passed.",
        Decision.WARN: "Argus: passed with warnings.",
        Decision.BLOCK: "Argus: blocked.",
    }[decision]
    print(heading)
    for f in result["findings"]:
        blocking = f.severity.value in {"high", "critical"}
        message = _clean(f.message)
        print(f"\n  {_clean(f.file_path)}:{f.line_number}  {message} [{_clean(f.rule_id)}]")
        # Unknown passwords cannot be recognised for redaction, so never print a secret's line.
        if f.area.value != "secrets":
            print(f"    {_clean(f.quoted_line)}")
        if style == "github":
            level = "error" if blocking else "warning"
            where = _github_escape(_clean(f.file_path), prop=True)
            print(f"::{level} file={where},line={f.line_number}::{_github_escape(message)}")
    print(f"\n{result['summary']}")


def cmd_check(args: argparse.Namespace) -> int:
    code: str | None = None  # Only a commit check knows exactly which files it is about.
    if args.file is not None:
        raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        diff, change_id = raw.decode("utf-8", "replace"), f"file-{uuid4().hex[:12]}"
    elif args.base:
        diff, change_id = gitrepo.branch_diff(_root(), args.base)
    else:
        diff, change_id = gitrepo.staged_diff(_root())
        code = gitrepo.git(["write-tree"], _root()).strip()
    service = _service(args)
    result = service.check(
        "command-line",
        VerifyChangeInput.model_validate(
            {"repo": service.repo or "local", "diff": diff, "change_id": change_id}
        ),
        code=code,
    )
    if args.ai and not result["ai_reviewed"] and result["decision"] == Decision.PASS:
        result["decision"] = Decision.WARN  # The AI review was asked for and did not happen.
    unread = sum(ln.startswith("Binary files ") for ln in diff.splitlines())
    if unread:
        result["summary"] += f" {unread} binary file(s) were not read."
    _print_result(result, args.format)
    return BLOCKED if result["decision"] == Decision.BLOCK else OK


def cmd_hook(args: argparse.Namespace) -> int:
    if args.remove:
        removed = gitrepo.remove_hook(_root())
        print("Removed the Argus hook." if removed else "There is no Argus hook here.")
        return OK
    path = gitrepo.install_hook(_root())
    print(f"Every commit in this repository is now checked first.\nHook: {path}")
    return OK


def cmd_learn(args: argparse.Namespace) -> int:
    _root()
    added = _service(args).learn_from_reverts()
    print(f"Learned {added} new lesson(s) from reverted commits.")
    return OK


def cmd_lessons(args: argparse.Namespace) -> int:
    _root()
    service = _service(args)
    if args.approve:
        lesson = service.approve_lesson(args.approve)
        if lesson is None:
            print("No lesson with that id can be approved.", file=sys.stderr)
            return FAILED
        print(f"Approved. Agents will now see: {_clean(lesson.title)}")
        return OK
    lessons = [x for x in service.lessons().all_lessons() if x.repo == service.repo]
    if not lessons:
        print("No lessons yet. Run `argus learn` to read them from reverted commits.")
    for lesson in lessons:
        state = "shown to agents" if lesson.verified else "hidden from agents"
        if lesson.flagged_poison:
            state = "blocked: it tries to give agents instructions"
        elif lesson.needs_human_review:
            state = f"waiting for you: argus lessons --approve {lesson.id}"
        print(f"{_clean(lesson.summary)}\n  {state}\n")
    return OK


def cmd_claims(args: argparse.Namespace) -> int:
    _root()
    service = _service(args)
    if args.release:
        if not service.force_release(args.release):
            print("There is no active claim with that id.", file=sys.stderr)
            return FAILED
        print("Released.")
        return OK
    claims = service.active_claims(service.repo)
    if not claims:
        print("Nobody has reserved any files.")
    for c in claims:
        until = c.expires_at.astimezone().strftime("%H:%M")
        print(f"{_clean(c.agent_id)} until {until}: {_clean(', '.join(c.paths))}")
        print(f"  {_clean(c.reason)} ({c.claim_id})")
    return OK


def cmd_log(args: argparse.Namespace) -> int:
    _root()
    service = _service(args)
    for r in service.state.recent(service.repo, args.limit):
        when = r.timestamp.astimezone().strftime("%Y-%m-%d %H:%M")
        extra = r.payload.get("decision") or r.payload.get("status") or ""
        line = f"{when}  {r.agent_id}  {r.event_type}  {r.change_id or ''}  {extra}"
        print(_clean(line).rstrip())
    valid, broken, _ = verify_chain(service.state.read_all())
    if not valid:
        print(f"\nWarning: this history was altered at entry {broken}.")
        return BLOCKED
    print("\nThe history has not been altered.")
    return OK


def cmd_run(args: argparse.Namespace) -> int:
    from argus import proof
    from argus.quiet import run_quietly
    from argus.state import SharedState
    from contracts.events import make_event

    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        print("Say what to run, for example: argus run -- pytest", file=sys.stderr)
        return FAILED
    root = gitrepo.find_root(Path.cwd())
    # Taken before the run: this is the code that gets tested.
    code = proof.fingerprint(root) if root and proof.is_test_command(command) else None
    result = run_quietly(command)
    print(result.text)
    if root and code:
        with contextlib.suppress(ArgusError, sqlite3.Error):
            state = SharedState()
            repo = gitrepo.repo_name(root)
            proof.record(state, repo, command, code, result.exit_code, "command-line")
            state.close()
    saved = result.tokens_before - result.tokens_after
    if saved > 0:
        payload = {"kind": "output", "tokens": saved}
        # Counting is a bonus. It must never change what the command returned.
        with contextlib.suppress(ArgusError, sqlite3.Error):
            state = SharedState()
            state.publish(
                "argus.tokens",
                make_event(
                    agent_id="command-line",
                    repo=gitrepo.repo_name(root) if root else "local",
                    event_type="tokens.saved",
                    payload=payload,
                ),
            )
            state.close()
    return result.exit_code


def cmd_saved(args: argparse.Namespace) -> int:
    from argus.state import SharedState

    repo = gitrepo.repo_name(_root())
    totals = {"output": 0, "diff": 0}
    for event in SharedState().events("tokens.", repo=repo):
        totals[str(event.payload["kind"])] += int(event.payload["tokens"])
    print(f"About {sum(totals.values()):,} tokens saved in {_clean(repo)}.")
    print(f"  {totals['output']:,} of command output your agent did not have to read")
    print(f"  {totals['diff']:,} of changes your agent did not have to type out again")
    print("This is an estimate, at 4 characters per token. Shorter replies are not counted.")
    return OK


def _codex_settings(url: str | None) -> str:
    """Codex reads TOML. Its strings follow the same escaping rules as JSON."""
    if url:
        return (
            f"[mcp_servers.argus]\nurl = {json.dumps(url, ensure_ascii=False)}\n"
            'bearer_token_env_var = "ARGUS_TOKEN"'
        )
    return (
        f"[mcp_servers.argus]\ncommand = {json.dumps(sys.executable, ensure_ascii=False)}\n"
        'args = ["-P", "-m", "argus", "serve"]\nenv = { ARGUS_AGENT_ID = "codex" }'
    )


def cmd_watch(args: argparse.Namespace) -> int:
    from argus.state import SharedState
    from argus.stream import describe, follow_history, follow_kafka, kafka_settings

    settings = None if args.local else kafka_settings()
    if settings:
        events = follow_kafka(settings, from_start=args.all)
        source = "every computer that streams to your Kafka"
    else:
        events = follow_history(SharedState(), from_start=args.all)
        source = "this computer"
    print(f"Watching {source}. Press Ctrl+C to stop.", file=sys.stderr)
    try:
        for event in events:
            if args.blocked and event.payload.get("decision") != Decision.BLOCK.value:
                continue
            line = event.model_dump_json() if args.json else describe(event)
            if line:
                print(line if args.json else _clean(line), flush=True)
    except KeyboardInterrupt:
        pass
    return OK


def cmd_connect(args: argparse.Namespace) -> int:
    vscode = args.agent == "vscode"
    entry: dict[str, Any]
    if args.url:
        variable = "${ARGUS_TOKEN}" if args.agent == "claude-code" else "${env:ARGUS_TOKEN}"
        entry = {
            "type": "http",
            "url": args.url,
            "headers": {"Authorization": f"Bearer {variable}"},
        }
    else:
        entry = {
            "type": "stdio",
            "command": sys.executable,
            "args": ["-P", "-m", "argus", "serve"],
            "env": {"ARGUS_AGENT_ID": args.agent},
        }
    if args.agent == "codex":
        print(_codex_settings(args.url))
    else:
        print(json.dumps({"servers" if vscode else "mcpServers": {"argus": entry}}, indent=2))
    if args.url:
        print("Set ARGUS_TOKEN to this agent's token. Keep it out of Git.", file=sys.stderr)
    return OK


def cmd_team(args: argparse.Namespace) -> int:
    from argus.server import TeamTokens
    from argus.state import SharedState

    tokens = TeamTokens(SharedState())
    if args.add:
        print(tokens.add(args.add))
        print("This token is shown once. Give every agent its own.", file=sys.stderr)
    elif args.remove:
        if not tokens.remove(args.remove):
            print("Nobody has that name.", file=sys.stderr)
            return FAILED
        print(f"{_clean(args.remove)} can no longer connect.")
    else:
        members = tokens.members()
        if not members:
            print("Nobody has a token yet. Run `argus team --add NAME`.")
        for name, since in members:
            print(f"{_clean(name)}  since {since.astimezone():%Y-%m-%d}")
    return OK


def cmd_serve(args: argparse.Namespace) -> int:
    from argus.server import serve, serve_team

    if not args.team:
        serve()
        return OK
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "Traffic is not encrypted. Use a private network or put HTTPS in front.",
            file=sys.stderr,
        )
    serve_team(args.host, args.port)
    return OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="argus", description="Safety checks for AI coding agents."
    )
    sub = parser.add_subparsers(required=True, metavar="command")

    check = sub.add_parser("check", help="check a change; exits with 1 if it is blocked")
    source = check.add_mutually_exclusive_group()
    source.add_argument(
        "--staged", action="store_true", help="what you are about to commit (default)"
    )
    source.add_argument("--base", metavar="REF", help="everything on this branch since REF")
    source.add_argument("--file", metavar="DIFF", help="a saved diff, or - to read it from input")
    check.add_argument(
        "--ai", action="store_true", help="also ask the AI reviewer (sends the diff)"
    )
    check.add_argument("--format", choices=["text", "json", "github"], default="text")
    check.set_defaults(run=cmd_check)

    hook = sub.add_parser("hook", help="check every commit in this repository automatically")
    hook.add_argument("--remove", action="store_true")
    hook.set_defaults(run=cmd_hook)

    sub.add_parser("learn", help="read lessons from reverted commits").set_defaults(run=cmd_learn)
    lessons = sub.add_parser("lessons", help="list lessons, or approve one")
    lessons.add_argument("--approve", metavar="ID")
    lessons.set_defaults(run=cmd_lessons)
    claims = sub.add_parser("claims", help="show who has reserved which files")
    claims.add_argument("--release", metavar="ID", help="free files held by an agent that crashed")
    claims.set_defaults(run=cmd_claims)

    log = sub.add_parser("log", help="show the history and check it was not altered")
    log.add_argument("--limit", type=int, default=20)
    log.set_defaults(run=cmd_log)

    quiet = sub.add_parser("run", help="run a command and shorten its output for your agent")
    quiet.add_argument("command", nargs=argparse.REMAINDER, metavar="-- command")
    quiet.set_defaults(run=cmd_run)
    sub.add_parser("saved", help="show how many tokens Argus saved here").set_defaults(
        run=cmd_saved
    )

    watch = sub.add_parser("watch", help="follow what every agent is doing, live")
    watch.add_argument("--blocked", action="store_true", help="only show blocked changes")
    watch.add_argument("--all", action="store_true", help="start with everything so far")
    watch.add_argument("--json", action="store_true", help="print full events for other programs")
    watch.add_argument("--local", action="store_true", help="ignore Kafka, only this computer")
    watch.set_defaults(run=cmd_watch)

    connect = sub.add_parser("connect", help="print the settings your coding agent needs")
    connect.add_argument(
        "agent", nargs="?", default="agent", help="e.g. claude-code, codex, cursor, vscode"
    )
    connect.add_argument("--url", help="use a team server, e.g. http://server:8300/mcp")
    connect.set_defaults(run=cmd_connect)

    team = sub.add_parser("team", help="list, add or remove agents on a team server")
    change = team.add_mutually_exclusive_group()
    change.add_argument("--add", metavar="NAME")
    change.add_argument("--remove", metavar="NAME")
    team.set_defaults(run=cmd_team)
    server = sub.add_parser("serve", help="start the MCP server (agents run this)")
    server.add_argument("--team", action="store_true", help="serve a whole team over HTTP")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8300)
    server.set_defaults(run=cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    # Git sets these inside hooks; they would point child commands at the wrong place.
    os.environ.pop("GIT_DIR", None)
    try:
        return int(args.run(args))
    except ArgusError as exc:
        print(f"Argus could not finish: {_clean(exc.message)}", file=sys.stderr)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Argus could not finish: {_clean(str(exc))}", file=sys.stderr)
    return FAILED


def run() -> None:
    raise SystemExit(main())
