"""`argus run`: runs a command and prints a short version of what it said.

Tests, builds and installs print thousands of lines that an agent then has to read. This keeps the
start, the end and everything around an error, and saves the full output to a file.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from argus.state import default_db_path
from contracts.errors import ArgusError
from gateway.redaction import redact_secrets
from gateway.token_saver import estimate_tokens

_SMALL_LINES, _SMALL_CHARS = 40, 3_000
_HEAD, _TAIL = 3, 15
_BEFORE, _AFTER = 2, 8
_MAX_LINES, _MAX_WIDTH = 160, 400
_MAX_BYTES = 20_000_000
_KEEP_LOGS = 20

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_TROUBLE = re.compile(
    r"error|fail|exception|traceback|panic|fatal|critical|warning|denied|not found|undefined|"
    r"unresolved|cannot|can't|conflict|vulnerab|timed? ?out|✗|✘|×|^E\s|^\s*>\s+\d+ \|",
    re.IGNORECASE,
)
# "0 errors" and "no failures" are good news, so they do not count as trouble.
_NO_TROUBLE = re.compile(r"\b(?:0|no|without)\s+(?:\w+\s+)?(?:errors?|fail\w*|warnings?)", re.I)
# A test that passed is good news too, even when it is called `test_login_fails`.
_PASSED = re.compile(
    r"\bPASSED(?:\s+\[\s*\d+%\])?\s*$|^\s*(?:[\u2713\u2714]\s|ok \d+\b|--- PASS\b)|\.\.\. ok\s*$"
)
_NUMBERS = re.compile(r"\d+")


class RunError(ArgusError):
    code = "RUN_ERROR"


@dataclass(frozen=True)
class Quiet:
    exit_code: int
    text: str
    tokens_before: int
    tokens_after: int


def plain_lines(output: str) -> list[str]:
    plain = _ANSI.sub("", output.replace("\r\n", "\n"))
    # A progress bar redraws one line over and over: only its last state matters.
    return [ln.rstrip("\r").rsplit("\r", 1)[-1].rstrip() for ln in plain.split("\n")]


def _fold_repeats(lines: list[str]) -> list[str]:
    """Collapse runs of lines that differ only in their numbers. Lines with trouble stay."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        shape, j = _NUMBERS.sub("#", lines[i]), i + 1
        while j < len(lines) and _NUMBERS.sub("#", lines[j]) == shape:
            j += 1
        same_text = len(set(lines[i:j])) == 1
        if j - i > 3 and (same_text or not _is_trouble(lines[i])):
            out += [lines[i], f"[{j - i - 2} more like this]", lines[j - 1]]
        else:
            out += lines[i:j]
        i = j
    return out


def _is_trouble(line: str) -> bool:
    line = line[:2_000]
    return not _PASSED.search(line) and bool(_TROUBLE.search(_NO_TROUBLE.sub("", line)))


def condense(output: str) -> str:
    """Shorten command output. Short output comes back unchanged, apart from colours."""
    lines = plain_lines(output)
    while lines and not lines[-1]:
        lines.pop()
    if len(lines) <= _SMALL_LINES and len("\n".join(lines)) <= _SMALL_CHARS:
        return "\n".join(lines)
    lines = _fold_repeats([ln for i, ln in enumerate(lines) if ln or (i and lines[i - 1])])

    total = len(lines)
    ends = set(range(min(_HEAD, total))) | set(range(max(0, total - _TAIL), total))
    keep, left_out = set(ends), 0
    for i, line in enumerate(lines):
        if not _is_trouble(line):
            continue
        around = set(range(max(0, i - _BEFORE), min(total, i + _AFTER + 1)))
        if line.startswith("Traceback"):  # Keep the whole stack and the line that names the error.
            j = i + 1
            while j < total and (not lines[j] or lines[j][0].isspace()):
                j += 1
            around |= set(range(i, min(total, j + 1)))
        if len(keep | around) > _MAX_LINES:
            left_out += i not in keep
        else:
            keep |= around

    out: list[str] = []
    previous = -1
    for i in sorted(keep):
        if i > previous + 1:
            out.append(f"[{i - previous - 1} lines hidden]")
        text = lines[i]
        out.append(text if len(text) <= _MAX_WIDTH else f"{text[:_MAX_WIDTH]} [line cut]")
        previous = i
    if left_out:
        out.append(f"[{left_out} more lines mention a problem. See the full output.]")
    return "\n".join(out)


def _log_file() -> Path:
    folder = default_db_path().parent / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    for old in sorted(folder.glob("run-*.log"))[: -(_KEEP_LOGS - 1)]:
        old.unlink(missing_ok=True)
    return folder / f"run-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().hex[:4]}.log"


def save_log(output: str) -> Path:
    log = _log_file()
    log.write_text(redact_secrets(output), encoding="utf-8", newline="\n")
    return log


def run_quietly(command: list[str]) -> Quiet:
    program = shutil.which(command[0])
    if program is None:
        raise RunError(f"There is no program called {command[0]}.")
    # To a file, not memory: a runaway command can print gigabytes.
    with tempfile.TemporaryFile() as output:
        try:
            code = subprocess.run(
                [program, *command[1:]], stdout=output, stderr=subprocess.STDOUT, check=False
            ).returncode
        except OSError as exc:
            raise RunError(f"Could not start {command[0]}: {exc}") from exc
        except KeyboardInterrupt:
            code = 130  # Stopped by the user. What it printed so far is still useful.
        size = output.seek(0, 2)
        output.seek(max(0, size - _MAX_BYTES))
        raw = output.read().decode("utf-8", "replace")
    if size > _MAX_BYTES:
        raw = f"[The first {size - _MAX_BYTES:,} bytes were dropped]\n{raw}"
    full = redact_secrets(raw)
    short = condense(full)
    before = estimate_tokens(raw)
    if estimate_tokens(short) < before * 0.9:
        short += f"\n[Shortened by Argus. Full output: {save_log(full)}]"
    return Quiet(code, short, before, estimate_tokens(short))
