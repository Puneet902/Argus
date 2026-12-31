"""Proof that the tests passed on exactly this code.

`argus run -- <test command>` records the result together with a fingerprint of every file. A later
check compares that with what is being committed, so "all tests pass" is a fact, not a claim.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from argus.gitrepo import GitError, git
from contracts.events import make_event
from gateway.redaction import redact_secrets

if TYPE_CHECKING:
    from argus.state import SharedState

EVENT = "proof.tests"
_TOPIC = "argus.agent.events"
_RUNNERS = {"pytest", "py.test", "tox", "nox", "jest", "vitest", "mocha", "ava", "phpunit", "rspec"}
_WITH_TEST = {
    *("npm", "yarn", "pnpm", "bun", "deno", "go", "cargo", "mvn", "mvnw", "gradle", "gradlew"),
    *("dotnet", "make", "just", "rake", "swift", "mix", "flutter", "dart", "bazel", "playwright"),
}
_WRAPPERS = {"npx", "bunx", "uv", "poetry", "pipenv", "hatch", "pdm", "rye", "run", "exec", "dlx"}
_NOT_A_RUN = {
    "--version",
    "-V",
    "--help",
    "-h",
    "--collect-only",
    "--co",
    "--listTests",
    "--list",
    "--dry-run",
    "--no-run",
}
_TEST_WORD = re.compile(
    r"^(?:tests?|t|nextest|check|verify|[\w-]*tests?(?::[\w:-]+)?)$|^:?[\w:]*test$"
)
# Files that cannot change what a test does, such as notes and reports the tests write.
_NO_CODE = re.compile(
    r"\.(?:md|markdown|rst|adoc|log|png|jpe?g|gif|ico|pdf|lcov)$"
    r"|(?:^|/)(?:\.coverage|coverage\.xml|LICENSE|\.gitignore|\.DS_Store)$",
    re.I,
)


@dataclass(frozen=True)
class Proof:
    """`passed` is None when no test run fits this code."""

    passed: bool | None
    text: str


def is_test_command(command: list[str]) -> bool:
    if _NOT_A_RUN & set(command) or (command[:1] == ["make"] and "-n" in command):
        return False
    words = [PurePath(w.replace("\\", "/")).name.lower() for w in command]
    words = [re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", w) for w in words]
    while words and (words[0] in _WRAPPERS or words[0].startswith("-")):
        words = words[1:]
    if not words:
        return False
    if re.fullmatch(r"python[\d.]*|py", words[0]):
        rest = words[1:]
        while rest and rest[0].startswith("-") and rest[0] != "-m":
            rest = rest[1:]
        return len(rest) > 1 and rest[0] == "-m" and rest[1] in {"pytest", "unittest", "tox", "nox"}
    if words[0] in _RUNNERS:
        return True
    rest = [w for w in words[1:] if not w.startswith("-") and w != "run"]
    return words[0] in _WITH_TEST and bool(rest) and bool(_TEST_WORD.match(rest[0]))


def fingerprint(root: Path) -> str | None:
    """Git's id for all files as they are on disk now. Your staged files are not touched."""
    with tempfile.TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        try:
            real = root / git(["rev-parse", "--git-path", "index"], root).strip()
            if real.exists():
                shutil.copyfile(real, index)
            env = {"GIT_INDEX_FILE": str(index)}
            git(["add", "--all", "--", "."], root, env=env)
            return git(["write-tree"], root, env=env).strip()
        except (GitError, OSError):
            return None


def record(
    state: SharedState, repo: str, command: list[str], code: str, exit_code: int, agent_id: str
) -> None:
    payload = {
        "command": redact_secrets(" ".join([PurePath(command[0]).name, *command[1:]]))[:300],
        "code": code,
        "exit_code": exit_code,
    }
    event = make_event(agent_id=agent_id, repo=repo, event_type=EVENT, payload=payload)
    state.publish(_TOPIC, event)


def _changed_since(root: Path, tested: str, now: str) -> list[str] | None:
    if tested == now:
        return []
    try:
        names = git(["diff", "--name-only", "--no-renames", "-z", tested, now, "--"], root)
    except GitError:
        return None  # Git has cleaned up the old fingerprint.
    return [n for n in names.split("\0") if n and not _NO_CODE.search(n)]


def find_proof(state: SharedState, repo: str, root: Path, code: str) -> Proof:
    """The newest test run that fits this code, or why there is none."""
    runs = state.events(EVENT, repo=repo)[-30:]
    if not runs:
        return Proof(None, "No proof: no test run is on record. Use `argus run -- <test command>`.")
    latest: dict[str, int] = {}  # The newest result of each command on exactly this code.
    for event in runs:
        if _changed_since(root, str(event.payload["code"]), code) == []:
            command = str(event.payload["command"])
            latest.pop(command, None)
            latest[command] = int(event.payload["exit_code"])
    # A small run that passes must not hide a bigger one that failed.
    if failed := [command for command, result in latest.items() if result != 0]:
        return Proof(False, f"`{failed[-1]}` FAILED on exactly this code.")
    if latest:
        return Proof(True, f"Proof: `{list(latest)[-1]}` passed on exactly this code.")
    last = runs[-1]
    changed = _changed_since(root, str(last.payload["code"]), code) or []
    what = (
        f" ({', '.join(changed[:3])}{' and more' if len(changed) > 3 else ''})" if changed else ""
    )
    return Proof(
        None,
        f"No proof: the code changed after the last test run{what}. "
        f"Run `argus run -- {last.payload['command']}` again.",
    )
