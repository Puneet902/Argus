"""`argus secure`: the security check before an app goes online, for people who aren't engineers.

It looks in four places, says what each problem means in plain words, and remembers what it found.
Running it again shows what was fixed. It reads code, packages and old commits. It does not attack
a running app, so it is not a penetration test, and it says so.
"""

from __future__ import annotations

import html
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from string import Template

from argus import known
from argus.gitrepo import git
from argus.launch import audit, is_listed_as_ignored
from argus.report import build as build_report
from argus.state import SharedState
from contracts.domain import RiskArea, StaticFinding
from contracts.events import make_event
from gateway.redaction import redact_secrets

CHECKED = "security.checked"
CODE, PACKAGES, OLD, SETUP = "code", "packages", "old", "setup"
PARTS = {
    CODE: "Your code",
    PACKAGES: "Packages you use",
    OLD: "Old passwords in Git",
    SETUP: "How it's set up",
}
_MOST_KEPT = 300

# What someone could do with each kind of mistake, for a reader who has never heard its name.
_RISK = {
    RiskArea.AUTH: "Someone could get into an account that isn't theirs.",
    RiskArea.INPUT: "Someone could type something that your app runs as a command, and read or "
    "change your data.",
    RiskArea.SECRETS: "Anyone who sees your code could use this key or password as if they were "
    "you.",
    RiskArea.CRYPTO: "Something meant to be secret could be guessed or read.",
    RiskArea.FILES: "Someone could read or replace files on your server.",
    RiskArea.DEPS: "Your app could run code written by an attacker.",
    RiskArea.LOGGING: "Private details could end up where others can read them.",
    RiskArea.NETWORK: "Someone could listen in, or use your server to reach places they shouldn't.",
    RiskArea.DESERIALIZATION: "Someone could send data that makes your server run their code.",
    RiskArea.CONFIG: "A setting leaves a door open that should be closed.",
}
# The gap as `argus audit` words it, what could happen, and the way out.
_SETUP = (
    (
        r"is in Git",
        "Anyone who can see the project can read the passwords in this file.",
        "Take the file out of Git, and replace every password and key in it.",
    ),
    (
        r"\.gitignore",
        "Your passwords could end up in Git, where others can read them.",
        "Add a line with .env to the .gitignore file.",
    ),
    (
        r"no tests",
        "A later change could break sign-in or payments without anyone noticing.",
        "Write tests for the things that must never break, such as sign-in and payments.",
    ),
    (
        r"lock file",
        "An update you never saw could bring in a bad package.",
        "Run the install once more and keep the lock file it makes in Git.",
    ),
    (
        r"password is tried",
        "A program could guess passwords all night until one works.",
        "Allow about 5 wrong tries, then make that person wait. Test it.",
    ),
    (
        r"security headers",
        "If something bad gets into a page, browsers won't help to stop it.",
        "Send Content-Security-Policy and X-Content-Type-Options with every page.",
    ),
    (
        r"as root",
        "Someone who breaks into the app would control the whole container.",
        "Add a USER line, so the app runs without full rights.",
    ),
    (
        r"pull request",
        "A stranger could steal the keys your project uses on GitHub.",
        "Use pull_request instead of pull_request_target, or don't check out their code.",
    ),
)


@dataclass(frozen=True)
class Issue:
    id: str
    part: str
    serious: bool
    what: str
    risk: str
    where: str
    fix: str


@dataclass
class Fixed:
    issue: Issue
    found: datetime
    fixed: datetime


@dataclass
class Result:
    repo: str
    issues: list[Issue]
    looked_at: dict[str, str]  # Part and how much was read there. Missing means not checked.
    not_checked: list[str] = field(default_factory=list)
    fixed: list[Fixed] = field(default_factory=list)
    first_seen: dict[str, datetime] = field(default_factory=dict)
    stopped: int = 0  # Commits that were blocked before they got in.

    @property
    def serious(self) -> list[Issue]:
        return [i for i in self.issues if i.serious]

    @property
    def minor(self) -> list[Issue]:
        return [i for i in self.issues if not i.serious]


