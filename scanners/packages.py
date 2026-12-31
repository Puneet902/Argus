"""Looks up newly added packages, because AI agents sometimes invent names.

Attackers publish harmful packages under names that agents often make up, so a package that is
missing or only days old deserves a look before anyone installs it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from contracts.domain import RiskArea, Severity, StaticFinding
from scanners.change import ChangedFile, changed_files, finding

TOOL = "argus-packages"
_NEW = timedelta(days=30)
_MAX_LOOKUPS = 40
_MAX_BYTES = 3_000_000
_TIMEOUT = 5.0

_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:[<>=!~;#]|$)")
_PYPROJECT_ITEM = re.compile(
    r"['\"]([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:[<>=!~]=?|===)\s*[\d*]"
)
_NPM_ITEM = re.compile(
    r"^\s*\"((?:@[a-z0-9~._-]+/)?[a-z0-9~._-]+)\"\s*:\s*\"(?:[~^<>= ]*v?\d[\w.*+ <>=|-]*|\*|latest)\"\s*,?\s*$"
)
_NOT_NPM = {"version", "node", "npm", "yarn", "pnpm", "bun", "vscode", "lockfileversion", "target"}


@dataclass(frozen=True)
class Found:
    exists: bool
    created: datetime | None = None


Lookup = Callable[[str, str], Found | None]


def look_up(registry: str, name: str) -> Found | None:
    """Ask PyPI or npm about one name. None means we could not find out."""
    import httpx

    host = (
        "https://pypi.org/pypi/{}/json" if registry == "PyPI" else "https://registry.npmjs.org/{}"
    )
    try:
        with httpx.stream(
            "GET", host.format(quote(name, safe="@")), timeout=_TIMEOUT, follow_redirects=True
        ) as response:
            if response.status_code == 404:
                return Found(exists=False)
            if response.status_code != 200:
                return None
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > _MAX_BYTES:
                    return Found(exists=True)  # So many releases that it cannot be new.
        data = json.loads(body)
        if registry == "PyPI":
            times = [f["upload_time_iso_8601"] for fs in data["releases"].values() for f in fs]
        else:
            times = [data["time"]["created"]]
        created = min((datetime.fromisoformat(t) for t in times), default=None)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return Found(exists=True, created=created)


def _python_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _names(file: ChangedFile, lines: list[tuple[int, str]]) -> list[tuple[int, str, str, str]]:
    """(line, text, registry, package) for every dependency in `lines`."""
    base = file.path.rsplit("/", 1)[-1].lower()
    out: list[tuple[int, str, str, str]] = []
    for number, text in lines:
        line = text[:500]
        if re.fullmatch(r"(?:.*requirements.*|constraints)\.(?:txt|in)", base):
            if (match := _REQUIREMENT.match(line)) and " @ " not in line:
                out.append((number, line, "PyPI", _python_name(match.group(1))))
        elif base == "pyproject.toml":
            if "requires-python" not in line:
                for name in _PYPROJECT_ITEM.findall(line):
                    out.append((number, line, "PyPI", _python_name(name)))
        elif base == "package.json":
            match = _NPM_ITEM.match(line)
            if match and match.group(1).lower() not in _NOT_NPM:
                out.append((number, line, "npm", match.group(1)))
    return out


def find_doubtful_packages(diff: str, *, lookup: Lookup = look_up) -> list[StaticFinding]:
    wanted: dict[tuple[str, str], tuple[ChangedFile, int, str]] = {}
    for file in changed_files(diff):
        before = {(r, p) for _, _, r, p in _names(file, [(1, ln) for ln in file.removed])}
        for number, text, registry, package in _names(file, file.added):
            if (registry, package) not in before:  # A version bump is not a new package.
                wanted.setdefault((registry, package), (file, number, text))
    if not wanted:
        return []
    asked = list(wanted)[:_MAX_LOOKUPS]
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(lambda key: lookup(*key), asked))

    out: list[StaticFinding] = []
    unknown = len(wanted) - len(asked)
    for key, answer in zip(asked, answers, strict=True):
        registry, package = key
        file, number, text = wanted[key]
        if answer is None:
            unknown += 1
        elif not answer.exists:
            # `@company/name` is often a private package that npm will not talk about.
            private = package.startswith("@")
            out.append(
                finding(
                    TOOL,
                    "PACKAGE-MISSING",
                    file,
                    number,
                    text,
                    f"There is no package called {package} on {registry}. The name may be made up.",
                    severity=Severity.MEDIUM if private else Severity.HIGH,
                    area=RiskArea.DEPS,
                )
            )
        elif answer.created and datetime.now(UTC) - answer.created < _NEW:
            days = (datetime.now(UTC) - answer.created).days
            message = (
                f"{package} first appeared on {registry} {days} day(s) ago. Check who made it."
            )
            out.append(
                finding(TOOL, "PACKAGE-NEW", file, number, text, message, area=RiskArea.DEPS)
            )
    if unknown:
        file, number, text = next(iter(wanted.values()))
        message = f"Could not look up {unknown} new package(s), so check the names yourself."
        out.append(
            finding(
                TOOL,
                "PACKAGE-UNCHECKED",
                file,
                number,
                text,
                message,
                severity=Severity.LOW,
                area=RiskArea.DEPS,
            )
        )
    return out
