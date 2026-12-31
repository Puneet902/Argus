"""Milestone 20: "all tests pass" is checked, not believed."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from argus.proof import fingerprint, is_test_command
from argus.service import ArgusService
from contracts import Decision
from contracts.tools import VerifyChangeInput
from tests.conftest import GitRunner

PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]


def argus(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-P", "-m", "argus", *args], cwd=cwd, capture_output=True, text=True
    )


@pytest.fixture
def shop(repo: Path, git: GitRunner, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    (repo / "test_shop.py").write_text(
        "from shop import total\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    (repo / "shop.py").write_text("def total(x):\n    return sum(x)\n", encoding="utf-8")
    git(repo, "add", ".")
    return repo


def test_a_real_test_run_is_proof_until_the_code_changes(shop: Path, git: GitRunner) -> None:
    assert "No proof: no test run is on record" in argus(shop, "check").stdout

    assert argus(shop, "run", "--", *PYTEST).returncode == 0
    assert "passed on exactly this code" in argus(shop, "check").stdout

    (shop / "README.md").write_text("Notes\n", encoding="utf-8")
    git(shop, "add", ".")
    assert "passed on exactly this code" in argus(shop, "check").stdout  # Notes change nothing.

    (shop / "shop.py").write_text("def total(x):\n    return 0\n", encoding="utf-8")
    git(shop, "add", ".")
    out = argus(shop, "check").stdout
    assert "No proof: the code changed after the last test run (shop.py)" in out

    assert argus(shop, "run", "--", *PYTEST).returncode == 1
    out = argus(shop, "check")
    assert "FAILED on exactly this code" in out.stdout
    assert "passed with warnings" in out.stdout
    assert out.returncode == 0  # Saving unfinished work is still allowed.


def test_forgetting_to_add_a_file_is_not_proof(shop: Path) -> None:
    (shop / "helper.py").write_text("X = 1\n", encoding="utf-8")  # Never added to Git.
    assert argus(shop, "run", "--", *PYTEST).returncode == 0
    assert "(helper.py)" in argus(shop, "check").stdout


def test_a_small_run_cannot_hide_a_failed_one(shop: Path, git: GitRunner) -> None:
    with (shop / "test_shop.py").open("a", encoding="utf-8") as f:
        f.write("\n\ndef test_empty():\n    assert total([]) == 1\n")
    git(shop, "add", ".")
    assert argus(shop, "run", "--", *PYTEST).returncode == 1
    assert argus(shop, "run", "--", *PYTEST, "-k", "test_total").returncode == 0
    assert "FAILED on exactly this code" in argus(shop, "check").stdout


def test_dependencies_and_templates_count_as_code(shop: Path, git: GitRunner) -> None:
    argus(shop, "run", "--", *PYTEST)
    (shop / "requirements.txt").write_text("requests\n", encoding="utf-8")
    (shop / "page.html").write_text("<p>", encoding="utf-8")
    git(shop, "add", ".")
    assert "(page.html, requirements.txt)" in argus(shop, "check").stdout


def test_a_merge_conflict_gets_a_clear_answer(shop: Path, git: GitRunner) -> None:
    git(shop, "commit", "-qm", "one", "--no-verify")
    git(shop, "checkout", "-qb", "other")
    for branch, text in (("other", "X = 1\n"), ("-", "X = 2\n")):
        if branch == "-":
            git(shop, "checkout", "-q", "-")
        (shop / "shop.py").write_text(text, encoding="utf-8")
        git(shop, "commit", "-qam", text.strip(), "--no-verify")
    subprocess.run(["git", "merge", "other"], cwd=shop, capture_output=True)
    out = argus(shop, "check")
    assert out.returncode == 2
    assert "Finish the merge first" in out.stderr
    assert "write-tree" not in out.stderr


def test_taking_a_fingerprint_changes_nothing(shop: Path, git: GitRunner) -> None:
    (shop / "new.py").write_text("X = 1\n", encoding="utf-8")
    before = git(shop, "status", "--porcelain").stdout
    first = fingerprint(shop)
    assert first and fingerprint(shop) == first
    assert git(shop, "status", "--porcelain").stdout == before
    (shop / "new.py").write_text("X = 2\n", encoding="utf-8")
    assert fingerprint(shop) != first


def test_agents_see_the_proof_too(shop: Path) -> None:
    argus(shop, "run", "--", *PYTEST)
    service = ArgusService(folder=shop)
    service.reads_folder = True
    verify = service.handlers()["verify_change"]
    inp = VerifyChangeInput.model_validate({"repo": "shop", "change_id": "c"})
    result = verify("codex", inp, "evt")
    assert result["decision"] == Decision.PASS
    assert "passed on exactly this code" in str(result["summary"])
    service.state.close()


@pytest.mark.parametrize(
    "command",
    [
        "pytest -q", "pytest -n 4", "python -m pytest", "C:\\venv\\python.exe -P -m pytest", "uv run pytest tests",
        "npm test", "npm.cmd run test:unit", "npx vitest run", "yarn test", "go test ./...",
        "cargo test", "./gradlew test", "mvn -q test", "make test", "dotnet test", "python3 -m unittest",
    ],
)  # fmt: skip
def test_test_commands_are_recognised(command: str) -> None:
    assert is_test_command(command.split())


@pytest.mark.parametrize(
    "command",
    [
        "pytest --version", "make -n test", "pytest --collect-only", "echo pytest", "npm install jest", "npm run build",
        "pip install pytest", "python test_app.py", "go build ./...", "bash -c pytest", "ls tests", "",
        "python -c pytest", "uv pip install pytest",
    ],
)  # fmt: skip
def test_other_commands_prove_nothing(command: str) -> None:
    assert not is_test_command(command.split())
