"""Two checks that reading today's code can't do: known holes in packages, and secrets in old commits.

Package names and versions are looked up at osv.dev, the public database of known security
problems. Nothing else is sent. Old commits are read on this computer only.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from contracts.errors import ArgusError
from scanners import BuiltinSecretScanner, is_test_file

_OSV = "https://api.osv.dev/v1"
_TIMEOUT = 15.0
_MOST_PACKAGES, _MOST_DETAILS, _MOST_LOCK_BYTES = 3_000, 300, 30_000_000
_MOST_HISTORY_LINES = 1_500_000
_NOT_OURS = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party|\.?venv|fixtures?)/")
_YARN = re.compile(r'^"?(@?[^@\s"]+)@[^\n]*:\n(?:  [^\n]*\n)*?  version:? "?([\w.+-]+)"?\s*$', re.M)
_PNPM = re.compile(r"^  ['\"]?/?(@?[^@\s'\"(]+)@(\d[^\s:'\"(]*)", re.M)
_PINNED = re.compile(r"^\s*([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*==\s*([\w.!+]+)", re.M)
# Shapes that are a real key and nothing else. A word like "password" alone would be a guess.
_SURE = {
    f"SECRET-{name}"
    for name in ("AWS", "GH", "OPENAI", "GROQ", "STRIPE", "SLACK", "GOOGLE", "PEM", "URL")
}
_ENV_FILE = re.compile(r"(?:^|/)\.env(?:\.(?!example|sample|template|dist)[\w.]+)?$")


@dataclass(frozen=True)
class Package:
    registry: str  # As osv.dev calls it: npm or PyPI.
    name: str
    version: str
    file: str
    dev: bool = False


@dataclass(frozen=True)
class Hole:
    package: Package
    serious: bool
    harmful: bool  # The package itself is an attack.
    what: str
    count: int
    fixed_in: str | None


@dataclass
class Holes:
    packages: int = 0
    found: list[Hole] = field(default_factory=list)
    problem: str = ""  # Why some packages were not looked up.


class LookupFailedError(ArgusError):
    code = "LOOKUP_FAILED"


def _npm(data: dict[str, Any], file: str) -> Iterator[Package]:
    for path, item in (data.get("packages") or {}).items():
        if "node_modules/" in path and isinstance(item, dict) and not item.get("link"):
            name = str(item.get("name") or path.rsplit("node_modules/", 1)[1])
            yield Package("npm", name, str(item.get("version") or ""), file, bool(item.get("dev")))
    if not data.get("packages"):
        stack = list((data.get("dependencies") or {}).items())
        while stack:
            name, item = stack.pop()
            if isinstance(item, dict):
                version = str(item.get("version") or "")
                yield Package("npm", name, version, file, bool(item.get("dev")))
                stack += (item.get("dependencies") or {}).items()


def _in_file(file: str, text: str) -> Iterator[Package]:
    base = file.rsplit("/", 1)[-1].lower()
    if base in {"package-lock.json", "npm-shrinkwrap.json"}:
        yield from _npm(json.loads(text), file)
    elif base == "yarn.lock":
        yield from (Package("npm", n, v, file) for n, v in _YARN.findall(text))
    elif base == "pnpm-lock.yaml":
        yield from (Package("npm", n, v, file) for n, v in _PNPM.findall(text))
    elif base in {"uv.lock", "poetry.lock", "pdm.lock"}:
        for item in tomllib.loads(text).get("package", []):
            source = item.get("source") or {}
            if not {"editable", "virtual", "directory"} & set(source):
                yield Package("PyPI", str(item["name"]), str(item.get("version") or ""), file)
    elif re.fullmatch(r"(?:.*requirements.*|constraints)\.txt", base):
        yield from (Package("PyPI", n, v, file) for n, v in _PINNED.findall(text))


def packages(root: Path, names: list[str]) -> tuple[list[Package], list[str]]:
    """Every package with an exact version, and the files that could not be read."""
    found: dict[tuple[str, str, str], Package] = {}
    unread = []
    for name in names:
        if _NOT_OURS.search(name):
            continue
        path = root / name
        try:
            if path.is_symlink() or path.stat().st_size > _MOST_LOCK_BYTES:
                continue
            base = path.name.lower()
            if not (base.endswith((".lock", ".txt")) or "lock" in base or "shrinkwrap" in base):
                continue
            listed = list(_in_file(name, path.read_text(encoding="utf-8", errors="replace")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            unread.append(name)
            continue
        for p in listed:
            if re.match(r"\d", p.version):
                key = (p.registry, p.name.lower(), p.version)
                if key not in found or not p.dev:  # Used by the app itself beats used by tools.
                    found[key] = p
    return list(found.values()), unread


Fetch = Callable[[str, dict[str, Any] | None], dict[str, Any]]


def fetch(path: str, body: dict[str, Any] | None) -> dict[str, Any]:
    import httpx

    try:
        if body is None:
            answer = httpx.get(f"{_OSV}/{path}", timeout=_TIMEOUT)
        else:
            answer = httpx.post(f"{_OSV}/{path}", json=body, timeout=_TIMEOUT)
        answer.raise_for_status()
        data = answer.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LookupFailedError("osv.dev could not be reached") from exc
    if not isinstance(data, dict):
        raise LookupFailedError("osv.dev gave an answer Argus can't read")
    return data


def _order(version: str) -> tuple[int, ...]:
    release = re.match(r"v?(\d+(?:\.\d+)*)", version)
    numbers = [int(n) for n in release[1].split(".")] if release else []
    return tuple((numbers + [0] * 6)[:6])


def _fixed_in(vuln: dict[str, Any], package: Package) -> str | None:
    """The first version after ours without this problem."""
    after = [
        str(event["fixed"])
        for affected in vuln.get("affected", [])
        if str(affected.get("package", {}).get("name", "")).lower() == package.name.lower()
        for span in affected.get("ranges", [])
        if span.get("type") != "GIT"
        for event in span.get("events", [])
        if "fixed" in event and _order(str(event["fixed"])) > _order(package.version)
    ]
    return min(after, key=_order, default=None)


def _hole(package: Package, vulns: list[dict[str, Any]]) -> Hole | None:
    vulns = [v for v in vulns if not v.get("withdrawn")]
    if not vulns:
        return None
    levels = ("CRITICAL", "HIGH", "MODERATE", "LOW")

    def level(vuln: dict[str, Any]) -> int:
        word = str((vuln.get("database_specific") or {}).get("severity", "")).upper()
        return levels.index(word) if word in levels else len(levels)

    # Two databases often describe the same problem under two names.
    seen: set[str] = set()
    different = []
    for vuln in sorted(vulns, key=level):
        names = {str(vuln.get("id")), *map(str, vuln.get("aliases") or [])}
        if not names & seen:
            different.append(vuln)
        seen |= names
    worst = different[0]
    harmful = any(str(v.get("id", "")).startswith("MAL-") for v in different)
    fixes = [_fixed_in(v, package) for v in different]
    known = [f for f in fixes if f]
    what = str(worst.get("summary") or worst.get("details") or worst.get("id"))
    return Hole(
        package=package,
        serious=harmful or (level(worst) <= 1 and not package.dev),
        harmful=harmful,
        what=" ".join(what.split())[:160],
        count=len(different),
        fixed_in=max(known, key=_order) if known and len(known) == len(fixes) else None,
    )


def look_up(listed: list[Package], *, ask: Fetch = fetch) -> Holes:
    out = Holes(packages=min(len(listed), _MOST_PACKAGES))
    if len(listed) > _MOST_PACKAGES:
        out.problem = f"Only the first {_MOST_PACKAGES:,} of {len(listed):,} packages were checked."
    listed = listed[:_MOST_PACKAGES]
    hits: dict[Package, list[str]] = {}
    try:
        for start in range(0, len(listed), 500):
            part = listed[start : start + 500]
            queries = [
                {"package": {"name": p.name, "ecosystem": p.registry}, "version": p.version}
                for p in part
            ]
            results = ask("querybatch", {"queries": queries}).get("results", [])
            if len(results) != len(part):
                raise LookupFailedError("osv.dev gave an answer Argus can't read")
            for package, result in zip(part, results, strict=True):
                if ids := [str(v["id"]) for v in (result or {}).get("vulns", [])]:
                    hits[package] = ids
        wanted = list(dict.fromkeys(i for ids in hits.values() for i in ids))
        if len(wanted) > _MOST_DETAILS:
            out.problem = f"Only the first {_MOST_DETAILS} known problems were read."
        with ThreadPoolExecutor(max_workers=8) as pool:
            read = list(pool.map(lambda i: ask(f"vulns/{i}", None), wanted[:_MOST_DETAILS]))
    except LookupFailedError as exc:
        # Half an answer could look like good news, so say that nothing was checked.
        return Holes(problem=f"Packages were not checked: {exc.message}.")
    details = dict(zip(wanted, read, strict=False))
    for package, ids in hits.items():
        if hole := _hole(package, [details[i] for i in ids if i in details]):
            out.found.append(hole)
    out.found.sort(key=lambda h: (not h.serious, h.package.name))
    return out


# --- Old commits ---


@dataclass(frozen=True)
class OldSecret:
    commit: str
    file: str
    what: str
    line: str  # Never shown or stored. It only tells two secrets apart.


def _added_lines(root: Path) -> Iterator[tuple[str, str, str]]:
    """(commit, file, line) for every line any commit ever added."""
    command = ["git", "-c", "core.quotepath=off", "log", "--all", "--no-color", "--no-ext-diff"]
    command += ["--no-textconv", "-p", "-U0", "--diff-filter=AM", "--format=%x00%h"]
    with subprocess.Popen(
        command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as run:
        assert run.stdout is not None
        commit = file = ""
        for count, raw in enumerate(run.stdout):
            if count > _MOST_HISTORY_LINES:
                run.kill()
                return
            line = raw[:2_000].decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("\0"):
                commit, file = line[1:], ""
            elif line.startswith("+++ "):
                file = line[6:].strip('"') if line.startswith("+++ b/") else ""
            elif line.startswith("+") and file:
                yield commit, file, line[1:]


def old_secrets(root: Path, skip: Callable[[str], bool] = lambda _: False) -> list[OldSecret]:
    """Keys that are gone from the code, but that anyone with the repository can still read."""
    scanner = BuiltinSecretScanner()
    found: dict[str, OldSecret] = {}  # By the line itself. Git lists the newest commit first.
    now: dict[str, str] = {}
    left_out: dict[str, bool] = {}

    def still_there(file: str, line: str) -> bool:
        if file not in now:
            try:
                now[file] = (root / file).read_text(encoding="utf-8", errors="replace")
            except OSError:
                now[file] = ""
        return line in now[file]

    for commit, file, line in _added_lines(root):
        if file not in left_out:
            left_out[file] = (
                is_test_file(file) or bool(_NOT_OURS.search(file)) or skip(file)
            )  # Full of made-up keys.
        if left_out[file] or len(line) < 8:
            continue
        text = line.strip()
        if _ENV_FILE.search(file):
            value = re.match(r"(?:export\s+)?(\w+)\s*=\s*(\S{8,})", text)
            secret = value and re.search(r"KEY|SECRET|TOKEN|PASS|_URL$", value[1], re.I)
            if secret and not (root / file).exists():
                name = value[1] if value else ""
                found[file + name] = OldSecret(commit, file, f"{name} from {file}", text)
            continue
        for f in scanner.scan(file, line) if re.search(r"[\w-]{12}|://", line) else ():
            if f.rule_id in _SURE and "EXAMPLE" not in line.upper() and not still_there(file, text):
                what = f.message.removeprefix("Hardcoded ").removeprefix("Embedded ")
                what = what.removesuffix(" detected.").removesuffix(".")
                found[text] = OldSecret(commit, file, what, text)
    return list(found.values())
