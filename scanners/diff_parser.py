"""Unified diff parser producing structured file, line, and function metadata."""

from __future__ import annotations

import re

from contracts.domain import ParsedDiff, ParsedFileDiff

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@(?:\s*(.*))?$")
FUNC_RE = re.compile(r"\b(?:def|class|function|async\s+function)\s+([A-Za-z_][A-Za-z0-9_]*)")


def parse_unified_diff(diff_text: str, *, max_lines: int = 20_000) -> ParsedDiff:
    """Parse a unified diff into files, added/removed lines, and touched functions."""
    if not diff_text or not diff_text.strip():
        return ParsedDiff()

    raw_lines = diff_text.splitlines()
    truncated = len(raw_lines) > max_lines
    lines = raw_lines[:max_lines]

    files: list[ParsedFileDiff] = []
    current: ParsedFileDiff | None = None
    new_line_no = 0
    old_line_no = 0
    total_added = 0
    total_removed = 0
    pending_old: str | None = None

    def _flush() -> None:
        nonlocal current
        if current is not None:
            current.functions = list(dict.fromkeys(current.functions))
            files.append(current)
            current = None

    for line in lines:
        if line.startswith("diff --git "):
            _flush()
            pending_old = None
            parts = line.split()
            path = parts[-1].removeprefix("b/") if len(parts) >= 4 else "unknown"
            old_p = parts[-2].removeprefix("a/") if len(parts) >= 4 else None
            current = ParsedFileDiff(path=path, old_path=old_p, status="modified")
            continue

        if line.startswith("rename from "):
            pending_old = line.removeprefix("rename from ").strip()
            continue

        if line.startswith("rename to "):
            new_p = line.removeprefix("rename to ").strip()
            _flush()
            current = ParsedFileDiff(path=new_p, old_path=pending_old, status="renamed")
            continue

        if line.startswith("Binary files ") or line == "GIT binary patch":
            if current is None:
                current = ParsedFileDiff(path="binary", status="binary")
            else:
                current.status = "binary"
            continue

        if line.startswith("--- "):
            p = line[4:].strip().split("\t", 1)[0]
            pending_old = None if p == "/dev/null" else p.removeprefix("a/")
            continue

        if line.startswith("+++ "):
            p = line[4:].strip().split("\t", 1)[0]
            if p == "/dev/null":
                if current is None:
                    current = ParsedFileDiff(path=pending_old or "deleted", status="deleted")
                else:
                    current.status = "deleted"
            else:
                clean = p.removeprefix("b/")
                status = "added" if pending_old is None else "modified"
                if current is None:
                    current = ParsedFileDiff(path=clean, old_path=pending_old, status=status)
                else:
                    current.path = clean
                    if status == "added" and current.status != "renamed":
                        current.status = "added"
            continue

        m = HUNK_RE.match(line)
        if m:
            new_line_no = int(m.group(1))
            old_line_no = new_line_no
            ctx = (m.group(2) or "").strip()
            if current is not None and ctx:
                fm = FUNC_RE.search(ctx)
                if fm:
                    current.functions.append(fm.group(1))
            continue

        if current is None or current.status == "binary":
            continue

        if line.startswith("+") and not line.startswith("+++"):
            content = line[1:]
            current.added_lines[new_line_no] = content
            fm = FUNC_RE.search(content)
            if fm:
                current.functions.append(fm.group(1))
            new_line_no += 1
            total_added += 1
        elif line.startswith("-") and not line.startswith("---"):
            current.removed_lines[old_line_no] = line[1:]
            old_line_no += 1
            total_removed += 1
        elif line.startswith(" "):
            new_line_no += 1
            old_line_no += 1

    _flush()
    return ParsedDiff(
        files=files,
        total_added=total_added,
        total_removed=total_removed,
        truncated=truncated,
    )


def quote_exists_in_diff(file_path: str, quoted_line: str, parsed: ParsedDiff) -> bool:
    """Verify that a quoted line appears verbatim in the added lines of the diff."""
    needle = quoted_line.strip()
    if not needle:
        return False
    for f in parsed.files:
        if f.path != file_path and file_path != "*":
            continue
        for line_text in f.added_lines.values():
            if needle == line_text.strip() or needle in line_text:
                return True
    return False