def _issue(part: str, serious: bool, key: str, what: str, risk: str, where: str, fix: str) -> Issue:
    number = sha256(f"{part}\0{key}".encode("utf-8", "replace")).hexdigest()[:16]
    texts = [redact_secrets(" ".join(t.split()))[:300] for t in (what, risk, where, fix)]
    return Issue(number, part, serious, *texts)


def _from_code(f: StaticFinding, serious: bool) -> Issue:
    what, _, fix = f.message.partition(": ")
    if not fix:
        what, _, fix = f.message.partition("; ")
    if f.area == RiskArea.SECRETS and not fix:
        fix = "Make a new key, keep it in a .env file that is not in Git, and cancel this one."
    return _issue(
        CODE,
        serious,
        f"{f.rule_id}\0{f.file_path}\0{f.quoted_line.strip()}",  # Lines move. Their text doesn't.
        what,
        _RISK.get(f.area, _RISK[RiskArea.CONFIG]),
        f"{f.file_path}:{f.line_number}",
        fix[:1].upper() + fix[1:] if fix else f"Look up rule {f.rule_id} and change this line.",
    )


def _from_package(h: known.Hole) -> Issue:
    p = h.package
    if h.harmful:
        what, risk = f"{p.name} is a harmful package", "It was made to attack whoever installs it."
        fix = f"Remove {p.name} now, and replace every key and password this computer could read."
    else:
        more = f", and {h.count - 1} more" if h.count > 1 else ""
        what = f"{p.name} {p.version} has a known hole: {h.what}{more}"
        risk = "Attackers know about it too, and try it on every app they can find."
        if p.dev:
            risk = "Only your building tools use it, so visitors can't reach it."
        fix = (
            f"Update {p.name} to {h.fixed_in} or newer, then run your tests."
            if h.fixed_in
            else f"Not every problem has a fixed version yet. Update {p.name}, or replace it."
        )
    return _issue(
        PACKAGES, h.serious, f"{p.registry}\0{p.name}\0{p.version}", what, risk, p.file, fix
    )


def _from_history(s: known.OldSecret) -> Issue:
    return _issue(
        OLD,
        True,
        f"{s.file}\0{sha256(s.line.encode('utf-8', 'replace')).hexdigest()}",
        f"{s.what} was removed from the code, but old commits still show it",
        "Anyone who can see the project can look back and use it.",
        f"{s.file}, commit {s.commit}",
        "Cancel it where it was made and create a new one. Deleting it from the code isn't enough.",
    )


def check(root: Path, repo: str, *, online: bool = True, ask: known.Fetch = known.fetch) -> Result:
    names = [
        n
        for n in git(["ls-files", "--cached", "--others", "--exclude-standard", "-z"], root).split(
            "\0"
        )
        if n
    ]
    code = audit(root)
    issues = [_from_code(f, True) for f in code.serious]
    issues += [_from_code(f, False) for f in code.minor]
    for serious, text in code.gaps:
        what = text.split(". ")[0].removesuffix(".")
        mark, risk, fix = next(
            (known_gap for known_gap in _SETUP if re.search(known_gap[0], text)),
            (what, _RISK[RiskArea.CONFIG], text),
        )
        # Not the wording: if that changes in a new version, the old one would look fixed.
        file = re.match(r"\S*[./]\S*|Dockerfile", text)
        key = f"{mark}\0{file[0] if file else ''}"
        issues.append(_issue(SETUP, serious, key, what, risk, "The whole project", fix))
    out = Result(repo, issues, {CODE: f"{code.files:,} files", SETUP: "the whole project"})
    if code.skipped:
        out.not_checked.append(f"{code.skipped} files could not be read.")
    if code.ignored:
        out.not_checked.append(f"{code.ignored} files are left out by .argusignore.")

    listed, unread = known.packages(root, names)
    out.not_checked += [
        f"{name} could not be read, so its packages were skipped." for name in unread
    ]
    if not online:
        out.not_checked.append("Packages were not looked up, because that is switched off here.")
    elif listed:
        holes = known.look_up(listed, ask=ask)
        if holes.problem:
            out.not_checked.append(holes.problem)
        if holes.packages:
            out.looked_at[PACKAGES] = f"{holes.packages:,} packages"
            out.issues += [_from_package(h) for h in holes.found]
    elif any(
        re.search(r"(?:^|/)(?:package\.json|pyproject\.toml|requirements.*\.txt)$", n)
        for n in names
    ):
        out.not_checked.append(
            "Packages were not checked: there is no lock file with exact versions."
        )
    else:
        out.looked_at[PACKAGES] = "no packages"

    old = known.old_secrets(root, skip=is_listed_as_ignored(root))
    out.looked_at[OLD] = "every commit"
    out.issues += [_from_history(s) for s in old]
    out.issues = list({i.id: i for i in out.issues}.values())
    out.issues.sort(key=lambda i: (not i.serious, list(PARTS).index(i.part), i.where))
    return out


