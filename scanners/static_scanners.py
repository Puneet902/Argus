"""Static security scanners implementing `contracts.StaticScanner`."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from contracts.domain import RiskArea, Severity, StaticFinding
from contracts.errors import ScannerError
from contracts.interfaces import StaticScanner

_CODE_PATTERNS: tuple[tuple[str, re.Pattern[str], Severity, RiskArea, str], ...] = (
    ("PY-SQLI", re.compile(r"\.execute\(\s*f['\"]"), Severity.CRITICAL, RiskArea.INPUT,
     "Possible SQL injection via f-string passed to execute()."),
    ("PY-CMD", re.compile(r"subprocess\.(?:run|Popen|call)\(.*shell\s*=\s*True"), Severity.CRITICAL, RiskArea.INPUT,
     "Command injection risk: avoid shell=True in subprocess calls."),
    ("PY-EVAL", re.compile(r"\beval\s*\("), Severity.CRITICAL, RiskArea.INPUT,
     "Unsafe eval() call can execute arbitrary code."),
    ("PY-YAML", re.compile(r"yaml\.load\((?!.*SafeLoader)"), Severity.CRITICAL, RiskArea.DESERIALIZATION,
     "Unsafe yaml.load(); use yaml.safe_load() instead."),
    ("PY-PICKLE", re.compile(r"pickle\.loads?\("), Severity.CRITICAL, RiskArea.DESERIALIZATION,
     "Unsafe pickle deserialization on potentially untrusted data."),
    ("PY-MD5", re.compile(r"hashlib\.(?:md5|sha1)\("), Severity.HIGH, RiskArea.CRYPTO,
     "Weak hash algorithm (MD5/SHA-1); use SHA-256 or Argon2."),
    ("TS-XSS", re.compile(r"\.innerHTML\s*="), Severity.HIGH, RiskArea.INPUT,
     "XSS risk: avoid assigning untrusted strings to innerHTML."),
    ("NET-TLS", re.compile(r"verify\s*=\s*False"), Severity.CRITICAL, RiskArea.NETWORK,
     "TLS certificate verification is disabled (verify=False)."),
    ("TS-EXEC", re.compile(r"\bexec\(\s*`"), Severity.CRITICAL, RiskArea.INPUT,
     "Command injection risk: interpolated template string passed to exec()."),
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str], Severity, str], ...] = (
    ("SECRET-AWS", re.compile(r"AKIA[0-9A-Z]{16}"), Severity.CRITICAL, "Hardcoded AWS access key detected."),
    ("SECRET-GH", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), Severity.CRITICAL, "Hardcoded GitHub token detected."),
    ("SECRET-OPENAI", re.compile(r"sk-[A-Za-z0-9\-_]{20,}"), Severity.CRITICAL, "Hardcoded OpenAI-style API key detected."),
    ("SECRET-GROQ", re.compile(r"gsk_[A-Za-z0-9]{20,}"), Severity.CRITICAL, "Hardcoded Groq API key detected."),
    ("SECRET-PEM", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), Severity.CRITICAL, "Embedded private key detected."),
)


class BuiltinPatternScanner(StaticScanner):
    """Zero-dependency static pattern scanner mirroring core Semgrep rules."""

    @property
    def name(self) -> str:
        return "argus-pattern"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        findings: list[StaticFinding] = []
        for lineno, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("//"):
                continue
            for rule_id, pattern, severity, area, message in _CODE_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        StaticFinding(
                            tool=self.name,
                            rule_id=rule_id,
                            file_path=file_path,
                            line_number=lineno,
                            quoted_line=stripped[:240],
                            severity=severity,
                            message=message,
                            area=area,
                        )
                    )
        return findings


class BuiltinSecretScanner(StaticScanner):
    """Zero-dependency secret scanner mirroring core Gitleaks patterns."""

    @property
    def name(self) -> str:
        return "argus-secrets"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        findings: list[StaticFinding] = []
        for lineno, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            for rule_id, pattern, severity, message in _SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        StaticFinding(
                            tool=self.name,
                            rule_id=rule_id,
                            file_path=file_path,
                            line_number=lineno,
                            quoted_line=stripped[:240],
                            severity=severity,
                            message=message,
                            area=RiskArea.SECRETS,
                        )
                    )
        return findings


class SemgrepAdapter(StaticScanner):
    """CLI adapter for Semgrep with graceful fallback to BuiltinPatternScanner."""

    def __init__(self, *, fallback_to_builtin: bool = True) -> None:
        self._fallback = BuiltinPatternScanner() if fallback_to_builtin else None

    @property
    def name(self) -> str:
        return "semgrep"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        exe = shutil.which("semgrep")
        if exe is None:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError("semgrep binary not found on PATH")
        suffix = Path(file_path).suffix or ".py"
        with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run(
                [exe, "--json", "--quiet", "--config", "auto", str(tmp_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            data = json.loads(proc.stdout or "{}")
            lines = content.splitlines()
            out: list[StaticFinding] = []
            for item in data.get("results", []):
                ln = int(item.get("start", {}).get("line", 1))
                qline = lines[ln - 1].strip() if 0 < ln <= len(lines) else file_path
                out.append(
                    StaticFinding(
                        tool=self.name,
                        rule_id=str(item.get("check_id", "semgrep-rule"))[:128],
                        file_path=file_path,
                        line_number=ln,
                        quoted_line=qline[:240],
                        severity=Severity.HIGH,
                        message=str(item.get("extra", {}).get("message", "Semgrep finding"))[:500],
                    )
                )
            return out
        except Exception as exc:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError(f"Semgrep scan failed: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)


class GitleaksAdapter(StaticScanner):
    """CLI adapter for Gitleaks with graceful fallback to BuiltinSecretScanner."""

    def __init__(self, *, fallback_to_builtin: bool = True) -> None:
        self._fallback = BuiltinSecretScanner() if fallback_to_builtin else None

    @property
    def name(self) -> str:
        return "gitleaks"

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        exe = shutil.which("gitleaks")
        if exe is None:
            if self._fallback is not None:
                return self._fallback.scan(file_path, content)
            raise ScannerError("gitleaks binary not found on PATH")
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / Path(file_path).name
            target.write_text(content, encoding="utf-8")
            report = Path(tmpdir) / "report.json"
            try:
                subprocess.run(
                    [exe, "detect", "--no-git", "--source", tmpdir, "--report-path", str(report)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if not report.exists():
                    return []
                items = json.loads(report.read_text(encoding="utf-8") or "[]")
                return [
                    StaticFinding(
                        tool=self.name,
                        rule_id=str(it.get("RuleID", "gitleaks"))[:128],
                        file_path=file_path,
                        line_number=max(1, int(it.get("StartLine", 1))),
                        quoted_line=str(it.get("Match", "redacted"))[:240],
                        severity=Severity.CRITICAL,
                        message="Secret detected by Gitleaks.",
                        area=RiskArea.SECRETS,
                    )
                    for it in items
                ]
            except Exception as exc:
                if self._fallback is not None:
                    return self._fallback.scan(file_path, content)
                raise ScannerError(f"Gitleaks scan failed: {exc}") from exc


def default_scanners() -> list[StaticScanner]:
    return [BuiltinPatternScanner(), BuiltinSecretScanner()]
