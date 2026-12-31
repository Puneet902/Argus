"""Milestone 13: the assembled program, tested the way people and agents really use it."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from argus.gitrepo import short_name
from argus.models import NoModel, RedactingModel
from argus.service import NOT_RESERVED, ArgusService
from argus.state import SharedState
from contracts import Decision
from contracts.errors import ArgusError, ContractValidationError
from contracts.events import make_event
from contracts.interfaces import StaticScanner
from contracts.tools import (
    ClaimWorkInput,
    ReportOutcomeInput,
    SearchLessonsInput,
    VerifyChangeInput,
)
from graphs import VerifierGraph
from knowledge import HybridRuleStore
from testkit import FakeEventBus, FakeModelClient

SQLI = (
    "--- a/app/db.py\n+++ b/app/db.py\n@@ -10,1 +10,2 @@\n"
    ' def get(c, uid):\n+    return c.execute(f"SELECT * FROM users WHERE id = {uid}")\n'
)
FAKE_PASSWORD = "hunter2" + "-horse9"


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ARGUS_AI", "off")
    folder = tmp_path / "shop"
    folder.mkdir()
    run_git(folder, "init", "-q", "-b", "main")
    run_git(folder, "remote", "add", "origin", "https://github.com/Acme/Shop.git")
    (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    run_git(folder, "add", ".")
    run_git(folder, "commit", "-qm", "start")
    return folder


@pytest.fixture
def service(project: Path) -> Iterator[ArgusService]:
    svc = ArgusService(folder=project)
    yield svc
    svc.state.close()


def argus(cwd: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-P", "-m", "argus", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


# --- Through a real MCP client ---


def _server(project: Path, name: str, module: list[str]) -> StdioServerParameters:
    env = {**os.environ, "ARGUS_AGENT_ID": name}
    return StdioServerParameters(
        command=sys.executable, args=["-P", "-m", *module], env=env, cwd=str(project)
    )


async def _call(session: ClientSession, tool: str, **args: Any) -> dict[str, Any]:
    result = await session.call_tool(tool, args)
    text = result.content[0].text  # type: ignore[union-attr]
    assert not result.isError, text
    return json.loads(text)


@pytest.mark.integration
async def test_two_real_servers_block_bad_code_and_see_each_other(project: Path) -> None:
    codex, claude = (
        _server(project, "codex", ["gateway"]),
        _server(project, "claude", ["argus", "serve"]),
    )
    async with (
        stdio_client(codex) as a,
        stdio_client(claude) as b,
        ClientSession(*a) as first,
        ClientSession(*b) as second,
    ):
        info = await first.initialize()
        await second.initialize()
        assert "verify_change" in (info.instructions or "")
        tools = (await first.list_tools()).tools
        assert len(tools) == 8
        assert all(t.description for t in tools)

        verdict = await _call(first, "verify_change", repo="shop", diff=SQLI, change_id="c1")
        assert verdict["decision"] == "block"
        assert verdict["findings"][0]["line_number"] == 11

        mine = await _call(
            first, "claim_work", repo="Acme/Shop", paths=["src/auth.py"], reason="login fix"
        )
        assert mine["released"] is False
        # A different process, spelling the repo differently, is still told the file is taken.
        theirs = await _call(
            second, "claim_work", repo="shop", paths=["src/auth.py"], reason="tidy up"
        )
        assert theirs["claim_id"] == NOT_RESERVED
        assert theirs["released"] is True
        assert theirs["warnings"][0]["conflicting_agent_id"].startswith("codex-")

        await _call(
            first,
            "report_outcome",
            repo="shop",
            change_id="c0",
            outcome="reverted",
            summary="Removing the retry loop in checkout broke slow payments",
        )
        found = await _call(second, "search_lessons", query="checkout retry loop", repo="shop")
        assert "slow payments" in found["lessons"][0]["summary"]

        rules = await _call(
            second, "get_security_guidance", repo="shop", task="Add a login form using SQL"
        )
        assert rules["rules"]

        trail = await _call(second, "get_audit_trail", repo="shop", change_id="c1")
        assert trail["chain_valid"] is True
        assert {r["event_type"] for r in trail["records"]} == {
            "verifier.finding",
            "tool.verify_change",
        }


# --- Commits ---


def test_hook_stops_a_bad_commit_and_allows_a_good_one(project: Path) -> None:
    assert argus(project, "hook").returncode == 0
    (project / "app.py").write_text(f'password = "{FAKE_PASSWORD}"\n', encoding="utf-8")
    run_git(project, "add", ".")
    bad = run_git(project, "commit", "-m", "bad")
    assert bad.returncode != 0
    output = bad.stdout + bad.stderr
    assert "app.py:1" in output
    assert FAKE_PASSWORD not in output
    assert "Warning" not in output

    (project / "app.py").write_text('password = os.environ["PASSWORD"]\n', encoding="utf-8")
    run_git(project, "add", ".")
    good = run_git(project, "commit", "-m", "good")
    assert good.returncode == 0, good.stderr
    assert argus(project, "hook", "--remove").returncode == 0


def test_hook_leaves_an_existing_hook_alone(project: Path) -> None:
    hook = project / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    result = argus(project, "hook")
    assert result.returncode == 2
    assert "echo mine" in hook.read_text(encoding="utf-8")


def test_branch_check_marks_the_line_on_github(project: Path) -> None:
    run_git(project, "checkout", "-qb", "feature")
    (project / "db.py").write_text("x = 1\ny = eval(x)\n", encoding="utf-8")
    run_git(project, "add", ".")
    run_git(project, "commit", "-qm", "feature")
    result = argus(project, "check", "--base", "main", "--format", "github")
    assert result.returncode == 1
    assert "::error file=db.py,line=2::" in result.stdout
    assert argus(project, "check", "--base", "no-such-branch").returncode == 2


def test_log_reports_tampering(project: Path, tmp_path: Path) -> None:
    argus(project, "check", "--file", "-", stdin=SQLI)
    assert argus(project, "log").returncode == 0
    db = sqlite3.connect(tmp_path / "home" / "argus.db")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE history SET payload = '{}'")
    db.execute("DROP TRIGGER history_no_update")
    db.execute("UPDATE history SET payload = '{}'")
    db.commit()
    db.close()
    result = argus(project, "log")
    assert result.returncode == 1
    assert "altered at entry 0" in result.stdout


# --- Lessons from Git ---


def _commit(project: Path, text: str, message: str) -> None:
    (project / "app.py").write_text(text, encoding="utf-8")
    run_git(project, "commit", "-qam", message)


def test_reverts_become_lessons_once_and_vanish_if_reapplied(
    project: Path, service: ArgusService
) -> None:
    _commit(project, "cache = True\n", "Cache login tokens forever")
    run_git(project, "revert", "--no-edit", "HEAD")
    body = run_git(project, "log", "-1", "--format=%B").stdout.strip()
    run_git(
        project, "commit", "-q", "--amend", "-m", f"{body}\n\nLogged-out users stayed logged in."
    )
    found = service.search(SearchLessonsInput(query="cache login tokens", repo="shop"))
    assert len(found) == 1
    assert "stayed logged in" in found[0].summary
    assert found[0].paths == ["app.py"]
    assert service.learn_from_reverts() == 0

    _commit(project, "fast = True\n", "Use the fast parser")
    run_git(project, "revert", "--no-edit", "HEAD")
    run_git(project, "revert", "--no-edit", "HEAD")  # Put it back.
    assert service.learn_from_reverts() == 0


def test_sensitive_lesson_waits_for_a_person(service: ArgusService) -> None:
    lesson, _ = service.report(
        "a1",
        ReportOutcomeInput.model_validate(
            {
                "repo": "shop",
                "change_id": "c9",
                "outcome": "reverted",
                "summary": "Shorter session cookies logged people out early",
                "areas": ["auth"],
            }
        ),
    )
    assert lesson is not None and lesson.needs_human_review
    query = SearchLessonsInput(query="session cookies", repo="shop")
    assert service.search(query) == []
    assert service.approve_lesson(lesson.id) is not None
    assert [x.id for x in service.search(query)] == [lesson.id]


def test_very_short_outcome_summary_is_recorded(service: ArgusService) -> None:
    inp = ReportOutcomeInput.model_validate(
        {"repo": "shop", "change_id": "c2", "outcome": "merged", "summary": "fine."}
    )
    assert service.report("a1", inp)[1] is False
    assert service.report("a1", inp)[1] is True


# --- Claims ---


def _claim(**kw: Any) -> ClaimWorkInput:
    return ClaimWorkInput.model_validate({"repo": "shop", "reason": "work", **kw})


def test_only_one_of_many_agents_gets_a_file(project: Path) -> None:
    services = [ArgusService(folder=project) for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        results = list(
            pool.map(lambda p: p[1].claim(f"a{p[0]}", _claim(paths=["x.py"])), enumerate(services))
        )
    assert sum(not r["released"] for r in results) == 1
    for s in services:
        s.state.close()


def test_claims_have_owners_and_cover_folders(service: ArgusService) -> None:
    held = service.claim("a1", _claim(paths=["src"]))
    assert service.claim("a2", _claim(paths=["src/deep/x.py"]))["released"] is True
    with pytest.raises(ContractValidationError):
        service.claim("a2", _claim(paths=["src"], claim_id=held["claim_id"], release=True))
    assert service.release_all("a1") == 1
    assert service.claim("a2", _claim(paths=["src/deep/x.py"]))["released"] is False


# --- Never pass what was not checked ---


class CrashingScanner(StaticScanner):
    @property
    def name(self) -> str:
        return "crashy"

    def scan(self, file_path: str, content: str) -> list[Any]:
        raise RuntimeError("boom")


def _check(service: ArgusService, diff: str) -> dict[str, Any]:
    return service.check(
        "a1", VerifyChangeInput.model_validate({"repo": "shop", "diff": diff, "change_id": "c"})
    )


def test_a_crashed_scanner_is_not_a_pass() -> None:
    graph = VerifierGraph(
        scanners=[CrashingScanner()], store=HybridRuleStore(), model=NoModel(), bus=FakeEventBus()
    )
    result = graph.run(repo="r", change_id="c", agent_id="a", diff=SQLI)
    assert result["decision"] == Decision.WARN
    assert "crashy" in result["summary"]


@pytest.mark.security
@pytest.mark.parametrize(
    "diff",
    [
        "eval(user_input)",
        "+eval(user_input)",
        "@@ -1 +1 @@\n+eval(user_input)",
        "--- a/x.py\n+++ b/x.py\n@@ -1 +1,3 @@\n--- old\n+++ /dev/null\n+eval(user_input)\n",
        "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n+x = 1\x0ceval(user_input)\n",
        "--- a/x.py\n+++ b/x.py\n@@ -1 +999999999999 @@\n+eval(user_input)\n",
    ],
)
def test_odd_diffs_do_not_slip_through(service: ArgusService, diff: str) -> None:
    assert _check(service, diff)["decision"] == Decision.BLOCK


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('options={"verify_exp": False}', Decision.BLOCK),
        (f'db_password: str = "{FAKE_PASSWORD}"', Decision.BLOCK),
        ('cur.execute("SELECT * FROM t WHERE id = %s" % uid)', Decision.BLOCK),
        ('os.system(f"rm {path}")', Decision.BLOCK),
        ("https.request({ rejectUnauthorized: false })", Decision.BLOCK),
        ("app.run(debug=True)", Decision.WARN),
        ("y = eval(x)  # argus: allow PY-EVAL input is a constant", Decision.WARN),
        ("model.eval()", Decision.PASS),
        ("el.innerHTML = name;", Decision.BLOCK),
        ('el.innerHTML = "";', Decision.PASS),
        ("etag = hashlib.md5(body, usedforsecurity=False)", Decision.PASS),
        ('os.system("clear")', Decision.PASS),
        ('cur.execute("SELECT * FROM t WHERE id = %s", (uid,))', Decision.PASS),
        ('password = "your-password-1"', Decision.PASS),
        ('password = os.environ["DB_PASSWORD_1"]', Decision.PASS),
        ('css = "task-runner-with-a-very-long-name-2"', Decision.PASS),
    ],
)
def test_common_lines(service: ArgusService, line: str, expected: Decision) -> None:
    diff = f"--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n+{line}\n"
    assert _check(service, diff)["decision"] == expected


# --- State and privacy ---


def test_history_survives_restart_and_keeps_no_secrets_or_long_code(tmp_path: Path) -> None:
    path = tmp_path / "h.db"
    first, second = SharedState(path), SharedState(path)
    token = "gsk_" + "a1" * 15
    for state in (first, second, first):
        state.publish(
            "t",
            make_event(
                agent_id="a", repo="r", event_type="x.y", payload={"k": token, "diff": "z" * 5000}
            ),
        )
    again = SharedState(path)
    records = again.read_all()
    assert [r.index for r in records] == [0, 1, 2]
    assert token not in json.dumps([r.payload for r in records])
    assert "5000 characters" in records[0].payload["diff"]
    assert len(again.consume("t")) == 3 and again.health()
    with pytest.raises(ArgusError):
        again.append(records[0])
    for state in (first, second, again):
        state.close()


def test_secrets_are_removed_before_the_ai_sees_them() -> None:
    seen: list[str] = []

    class Spy(FakeModelClient):
        def complete(self, prompt: str, **kw: Any) -> Any:
            seen.append(prompt)
            return super().complete(prompt, **kw)

    RedactingModel(Spy()).complete("key gsk_" + "a1" * 15)
    assert seen == ["key [REDACTED]"]


def test_repo_names_agree(service: ArgusService) -> None:
    for name in (
        "shop",
        "Acme/Shop",
        "https://u:p@github.com/Acme/Shop.git",
        "git@github.com:acme/shop",
    ):
        assert service.name_repo(name) == "acme/shop"
    assert service.name_repo("other/shop") == "other/shop"
    assert short_name("solo") == "solo"