def remember(state: SharedState, out: Result, agent: str = "command-line") -> None:
    """Compare with earlier checks, then write this one down."""
    open_now: dict[str, tuple[Issue, datetime]] = {}
    done: dict[str, Fixed] = {}

    def add(when: datetime, issues: list[Issue], parts: list[str]) -> None:
        here = {i.id for i in issues}
        for key, (issue, found) in list(open_now.items()):
            if key not in here and issue.part in parts:  # A part nobody looked at isn't fixed.
                done[key] = Fixed(issue, found, when)
                del open_now[key]
        for issue in issues:
            done.pop(issue.id, None)  # It came back.
            open_now[issue.id] = (issue, open_now.get(issue.id, (issue, when))[1])

    for event in state.events(CHECKED, repo=out.repo):
        issues = [Issue(**i) for i in event.payload["issues"]]
        add(event.timestamp, issues, list(event.payload["parts"]))
    add(datetime.now(UTC), out.issues, list(out.looked_at))
    out.fixed = sorted(done.values(), key=lambda f: f.fixed, reverse=True)
    out.first_seen = {key: found for key, (_, found) in open_now.items()}
    out.stopped = build_report(state, out.repo, 3650).blocked
    kept = out.issues[:_MOST_KEPT]
    # When the list is cut short, a missing problem must not look like a fixed one.
    parts = list(out.looked_at) if len(kept) == len(out.issues) else []
    payload = {"issues": [asdict(i) for i in kept], "parts": parts}
    event = make_event(agent_id=agent, repo=out.repo, event_type=CHECKED, payload=payload)
    state.publish("argus.security", event)


def lookups_allowed(private: Callable[[], bool]) -> bool:
    off = os.environ.get("ARGUS_PACKAGES", "on").strip().lower() in {"off", "0", "false", "no"}
    return not off and not private()


NOT_A_TEST = (
    "Argus did not attack the running app. Before you take payments or store private data, have "
    "that done too, by a security tester or with a tool such as OWASP ZAP."
)


def to_text(out: Result) -> str:
    """For the agent: what is wrong, where, and how to fix it."""
    lines: list[str] = []
    for title, issues in (("FIX BEFORE LAUNCH", out.serious), ("WORTH A LOOK", out.minor)):
        if not issues:
            continue
        lines.append(f"{title}: {len(issues)}")
        groups: dict[tuple[str, str], list[Issue]] = {}
        for i in issues:
            groups.setdefault((i.what, i.fix), []).append(i)
        for (what, fix), group in groups.items():
            where = ", ".join(i.where for i in group[:6])
            more = f" and {len(group) - 6} more" if len(group) > 6 else ""
            lines += [f"- {what}", f"  Where: {where}{more}", f"  Fix: {fix}"]
        lines.append("")
    if out.fixed:
        lines.append(f"Fixed so far: {len(out.fixed)}")
    lines += [f"Not checked: {text}" for text in out.not_checked]
    if out.serious:
        lines.append("Fix these, run your tests, then run this again to prove it.")
    else:
        lines.append("Nothing serious found.")
    return "\n".join([*lines, NOT_A_TEST])


