"""Milestone 26: tokens are saved in everyday work, and nothing an agent asked to read is cut."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from argus import agenthook, thrift
from argus.thrift import handle, kind, shorten

LOG = "\n".join(f"src/test_{i}.py::test_a{i} PASSED" for i in range(400)) + "\n400 passed in 3s"
FOUND = "\n".join(f"src/a{i // 50}.py:{i}:    total = total + price  # {i}" for i in range(500))


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("pytest -v", "noise"),
        ("cd shop && npm install", "noise"),
        ("cd shop; npm run build 2>&1", "noise"),
        ("uv run pytest", "noise"),
        ("CI=1 python -m pytest tests", "noise"),
        (".venv/Scripts/python.exe -m pip install x", "noise"),
        ("docker logs web", "noise"),
        ("rg -n 'a|b;c' src", "search"),
        ("cat notes.txt | grep total | sort", "search"),
        ("git grep -n total", "search"),
        ("git diff HEAD~1", "diff"),
        ("git -C x show abc", "read"),  # In doubt: leave it alone.
        ("cat src/app.py", "read"),
        ("sed -n 1,400p src/app.py", "read"),
        ("pytest | tail -300", "read"),  # It chose how much to see.
        ("grep -rn total . | head -400", "read"),
        ("cat a.py; grep -n total b.py", "read"),
        ("npm view react", "read"),
        ("pip list", "read"),
        ("pip freeze", "read"),
        ("make --help", "read"),
        ("python report.py", "read"),
        ("curl https://api.test/orders", "read"),
        ("python - <<'X'\npytest\nX", "read"),
        ("echo 'not closed", "read"),
        ("", "read"),
    ],
)
def test_only_clear_cases_are_shortened(command: str, expected: str) -> None:
    assert kind(command) == expected


def test_windows_commands_are_understood() -> None:
    assert kind(r"cd C:\shop; .\gradlew.bat build", powershell=True) == "noise"
    assert kind(r"Get-Content C:\shop\a.py", powershell=True) == "read"
    assert kind("Get-ChildItem -Recurse | Select-String total", powershell=True) == "search"


def test_what_the_agent_reads_stays_whole() -> None:
    assert shorten("cat src/app.py", LOG) is None
    assert shorten("pytest", "3 passed") is None
    assert shorten("pytest", LOG + "\n[Shortened by Argus. Full output: x]") is None


def test_logs_keep_the_failure() -> None:
    bad = LOG.replace("src/test_200.py::test_a200 PASSED", "E   KeyError: 'total'")
    short = shorten("pytest -v", bad)
    assert short is not None
    assert "KeyError: 'total'" in short and "400 passed" in short
    assert len(short) < len(bad) / 5


def test_search_names_every_file_and_counts_the_rest() -> None:
    short = shorten("grep -rn total src", FOUND)
    assert short is not None
    assert all(f"src/a{i}.py" in short for i in range(10))
    assert short.count("[42 more in this file]") == 10
    assert "450:    total = total + price  # 450" in short
    many = "\n".join(f"folder/file{'x' * (i % 9)}{i}.txt" for i in range(1000))
    short = shorten("find . -name '*.txt'", many)
    assert short is not None and "[880 more results." in short


def test_a_generated_file_is_hidden_from_a_diff_but_code_never() -> None:
    def part(name: str) -> str:
        return f"diff --git a/{name} b/{name}\n" + "".join(f"+line {i}\n" for i in range(600))

    both = part("package-lock.json") + part("src/app.py")
    short = shorten("git diff", both)
    assert short is not None
    assert part("src/app.py") in short
    assert "600 lines" not in short and "lines of a generated file hidden" in short
    assert shorten("git diff package-lock.json", both) is None  # It asked for that file.
    assert shorten("git diff", part("src/app.py")) is None


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ARGUS_OUTPUT", raising=False)
    monkeypatch.delenv("ARGUS_REPLIES", raising=False)
    return tmp_path


def claude(cwd: Path, command: str, output: object) -> str:
    reply = {"stdout": output, "stderr": "warn", "interrupted": False, "isImage": False}
    data = {"cwd": str(cwd), "tool_name": "Bash", "tool_response": reply}
    return json.dumps({**data, "tool_input": {"command": command}})


def test_claude_code_gets_the_same_shape_back(home: Path) -> None:
    secret = "hunter2" + "-horse9"
    out = handle(claude(home, "pytest", LOG + f'\npassword = "{secret}"'), "claude-code")
    new = out["hookSpecificOutput"]["updatedToolOutput"]
    assert set(new) == {"stdout", "stderr", "interrupted", "isImage"} and new["stderr"] == "warn"
    assert "[Shortened by Argus. Full output: " in new["stdout"]
    log = next((home / "home" / "logs").glob("run-*.log")).read_text(encoding="utf-8")
    assert "test_a200 PASSED" in log and secret not in log
    assert handle(claude(home, "cat a.py", LOG), "claude-code") == {}
    assert handle(claude(home, "pytest", None), "claude-code") == {}
    # Claude Code shortens this much by itself. Counting it would be a false saving.
    assert handle(claude(home, "pytest", LOG * 3), "claude-code") == {}


def test_antigravity_keeps_how_the_command_ended(home: Path) -> None:
    top = "Command exited with code 1.\n\nCommand output:\n"
    data = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest -v"}},
        "workspacePaths": [str(home)],
        "result": top + LOG,
    }
    short = handle(json.dumps(data), "antigravity")["overwriteResult"]
    assert short.startswith(top) and len(short) < len(LOG) / 5
    assert handle(json.dumps({**data, "toolCall": None}), "antigravity") == {}


def test_it_can_be_switched_off(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARGUS_OUTPUT", "full")
    assert handle(claude(home, "pytest", LOG), "claude-code") == {}


@pytest.mark.parametrize("raw", ["", "nope", "[]", "null", "{}", '{"tool_response": 3}'])
def test_it_never_breaks_the_agent(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, raw: str
) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw.encode())))
    monkeypatch.setattr(sys, "argv", ["thrift", "claude-code"])
    assert thrift.main() == 0
    assert json.loads(capsys.readouterr().out) == {}


def test_short_replies_are_asked_for_once(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ask = agenthook._ask_for_short_replies
    text = ask({"source": "startup"})["hookSpecificOutput"]["additionalContext"]
    assert "normal conversation" in text and "Never shorten code" in text
    assert ask({"source": "compact"})  # The summary may have dropped it.
    assert ask({"source": "resume"}) == {}
    monkeypatch.setenv("ARGUS_REPLIES", "normal")
    assert ask({"source": "startup"}) == {}


@pytest.mark.parametrize("agent", ["claude-code", "antigravity"])
def test_switching_on_twice_and_off_again_leaves_nothing(tmp_path: Path, agent: str) -> None:
    path, changed = agenthook.switch(tmp_path, agent, on=True)
    hooks = {"claude-code": 3, "antigravity": 2}[agent]
    assert changed and path.read_text(encoding="utf-8").count("argus.thrift") == hooks
    assert not agenthook.switch(tmp_path, agent, on=True)[1]
    agenthook.switch(tmp_path, agent, on=False)
    assert "argus" not in path.read_text(encoding="utf-8")
