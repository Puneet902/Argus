"""The lines a diff adds and removes, file by file."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from contracts.domain import RiskArea, Severity, StaticFinding

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class ChangedFile:
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    first_line: int = 1
    deleted: bool = False


def _name(header: str) -> str:
    name = header[4:].strip().split("\t", 1)[0].strip('"')
    return name[2:] if name.startswith(("a/", "b/")) else name


def changed_files(diff: str) -> list[ChangedFile]:
    files: list[ChangedFile] = []
    current: ChangedFile | None = None
    old, number, in_hunk = "", 1, False
    lines = diff.split("\n")
    for i, line in enumerate(lines):
        starts_file = line.startswith("--- ") and i + 1 < len(lines)
        if line.startswith("diff --git ") or (
            starts_file
            and lines[i + 1].startswith("+++ ")
            and (i + 2 >= len(lines) or lines[i + 2].startswith("@@ "))
        ):
            in_hunk = False
            if line.startswith("--- "):
                old = _name(line)
        elif not in_hunk and line.startswith("+++ "):
            new = _name(line)
            current = ChangedFile(path=old if new == "/dev/null" else new)
            current.deleted = new == "/dev/null"
            files.append(current)
        elif match := _HUNK.match(line):
            number = int(match.group(1))
            if current and not in_hunk:
                current.first_line = max(1, number)
            in_hunk = True
        elif in_hunk and current:
            if line.startswith("+"):
                current.added.append((number, line[1:]))
                number += 1
            elif line.startswith("-"):
                current.removed.append(line[1:])
            elif line.startswith(" "):
                number += 1
    return files


def finding(
    tool: str,
    rule_id: str,
    file: ChangedFile,
    line: int,
    quote: str,
    message: str,
    *,
    severity: Severity = Severity.MEDIUM,
    area: RiskArea = RiskArea.CONFIG,
) -> StaticFinding:
    return StaticFinding(
        tool=tool,
        rule_id=rule_id,
        file_path=file.path[:500] or "unknown",
        line_number=max(1, line),
        quoted_line=quote.strip()[:240] or "(empty line)",
        severity=severity,
        message=message,
        area=area,
    )
