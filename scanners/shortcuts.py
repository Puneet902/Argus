"""Finds changes that make a problem look solved: tests removed, skipped or emptied, errors hidden.

All of these can be right, so they are warnings. The point is that a person hears about it.
"""

from __future__ import annotations

import re
from collections import Counter

from contracts.domain import StaticFinding
from scanners.change import ChangedFile, changed_files, finding

TOOL = "argus-shortcuts"

_TEST_FILE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|spec|specs)/|(?:^|/)(?:test_[^/]*|conftest)\.py$"
    r"|(?:_test|\.test|\.spec|_spec|Tests?)\.\w+$"
)
_CODE_FILE = re.compile(r"\.(?:py|[cm]?[jt]sx?|go|java|kt|rb|php|cs|rs|swift|scala)$", re.I)
_TEST_NAME = re.compile(
    r"^\s*(?:async\s+)?def\s+(test\w*)\s*\("
    r"|^\s*(?:it|test)(?:\.(?:each|concurrent)\b[^\n]{0,200}?)?\(\s*(['\"`][^'\"`]{1,200})"
    r"|^\s*func\s+(Test\w+)\s*\("
    r"|^\s*(?:public\s+)?void\s+(test\w+|\w+Test|should\w+)\s*\("
)
_SKIP = re.compile(
    r"@(?:pytest\.mark\.(?:skip|xfail)|unittest\.(?:skip|expectedFailure))\w*"
    r"|\bpytest\.(?:skip|xfail)\(|\bself\.skipTest\("
    r"|\b(?:it|test|describe|context)\.(?:skip|only|todo|fixme)\b|\b(?:xit|xtest|xdescribe|fdescribe|fit)\("
    r"|\bt\.Skip(?:Now|f)?\(|^\s*@(?:Disabled|Ignore)\b|^\s*#\[ignore"
)
_ALWAYS_TRUE = re.compile(
    r"\bassert\s+(?:True|1|1\s*==\s*1|True\s*==\s*True)\s*(?:$|,|#)"
    r"|\.assertTrue\(\s*True\s*\)|\bexpect\(\s*(true|1)\s*\)\.(?:toBe|toEqual)\(\s*\1\s*\)"
    r"|\bassert\(\s*true\s*\)|\bassertTrue\(\s*true\s*\)"
)
_ASSERT = re.compile(
    r"^\s*assert\b|\.assert\w*\(|\bassert\w*\(|\bexpect\(|\bt\.(?:Error|Fatal)f?\("
)
_CATCH_ALL = re.compile(
    r"^\s*except\s*(?:\(?\s*(?:Base)?Exception\s*\)?(?:\s+as\s+\w+)?)?\s*:\s*(.*)$"
)
_EMPTY_CATCH = re.compile(r"\bcatch\s*(?:\([^)]{0,80}\))?\s*\{\s*(?://[^\n]*|/\*[^*]*\*/)?\s*\}")
_CHECKS_OFF = re.compile(
    r"@ts-nocheck|/\*\s*eslint-disable\s*\*/|^\s*#\s*(?:ruff|flake8):\s*noqa\s*$"
    r"|^\s*#\s*mypy:\s*ignore-errors|^\s*continue-on-error:\s*true|\bgit\s+commit\b[^\n]{0,200}--no-verify"
)


def is_test_file(path: str) -> bool:
    return bool(_CODE_FILE.search(path) and _TEST_FILE.search(path))


def test_names(lines: list[str]) -> Counter[str]:
    names: Counter[str] = Counter()
    for line in lines:
        if match := _TEST_NAME.search(line[:500]):
            names[next(g for g in match.groups() if g).strip("'\"`")] += 1
    return names


def _asserts(lines: list[str]) -> int:
    return sum(bool(_ASSERT.search(line[:500])) for line in lines)


def _in_tests(file: ChangedFile, gone: Counter[str]) -> list[StaticFinding]:
    out: list[StaticFinding] = []
    removed = test_names(file.removed)
    missing = [name for name in removed if gone[name] > 0]
    if missing:
        shown = ", ".join(missing[:3]) + (
            f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        )
        message = f"{len(missing)} test(s) removed: {shown}. Say why, or put them back."
        line = 1 if file.deleted else file.first_line
        out.append(finding(TOOL, "TEST-REMOVED", file, line, missing[0], message[:1000]))
    else:
        lost = _asserts(file.removed) - _asserts([text for _, text in file.added])
        if lost >= 2:
            message = f"The tests here check {lost} fewer things than before. Say why."
            out.append(
                finding(TOOL, "TEST-WEAKER", file, file.first_line, "asserts removed", message)
            )
    skipped_before = Counter(ln.strip() for ln in file.removed if _SKIP.search(ln[:500]))
    for number, text in file.added:
        line_text = text[:500]
        if _SKIP.search(line_text):
            if skipped_before[text.strip()] > 0:  # Only moved or indented.
                skipped_before[text.strip()] -= 1
                continue
            message = "Some tests no longer run. Fix the cause, or tell the user why."
            out.append(finding(TOOL, "TEST-SKIPPED", file, number, text, message))
        elif _ALWAYS_TRUE.search(line_text):
            message = "This check can never fail, so it tests nothing."
            out.append(finding(TOOL, "TEST-EMPTY", file, number, text, message))
    return out


def _hidden_errors(file: ChangedFile) -> list[StaticFinding]:
    out: list[StaticFinding] = []
    message = "Every error is caught and thrown away, so nobody will see it fail."
    following = {number: text for number, text in file.added}
    for number, text in file.added:
        line_text = text[:500]
        hidden = bool(_EMPTY_CATCH.search(line_text))
        if match := _CATCH_ALL.match(line_text):
            body = match.group(1).split("#")[0].strip() or following.get(number + 1, "").strip()
            hidden = body.split("#")[0].strip() in {"pass", "..."}
        if hidden:
            out.append(finding(TOOL, "ERROR-HIDDEN", file, number, text, message))
    return out


def find_shortcuts(diff: str) -> list[StaticFinding]:
    files = changed_files(diff)
    # A test that moved to another file is not gone.
    gone: Counter[str] = Counter()
    for file in files:
        gone.update(test_names(file.removed))
    for file in files:
        gone.subtract(test_names([text for _, text in file.added]))
    out: list[StaticFinding] = []
    for file in files:
        is_code = bool(_CODE_FILE.search(file.path))
        if is_code and _TEST_FILE.search(file.path):
            out += _in_tests(file, gone)
        elif is_code:
            out += _hidden_errors(file)
        if is_code or file.path.endswith((".yml", ".yaml", ".sh")):
            for number, text in file.added:
                if _CHECKS_OFF.search(text[:500]):
                    message = "This switches off checks that would find mistakes. Say why."
                    out.append(finding(TOOL, "CHECKS-OFF", file, number, text, message))
    return out