def _steps(found: datetime, fixed: datetime | None) -> str:
    def day(when: datetime) -> str:
        local = when.astimezone()
        return f"{local.day} {local:%b, %H:%M}"

    last = f"<li class=on>Fixed<small>{day(fixed)}</small></li>" if fixed else "<li>Fixed</li>"
    return (
        f"<ol class=steps><li class=on>Found<small>{day(found)}</small></li>"
        f"<li class=on>Fix suggested<small>{day(found)}</small></li>{last}</ol>"
    )


def to_html(out: Result) -> str:
    def esc(text: object) -> str:
        return html.escape(str(text))

    def card(issue: Issue, found: datetime, fixed: datetime | None = None) -> str:
        fix = "" if fixed else f"<dt>How to fix it</dt><dd>{esc(issue.fix)}</dd>"
        return (
            f"<article class='{issue.part}{' done' if fixed else ''}'><h3>{esc(issue.what)}</h3>"
            f"<dl><dt>Where</dt><dd><code>{esc(issue.where)}</code></dd>"
            f"<dt>What could happen</dt><dd>{esc(issue.risk)}</dd>{fix}</dl>"
            f"{_steps(found, fixed)}</article>"
        )

    now = datetime.now(UTC)
    count = len(out.serious)
    if count:
        big, top = str(count), f"{'problem' if count == 1 else 'problems'} to fix before launch"
    else:
        big, top = "All clear", "Nothing serious found"
    facts = [(len(out.minor), "worth a look"), (len(out.fixed), "fixed so far")]
    if out.stopped:
        facts.append((out.stopped, f"unsafe commit{'s' * (out.stopped != 1)} stopped"))
    places = ""
    for part, name in PARTS.items():
        bad = sum(i.part == part for i in out.serious)
        small = sum(i.part == part for i in out.minor)
        read = out.looked_at.get(part)
        if read is None:
            number, words, read = "?", "not checked", "See below why"
        elif bad:
            number, words = str(bad), "to fix"
        else:
            number, words = "0", f"to fix, {small} to look at" if small else "to fix"
        places += (
            f"<li class='{part}{'' if number not in '0?' else ' calm'}'><h3>{name}</h3>"
            f"<b>{number}</b><span>{words}</span><small>Read: {esc(read)}</small></li>"
        )
    body = f"<section><h2>Where Argus looked</h2><ul class=places>{places}</ul></section>"
    total = count + len(out.minor) + len(out.fixed)
    if out.fixed and total:
        share = len(out.fixed) * 100 // total
        body += (
            f"<section><h2>{len(out.fixed)} of {total} fixed</h2>"
            f"<div class=road><i style='width:{max(share, 3)}%'></i></div></section>"
        )
    minor = out.minor
    for title, issues in (("Fix before launch", out.serious), ("Worth a look", minor)):
        if issues:
            cards = "".join(card(i, out.first_seen.get(i.id, now)) for i in issues[:60])
            more = f"<p>And {len(issues) - 60} more.</p>" if len(issues) > 60 else ""
            inside = f"<div class=cards>{cards}</div>{more}"
            if issues is minor:
                inside = f"<details><summary>Show all {len(issues)}</summary>{inside}</details>"
            body += f"<section><h2>{title}</h2>{inside}</section>"
    if out.fixed:
        cards = "".join(card(f.issue, f.found, f.fixed) for f in out.fixed[:30])
        body += f"<section><h2>Already fixed</h2><div class=cards>{cards}</div></section>"
    notes = "".join(f"<li>{esc(n)}</li>" for n in [*out.not_checked, NOT_A_TEST])
    body += f"<section><h2>What Argus didn't check</h2><ul class=notes>{notes}</ul></section>"
    page = Template((Path(__file__).parent / "secure.html").read_text(encoding="utf-8"))
    dog = (Path(__file__).parent / "savings.html").read_text(encoding="utf-8")
    return page.substitute(
        big=big,
        size="" if count else "words",
        top=esc(top),
        where=esc(out.repo),
        facts="".join(f"<div><b>{n}</b> {esc(words)}</div>" for n, words in facts),
        body=body,
        dog=dog[dog.index('<svg class="dog"') : dog.index("</svg>") + 6],
        made=f"{datetime.now():%d %b %Y, %H:%M}",
    )
