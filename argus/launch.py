"""`argus audit`: reads a whole project once, the way a reviewer would before it goes live.

`argus check` looks at a change. Old code was never a change, so this is the only place where it is
read. Nothing leaves the computer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from argus.gitrepo import git
from contracts.domain import Severity, StaticFinding
from contracts.interfaces import StaticScanner
from scanners import AttackScanner, BuiltinPatternScanner, BuiltinSecretScanner, is_test_file

_MOST_FILES, _MOST_BYTES = 5_000, 400_000
_SKIP = re.compile(
    r"(?:^|/)(?:node_modules|vendor|third_party|dist|build|\.next|\.venv|venv|site-packages|fixtures?|__snapshots__)/"
    r"|\.min\.(?:js|css)$|\.(?:lock|map|svg|png|jpe?g|gif|webp|ico|pdf|woff2?|ttf|zip|gz|mp4|csv|ipynb)$"
    r"|(?:^|/)(?:package-lock\.json|pnpm-lock\.yaml)$",
    re.I,
)
_CODE = re.compile(
    r"\.(?:py|jsx?|tsx?|mjs|cjs|vue|svelte|php|rb|go|java|kt|cs|html?|sh|ya?ml|toml|json|env\S*|sql|conf|gradle|kts)$"
    r"|(?:^|/)(?:go\.mod|Gemfile|pom\.xml|[^/]*Dockerfile[^/]*|[^/]*(?:requirements|constraints)[^/]*\.(?:txt|in))$",
    re.I,
)
_DATA = re.compile(r"\.(?:json|ya?ml|toml|env\S*)$", re.I)  # Only read for secrets.
_SERIOUS = {Severity.HIGH, Severity.CRITICAL}
_WEB = re.compile(
    r"\bFastAPI\(|\bFlask\(|\bexpress\(\)|django\.|\bcreateServer\(|from ['\"](?:next|hono|fastify|koa)\b|\bFastify\("
)
_SIGN_IN = re.compile(
    r"\b(?:check_password|verify_password|bcrypt\.compare|argon2\.verify|checkpw|signInWithPassword|login_user)\s*\(",
    re.I,
)
_LIMITS = re.compile(
    r"rate.?limit|throttl|slowapi|express-slow-down|limiter|upstash/ratelimit", re.I
)
_HEADERS = re.compile(
    r"Content-Security-Policy|\bhelmet\b|SecurityMiddleware|\btalisman\b|secure_headers", re.I
)


@dataclass
class Audit:
    files: int = 0
    skipped: int = 0
    ignored: int = 0  # Listed in .argusignore. Always shown, so that nothing is hidden quietly.
    findings: list[StaticFinding] = field(default_factory=list)
    gaps: list[tuple[bool, str]] = field(
        default_factory=list
    )  # Serious or not, and what is missing.

    @property
    def serious(self) -> list[StaticFinding]:
        return [f for f in self.findings if f.severity in _SERIOUS]

    @property
    def minor(self) -> list[StaticFinding]:
        return [f for f in self.findings if f.severity not in _SERIOUS]

    @property
    def ready(self) -> bool:
        return not self.serious and not any(serious for serious, _ in self.gaps)


def _read(path: Path) -> str | None:
    try:
        if path.is_symlink() or path.stat().st_size > _MOST_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    return None if b"\0" in raw[:4096] else raw.decode("utf-8", "replace")


def _gaps(root: Path, names: list[str], seen: dict[str, bool]) -> list[tuple[bool, str]]:
    known, out = set(names), []
    private = [
        n
        for n in names
        if re.search(
            r"(?:^|/)\.env(?:\.(?!example|sample|template|dist)[\w.]+)?$|(?:^|/)id_(?:rsa|ed25519)$",
            n,
        )
    ]
    if private:
        out.append((True, f"{private[0]} is in Git. Remove it and replace every secret in it."))
    ignored = _read(root / ".gitignore") or ""
    if (seen["web"] or "package.json" in known) and not re.search(
        r"^\s*(?:\*\*?/)?\.env", ignored, re.M
    ):
        out.append(
            (False, "Add .env to .gitignore, so that secrets can't get into Git by accident.")
        )
    if not seen["tests"] and seen["code"]:
        out.append((True, "There are no tests. Nobody can tell if a change breaks something."))
    locks = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb")
    package = _read(root / "package.json") if "package.json" in known else None
    if package and not known.intersection(locks):
        try:
            wants = bool(json.loads(package).get("dependencies"))
        except (ValueError, AttributeError):
            wants = False
        if wants:
            out.append(
                (False, "There is no lock file, so every install can bring different packages.")
            )
    if seen["sign_in"] and not seen["limits"]:
        out.append((True, "People can sign in, but nothing limits how often a password is tried."))
    if seen["web"] and not seen["headers"]:
        out.append((False, "No security headers found, such as Content-Security-Policy."))
    for name in names:
        if re.search(r"(?:^|/)Dockerfile$", name):
            text = _read(root / name) or ""
            if not re.search(r"^\s*USER\s+(?!root\b|0\b)", text, re.M | re.I):
                out.append((False, f"{name} runs as root. Add a USER line."))
        if name.startswith(".github/workflows/"):
            text = _read(root / name) or ""
            if "pull_request_target" in text and "head." in text and "checkout" in text:
                out.append((True, f"{name} can run a stranger's pull request with your secrets."))
    return out


def _ignore_list(root: Path) -> list[str]:
    lines = (_read(root / ".argusignore") or "").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def _is_ignored(name: str, patterns: list[str]) -> bool:
    return any(fnmatch(name, p) or (p.endswith("/") and name.startswith(p)) for p in patterns)


def is_listed_as_ignored(root: Path) -> Callable[[str], bool]:
    patterns = _ignore_list(root)
    return lambda name: _is_ignored(name, patterns)


def audit(root: Path) -> Audit:
    listed = git(["ls-files", "--cached", "--others", "--exclude-standard", "-z"], root).split("\0")
    names = sorted({n for n in listed if n})
    out, ignore = Audit(), _ignore_list(root)
    seen = dict.fromkeys(("web", "sign_in", "limits", "headers", "tests", "code"), False)
    code: StaticScanner = BuiltinPatternScanner()
    everywhere: list[StaticScanner] = [BuiltinSecretScanner(), AttackScanner()]
    for name in names:
        if _SKIP.search(name) or not _CODE.search(name):
            continue
        if _is_ignored(name, ignore):
            out.ignored += 1
            continue
        text = _read(root / name) if out.files < _MOST_FILES else None
        if text is None:
            out.skipped += 1
            continue
        out.files += 1
        test = is_test_file(name)
        seen["tests"] |= test
        seen["code"] |= not test and bool(
            re.search(r"\.(?:py|[jt]sx?|go|rb|php|java|kt|cs)$", name)
        )
        seen["limits"] |= bool(_LIMITS.search(text))
        seen["headers"] |= bool(_HEADERS.search(text))
        if test:
            continue  # Tests are full of made-up passwords and bad examples.
        seen["web"] |= bool(_WEB.search(text))
        seen["sign_in"] |= bool(_SIGN_IN.search(text))
        lines = text.splitlines()
        found = [] if _DATA.search(name) else code.scan(name, text)
        for f in [*found, *(f for scanner in everywhere for f in scanner.scan(name, text))]:
            allowed = f"argus: allow {f.rule_id}" in lines[f.line_number - 1]
            if allowed:
                f = f.model_copy(update={"severity": Severity.MEDIUM})
            out.findings.append(f)
    out.gaps = _gaps(root, names, seen)
    return out
