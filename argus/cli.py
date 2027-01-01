"""The `argus` command."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sqlite3
import sys
import webbrowser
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


def cmd_audit(args: argparse.Namespace) -> int:
    from argus.launch import audit
    from graphs import make_plan

    found = audit(_root())
    must = [text for serious, text in found.gaps if serious]
    could = [text for serious, text in found.gaps if not serious]
    for title, texts, findings in (
        ("Fix before launch", must, found.serious),
        ("Worth a look", could, found.minor),
    ):
        if not texts and not findings:
            continue
        print(f"{title}: {len(texts) + len(findings)}")
        for text in texts:
            print(f"  {_clean(text)}")
        groups: dict[str, list[Any]] = {}
        for f in findings:
            groups.setdefault(f.rule_id, []).append(f)
        for rule_id, group in groups.items():
            print(f"  {_clean(group[0].message)} [{rule_id}]")
            for f in group[:5]:
                print(f"    {_clean(f.file_path)}:{f.line_number}")
            if len(group) > 5:
                print(f"    and {len(group) - 5} more")
        print()
    if args.idea:
        print("Argus can't check these from the code. Do them yourself:")
        for step in make_plan(args.idea).launch:
            print(f"  [ ] {step}")
        print()
    left_out = f" {found.skipped} could not be read." if found.skipped else ""
    if found.ignored:
        left_out += f" {found.ignored} skipped by .argusignore."
    result = "Nothing serious found." if found.ready else "Not ready yet."
    print(f"{result} Read {found.files} files, without tests and packages you installed.{left_out}")
    print("This finds common mistakes. It does not replace a security review by a person.")
    return OK if found.ready else BLOCKED


def cmd_secure(args: argparse.Namespace) -> int:
    from argus import secure

    with contextlib.redirect_stderr(io.StringIO()):  # See `_service`.
        from argus.service import uses_private_registry
    from argus.state import SharedState, default_db_path

    root = _root()
    online = not args.offline and secure.lookups_allowed(lambda: uses_private_registry(root))
    found = secure.check(root, gitrepo.repo_name(root), online=online)
    state = SharedState()
    secure.remember(state, found)
    state.close()
    print("".join(c for c in secure.to_text(found) if c.isprintable() or c == "\n"))
    path = Path(args.out) if args.out else default_db_path().parent / "secure.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secure.to_html(found), encoding="utf-8")
    print(f"Report for the user: {path}")
    if args.page and not args.out:
        webbrowser.open(path.resolve().as_uri())
    return BLOCKED if found.serious else OK


def _saves(agent: str) -> str:
    from argus.thrift import MATCHERS

    if agent not in MATCHERS:
        return ""
    return (
        "Long command output is shortened, and an agent that repeats a failing command is stopped."
        "\nSee what you save with: argus saved --page\n"
    )


def cmd_hook(args: argparse.Namespace) -> int:
    if args.agent:
        from argus import agenthook

        path, changed = agenthook.switch(_root(), args.agent, on=not args.remove)
        if args.remove:
            print(f"Removed Argus from {path}." if changed else "Argus wasn't switched on there.")
            return OK
        print(
            f"When {args.agent} says it's done, Argus now checks if that's true.\n"
            f"{_saves(args.agent)}Settings: {path}\nThis file is for your computer only, so keep it out of Git.\n"
            "Start a new session for it to take effect."
        )
        if args.agent == "antigravity":
            print("Antigravity can't show Argus's result to you. See it with: argus score")
        if args.agent == "codex":
            print("Codex asks you to trust new hooks once: type /hooks in Codex.")
        return OK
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
        payload = {"kind": "output", "tokens": saved, "before": result.tokens_before}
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


def cmd_truth(args: argparse.Namespace) -> int:
    from argus import agenthook
    from argus.state import SharedState
    from argus.truth import Verdict, check_claims, gather

    if args.hook:
        # A mistake in here must never stop the agent from working.
        try:
            raw = sys.stdin.buffer.read().decode("utf-8", "replace")
            answer = agenthook.handle(raw, args.agent)
        except Exception as exc:
            print(f"Argus skipped this check: {_clean(str(exc))[:300]}", file=sys.stderr)
            answer = {}
        if answer:
            print(json.dumps(answer))
        return OK
    root = _root()
    if args.file in {None, "-"}:
        text = sys.stdin.buffer.read().decode("utf-8", "replace")
    else:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    if args.base.startswith("-"):
        raise gitrepo.GitError(f"Not a valid branch or commit: {args.base}")
    start = gitrepo.git(["merge-base", args.base, "HEAD"], root).strip()
    state = SharedState()
    repo = gitrepo.repo_name(root)
    seen = gather(state, repo, root, start=start, start_head=None)
    claims = check_claims(text, seen) if seen else []
    if not claims:
        print("Argus found nothing here that it can check.")
        return OK
    agenthook.record(state, repo, args.agent, claims)
    words = {Verdict.TRUE: "TRUE", Verdict.FALSE: "FALSE", Verdict.UNPROVEN: "NOT PROVEN"}
    for c in claims:
        print(f"{words[c.verdict]:<11} {_clean(c.said)}\n{'':<11} {_clean(c.fact)}")
        if args.format == "github" and c.verdict is Verdict.FALSE:
            line = _github_escape(_clean(f'"{c.said}" {c.fact}'))
            print(f"::warning title=Not true::{line}")
    false = sum(c.verdict is Verdict.FALSE for c in claims)
    print(f"\n{len(claims)} claim(s) checked, {false} false.")
    return BLOCKED if false and args.format != "github" else OK


def cmd_report(args: argparse.Namespace) -> int:
    from argus import report
    from argus.state import SharedState, default_db_path

    if args.share:
        name = "".join(c for c in args.share if c.isalnum() or c in "-_ ").strip()[:40]
        if not name:
            raise gitrepo.GitError("Use a name with letters or numbers in it.")
        made = report.build(SharedState(), None, args.days)
        path = Path(args.out) if args.out else default_db_path().parent / f"score-{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(report.share(made, name), indent=2, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        print(f"{text}\n\nSaved: {path}\nThat is all that's in it: numbers, no code or messages.")
        return OK
    if args.combine:
        made = report.combine([Path(name) for name in args.combine])
    else:
        made = report.build(SharedState(), gitrepo.repo_name(_root()), args.days)
    if args.html:
        path = Path(args.out) if args.out else default_db_path().parent / "report.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.to_html(made), encoding="utf-8")
        print(f"Saved: {path}")
        return OK
    if not made.agents:
        print("No claims checked yet. Switch it on with `argus hook claude-code`.")
        return OK
    print(f"{'Agent':<20} {'True':>5}  Claims  False  Not proven")
    for a in made.agents:
        unsure = a.claims - a.true - a.false
        print(
            f"{_clean(a.agent)[:20]:<20} {a.percent:>4}%  {a.claims:>6}  {a.false:>5}  {unsure:>10}"
        )
    for name, a in made.people:
        print(f"  {_clean(name)}, {_clean(a.agent)}: {a.percent}% of {a.claims}")
    print(f"\nThe last {made.days} days in {_clean(made.repo)}. First answers only.")
    return OK


def cmd_saved(args: argparse.Namespace) -> int:
    from argus import savings
    from argus.state import SharedState, default_db_path

    repo = None if args.all else gitrepo.repo_name(_root())
    found = savings.build(SharedState(), repo, args.price)
    if args.page or args.out:
        path = Path(args.out) if args.out else default_db_path().parent / "savings.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(savings.to_html(found), encoding="utf-8")
        print(f"Saved: {path}")
        if not args.out:
            webbrowser.open(path.resolve().as_uri())
        return OK
    print(_clean(f"About {found.total:,} tokens saved in {found.where}."))
    print(f"  Today: {found.today:,}   The last 7 days: {found.week:,}")
    if found.before:
        print(f"  Long output went from {found.before:,} to {found.after:,} tokens.")
    if found.diffs:
        print(f"  {found.diffs:,} of changes your agent did not have to type out again")
    if found.caught:
        print(f"  Loops caught: {found.caught}. Repeat runs stopped: {found.stopped}.")
    if found.money is not None:
        print(f"  At ${args.price:g} per million tokens, that is about ${found.money:,.2f}.")
    print("This is an estimate, at 4 characters per token. Shorter replies are not counted.")
    print("See it as a page: argus saved --page")
    return OK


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
    from argus import setup

    if args.agent == "codex":
        print(setup.codex_block(args.url))
    else:
        key = "servers" if args.agent == "vscode" else "mcpServers"
        print(json.dumps({key: {"argus": setup.entry(args.agent, args.url)}}, indent=2))
    if args.url:
        print("Set ARGUS_TOKEN to this agent's token. Keep it out of Git.", file=sys.stderr)
    return OK


def cmd_setup(args: argparse.Namespace) -> int:
    """Connect the agent, check every commit, and check what the agent says."""
    from argus import agenthook, setup

    root = _root()
    print(f"Connected. Settings: {setup.connect(root, args.agent)}")
    try:
        print(f"Every commit is checked first. Hook: {gitrepo.install_hook(root)}")
    except gitrepo.GitError as exc:  # The project has its own hook. Say how to add Argus to it.
        print(f"Commits are not checked yet. {_clean(exc.message)}")
    if args.agent in agenthook.AGENTS:
        path, _ = agenthook.switch(root, args.agent, on=True)
        print(f"What {args.agent} says is checked when it's done. Settings: {path}")
        print(_saves(args.agent), end="")
    if args.agent != "codex":
        print("These settings are for your computer only, so keep them out of Git.")
    else:
        print("Codex asks you to trust new hooks once: type /hooks in Codex.")
    print(f"Done. Restart {args.agent} to start using Argus.")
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


def _price(text: str) -> float:
    value = float(text)
    if not 0 < value <= 10_000:  # Also turns away "nan".
        raise argparse.ArgumentTypeError("use a price such as 3")
    return value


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

    audit = sub.add_parser("audit", help="read the whole project before it goes live")
    audit.add_argument("--idea", metavar="TEXT", help="also list what only a person can check")
    audit.set_defaults(run=cmd_audit)

    hook = sub.add_parser("hook", help="check every commit, or what an agent says, automatically")
    hook.add_argument(
        "agent",
        nargs="?",
        choices=["claude-code", "codex", "antigravity"],
        help="check this agent's answers when it says it's done",
    )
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
    safe = sub.add_parser("secure", help="check if an app is safe to put online, with a report")
    safe.add_argument("--page", action="store_true", help="open the report in your browser")
    safe.add_argument("--offline", action="store_true", help="don't look up packages at osv.dev")
    safe.add_argument("--out", metavar="FILE", help="save the report here and don't open it")
    safe.set_defaults(run=cmd_secure)

    saved = sub.add_parser("saved", help="show how many tokens Argus saved here")
    saved.add_argument("--page", action="store_true", help="open it as a page in your browser")
    saved.add_argument("--all", action="store_true", help="count every project on this computer")
    saved.add_argument(
        "--price", type=_price, metavar="DOLLARS", help="what you pay for a million input tokens"
    )
    saved.add_argument("--out", metavar="FILE", help="save the page here and don't open it")
    saved.set_defaults(run=cmd_saved)

    truth = sub.add_parser("truth", help="check if what an agent says it did is true")
    truth.add_argument("--file", metavar="TEXT", help="the message to check, or - for input")
    truth.add_argument("--base", metavar="REF", default="HEAD", help="where its work started")
    truth.add_argument("--agent", default="command-line", help="whose message it is")
    truth.add_argument("--format", choices=["text", "github"], default="text")
    truth.add_argument("--hook", action="store_true", help=argparse.SUPPRESS)
    truth.set_defaults(run=cmd_truth)
    score = sub.add_parser("score", help="show which agent tells the truth, and make a report")
    score.add_argument("--days", type=int, default=30)
    score.add_argument("--html", action="store_true", help="save a page you can share")
    pick = score.add_mutually_exclusive_group()
    pick.add_argument(
        "--share", metavar="NAME", help="save your numbers, from all projects, to send to someone"
    )
    pick.add_argument(
        "--combine", metavar="FILE", nargs="+", help="add up the score files of several people"
    )
    score.add_argument("--out", metavar="FILE", help="where to save the page")
    score.set_defaults(run=cmd_report)

    watch = sub.add_parser("watch", help="follow what every agent is doing, live")
    watch.add_argument("--blocked", action="store_true", help="only show blocked changes")
    watch.add_argument("--all", action="store_true", help="start with everything so far")
    watch.add_argument("--json", action="store_true", help="print full events for other programs")
    watch.add_argument("--local", action="store_true", help="ignore Kafka, only this computer")
    watch.set_defaults(run=cmd_watch)

    setup = sub.add_parser("setup", help="set up everything for your coding agent in one go")
    setup.add_argument("agent", choices=("claude-code", "codex", "antigravity", "cursor", "vscode"))
    setup.set_defaults(run=cmd_setup)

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
