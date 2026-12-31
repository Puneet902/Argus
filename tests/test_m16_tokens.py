"""Milestone 16: agents spend fewer tokens, and nothing they need goes missing."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from argus.gitrepo import working_diff
from argus.quiet import condense
from argus.server import instructions
from argus.service import ArgusService
from contracts import Decision
from contracts.errors import ContractValidationError
from contracts.tools import VerifyChangeInput
from gateway.server import slim
from tests.conftest import GitRunner

PASSWORD = "hunter2" + "-horse9"


def argus(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-P", "-m", "argus", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


# --- argus run ---


def test_short_output_is_left_alone() -> None:
    text = "one\n\n\n  two\nthree"
    assert condense(text + "\n") == text


def test_long_output_keeps_every_failure() -> None:
    lines = [f"tests/test_{i}.py PASSED" for i in range(3000)]
    lines[700:700] = [
        "Traceback (most recent call last):",
        *[f'  File "a{i}.py", line {i}, in f' for i in range(40)],
        "KeyError: 'total'",
    ]
    lines[2000:2000] = ["src/pay.ts(14,3): error TS2322: Type 'string' is not assignable"]
    lines += ["2 failed, 3000 passed in 9.1s"]
    short = condense("\n".join(lines))
    assert "KeyError: 'total'" in short
    assert 'File "a39.py", line 39' in short
    assert "error TS2322" in short
    assert "2 failed, 3000 passed" in short
    assert len(short) < len("\n".join(lines)) / 10


def test_different_errors_are_never_folded_together() -> None:
    noise = [f"compiling part {chr(97 + i % 26)}{i}" for i in range(200)]
    errors = [f"src/pay.ts({n},3): error TS2322: wrong type" for n in range(10, 20)]
    short = condense("\n".join(noise + errors + noise))
    assert all(e in short for e in errors)


def test_good_news_is_not_treated_as_trouble() -> None:
    lines = [f"step {chr(97 + i % 26)}{'x' * (i % 7)}: 0 errors, no warnings" for i in range(500)]
    assert len(condense("\n".join(lines)).splitlines()) < 40


def test_progress_bars_colours_and_too_many_errors() -> None:
    assert condense("\x1b[32mok\x1b[0m\r\n10%\r50%\r100%\n") == "ok\n100%"
    flood = "\n".join(f"error {chr(97 + i % 26)}{'y' * (i % 11)} in file {i}" for i in range(5000))
    short = condense(flood)
    assert "more lines mention a problem" in short
    assert len(short.splitlines()) < 200


def test_run_keeps_the_exit_code_hides_secrets_and_saves_the_rest(
    repo: Path, tmp_path: Path
) -> None:
    script = repo / "noisy.py"
    script.write_text(
        "import sys\n"
        "for i in range(2000): print('building module', 'abcdefg'[i % 7], i)\n"
        f"print('password = \"{PASSWORD}\"')\n"
        "print('error: disk full', file=sys.stderr)\nsys.exit(3)\n",
        encoding="utf-8",
    )
    out = argus(repo, "run", "--", sys.executable, "noisy.py")
    assert out.returncode == 3, out.stderr
    assert "error: disk full" in out.stdout
    assert PASSWORD not in out.stdout
    log = next((tmp_path / "home" / "logs").glob("run-*.log")).read_text(encoding="utf-8")
    assert "building module" in log and " 1234" in log
    assert PASSWORD not in log

    saved = argus(repo, "saved").stdout
    assert "tokens saved in acme/shop" in saved
    assert "About 0" not in saved


def test_run_says_when_there_is_no_such_program(repo: Path) -> None:
    assert argus(repo, "run", "--", "no-such-program-xyz").returncode == 2
    assert argus(repo, "run").returncode == 2


# --- Argus reads the change itself ---


def _check(service: ArgusService, repo_name: str = "shop") -> dict[str, object]:
    verify = service.handlers()["verify_change"]
    inp = VerifyChangeInput.model_validate({"repo": repo_name, "change_id": "c1"})
    return verify("codex", inp, "evt")


def test_verify_without_a_diff_reads_the_folder(repo: Path, git: GitRunner) -> None:
    service = ArgusService(folder=repo)
    service.reads_folder = True
    with pytest.raises(ContractValidationError, match="no change"):
        _check(service)

    (repo / "app.py").write_text("eval(data)\n", encoding="utf-8")  # Not staged.
    (repo / "new.py").write_text("eval(data)\n", encoding="utf-8")  # Git does not know it.
    result = _check(service)
    assert result["decision"] == Decision.BLOCK
    assert "NOT checked" in str(result["summary"]) and "new.py" in str(result["summary"])

    git(repo, "add", "-N", "new.py")
    result = _check(service)
    assert "NOT checked" not in str(result["summary"])
    assert {f.file_path for f in result["findings"]} == {"app.py", "new.py"}  # type: ignore[attr-defined]

    with pytest.raises(ContractValidationError, match="git diff"):
        _check(service, "somebody/else")
    service.state.close()


def test_a_team_server_never_reads_its_own_folder(repo: Path) -> None:
    (repo / "app.py").write_text("eval(data)\n", encoding="utf-8")
    service = ArgusService(folder=repo)
    with pytest.raises(ContractValidationError, match="git diff"):
        _check(service)
    service.state.close()


def test_hidden_files_are_still_read(repo: Path) -> None:
    (repo / ".gitattributes").write_text("*.py binary\n", encoding="utf-8")
    (repo / "app.py").write_text("eval(data)\n", encoding="utf-8")
    diff, new = working_diff(repo)
    assert "+eval(data)" in diff
    assert new == [".gitattributes"]


def test_a_project_without_commits_works(tmp_path: Path, git: GitRunner) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("eval(data)\n", encoding="utf-8")
    git(tmp_path, "add", "a.py")
    assert "+eval(data)" in working_diff(tmp_path)[0]


# --- Smaller answers ---


def test_slim_drops_only_what_an_agent_cannot_use() -> None:
    full = {
        "released": False,
        "count": 0,
        "event_id": "e",
        "warnings": [],
        "findings": [{"line_number": 3, "message": "Bad", "source_url": "x", "area": None}],
    }
    assert slim(full) == {
        "released": False,
        "count": 0,
        "findings": [{"line_number": 3, "message": "Bad"}],
    }


def test_reply_style_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_REPLIES", raising=False)
    assert "Never shorten code" in instructions(local=True)
    assert "argus run" in instructions(local=True)
    assert "argus run" not in instructions(local=False)
    monkeypatch.setenv("ARGUS_REPLIES", "normal")
    assert "Never shorten code" not in instructions(local=True)


def test_codex_gets_settings_it_can_read(repo: Path) -> None:
    local = tomllib.loads(argus(repo, "connect", "codex").stdout)["mcp_servers"]["argus"]
    assert Path(local["command"]) == Path(sys.executable)
    assert local["args"][-1] == "serve"
    assert local["env"] == {"ARGUS_AGENT_ID": "codex"}
    team = tomllib.loads(argus(repo, "connect", "codex", "--url", "http://s:8300/mcp").stdout)
    assert team["mcp_servers"]["argus"] == {
        "url": "http://s:8300/mcp",
        "bearer_token_env_var": "ARGUS_TOKEN",
    }
