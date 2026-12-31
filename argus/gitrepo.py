"""Small, read-mostly Git helpers: repository name, diffs, reverts and the pre-commit hook."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from contracts.errors import ArgusError

HOOK_MARK = "# installed by argus"
_DIFF_FLAGS = (
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "--unified=3",
)
_MAX_HIDDEN_TEXT = 2_000_000
_REVERTED = re.compile(r"This reverts commit ([0-9a-f]{7,40})")


class GitError(ArgusError):
    code = "GIT_ERROR"


@dataclass(frozen=True)
class Revert:
    commit: str
    title: str
    reason: str
    paths: list[str]


def git(args: list[str], cwd: Path, *, env: dict[str, str] | None = None) -> str:
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=cwd,
            env={**os.environ, **env} if env else None,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"Could not run git: {exc}") from exc
    if proc.returncode != 0:
        raise GitError(proc.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return proc.stdout.decode("utf-8", "replace")


def find_root(start: Path) -> Path | None:
    try:
        return Path(git(["rev-parse", "--show-toplevel"], start).strip())
    except GitError:
        return None


def short_name(name: str) -> str:
    """Reduce a remote URL, `owner/name` or plain name to a comparable lowercase form."""
    cleaned = name.strip().replace("\\", "/").rstrip("/").removesuffix(".git").lower()
    if "://" in cleaned:
        cleaned = cleaned.split("://", 1)[1].partition("/")[2]
    elif re.match(r"^[^/]+@[^/]+:", cleaned):
        cleaned = cleaned.split(":", 1)[1]
    return "/".join(cleaned.split("/")[-2:]) or name


def repo_name(root: Path) -> str:
    try:
        return short_name(git(["remote", "get-url", "origin"], root))
    except GitError:
        return root.name.lower()


def _blob_is_text(root: Path, spec: str) -> bool:
    try:
        size = int(git(["cat-file", "-s", spec], root))
        return size <= _MAX_HIDDEN_TEXT and "\0" not in git(["cat-file", "blob", spec], root)
    except (GitError, ValueError):
        return False  # Deleted, or a submodule: there is no new content to read.


def _is_text(root: Path, path: str) -> bool:
    try:
        data = (root / path).read_bytes()
    except OSError:
        return False
    return len(data) <= _MAX_HIDDEN_TEXT and b"\0" not in data


def _full_diff(root: Path, selection: list[str], version: str | None) -> str:
    """A diff that also includes text files Git was told to treat as binary.

    `version` is where the new content is: a commit, "" for staged, None for files on disk.
    Otherwise one line in `.gitattributes` would hide code from the check.
    """
    diff = git(["diff", *_DIFF_FLAGS, *selection, "--"], root)
    stats = git(["diff", "--numstat", "-z", "--no-renames", *selection, "--"], root)
    hidden = [entry.split("\t", 2)[2] for entry in stats.split("\0") if entry.startswith("-\t-\t")]
    for path in hidden:
        if _is_text(root, path) if version is None else _blob_is_text(root, f"{version}:{path}"):
            flags = [*_DIFF_FLAGS, "--text", "--no-renames"]
            diff += git(["diff", *flags, *selection, "--", f":(literal,top){path}"], root)
    return diff


def staged_diff(root: Path) -> tuple[str, str]:
    """The staged diff, and an id tied to the exact content that would be committed."""
    if git(["ls-files", "--unmerged"], root).strip():
        raise GitError("Finish the merge first: some files still have conflicts.")
    tree = git(["write-tree"], root).strip()
    return _full_diff(root, ["--cached"], ""), f"tree-{tree[:12]}"


def working_diff(root: Path) -> tuple[str, list[str]]:
    """Everything changed since the last commit, and new files Git does not track yet."""
    try:
        git(["rev-parse", "--verify", "HEAD"], root)
    except GitError:
        diff = _full_diff(root, ["--cached"], "")  # No commits yet.
    else:
        diff = _full_diff(root, ["HEAD"], None)
    new = git(["ls-files", "--others", "--exclude-standard", "-z"], root)
    return diff, [name for name in new.split("\0") if name]


def branch_diff(root: Path, base: str) -> tuple[str, str]:
    if base.startswith("-"):
        raise GitError(f"Not a valid branch or commit: {base}")
    head = git(["rev-parse", "HEAD"], root).strip()
    return _full_diff(root, [f"{base}...HEAD"], "HEAD"), f"commit-{head[:12]}"


def between(root: Path, start: str, end: str) -> tuple[str, list[str]]:
    """The diff and the changed paths between two commits or trees."""
    names = git(["diff", "--name-only", "--no-renames", "-z", start, end, "--"], root)
    return _full_diff(root, [start, end], end), [n for n in names.split("\0") if n]


def find_reverts(root: Path, *, limit: int = 200) -> list[Revert]:
    """Commits that were undone with `git revert` and have not been put back since."""
    try:
        raw = git(
            ["log", f"-n{limit}", "--grep=^This reverts commit", "--format=%H%x1f%B%x1e"], root
        )
    except GitError:
        return []  # A repository with no commits yet has nothing to learn from.
    entries: list[tuple[str, str, str]] = []
    for chunk in raw.split("\x1e"):
        sha, _, body = chunk.strip().partition("\x1f")
        match = _REVERTED.search(body)
        if match:
            entries.append((sha, match.group(1), body))
    undone = {reverted for _, reverted, _ in entries}
    found: list[Revert] = []
    for sha, reverted, body in entries:
        if any(sha.startswith(u) for u in undone):
            continue  # This revert was itself reverted: the change came back.
        subject, _, rest = body.partition("\n")
        if subject.startswith(("Reapply ", 'Revert "Revert ')):
            continue
        quoted = re.match(r'Revert "(.*)"', subject.strip())
        reason = " ".join(
            ln.strip()
            for ln in rest.splitlines()
            if ln.strip() and not _REVERTED.search(ln) and not re.match(r"[\w-]+-by: ", ln.strip())
        )
        paths = git(["show", "--name-only", "--format=", sha], root).split("\n")
        found.append(
            Revert(
                commit=reverted[:12],
                title=quoted.group(1) if quoted else subject.strip(),
                reason=reason[:1200],
                paths=[p for p in paths if p][:50],
            )
        )
    return found


def _hook_path(root: Path) -> Path:
    path = Path(git(["rev-parse", "--git-path", "hooks/pre-commit"], root).strip())
    return path if path.is_absolute() else root / path


def install_hook(root: Path) -> Path:
    path = _hook_path(root)
    python = Path(sys.executable).as_posix().replace("'", "'\\''")
    command = f"'{python}' -P -m argus check --staged"
    if path.exists() and HOOK_MARK not in path.read_text(encoding="utf-8", errors="replace"):
        raise GitError(
            f"{path} already exists, so Argus left it alone. Add this line to it yourself:\n"
            f"{command} || exit 1"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"#!/bin/sh\n{HOOK_MARK}\n{command} || exit 1\n", encoding="utf-8", newline="\n"
    )
    path.chmod(0o755)
    return path


def remove_hook(root: Path) -> bool:
    path = _hook_path(root)
    if not path.exists() or HOOK_MARK not in path.read_text(encoding="utf-8", errors="replace"):
        return False
    path.unlink()
    return True
