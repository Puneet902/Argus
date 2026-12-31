"""Milestone 14: broken files, dead providers, hostile input and a whole team at once."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from argus import cli
from argus.gitrepo import staged_diff
from argus.models import RedactingModel, SharedBudget, build_model
from argus.server import TeamTokens, team_app
from argus.service import ArgusService
from argus.state import HistoryError, SharedState
from contracts.errors import ArgusError, BudgetExceededError, ContractValidationError, ProviderError
from contracts.events import make_event
from contracts.tools import (
    CheckConflictsInput,
    ClaimWorkInput,
    GetSecurityGuidanceInput,
    VerifyChangeInput,
)
from gateway.redaction import redact_secrets
from scanners import default_scanners
from testkit import FakeModelClient


@pytest.fixture
def service(repo: Path) -> Iterator[ArgusService]:
    svc = ArgusService(folder=repo)
    yield svc
    svc.state.close()


# --- Hostile input ---


@pytest.mark.security
@pytest.mark.parametrize(
    "line",
    [
        ".run(" * 20_000,
        "sk-" * 40_000,
        "subprocess.run(" * 8_000,
        "eval" + " " * 100_000,
        "password='" + "a" * 100_000,
        ".execute('" + "a" * 50_000,
        "signature" * 15_000,
        ".cookie('sid'" * 10_000,
        "a = req.body.x; if (a) " * 6_000,
        "process.env." + "KEY" * 30_000,
        ".findOne({ a: " * 10_000,
    ],
    ids=[
        "run",
        "sk",
        "subprocess",
        "eval",
        "password",
        "execute",
        "names",
        "cookie",
        "flow",
        "env",
        "find",
    ],
)
def test_one_huge_line_cannot_freeze_a_check(line: str) -> None:
    start = time.perf_counter()
    for scanner in default_scanners():
        scanner.scan("x.js", line)
    assert time.perf_counter() - start < 3


def test_huge_fake_key_cannot_freeze_redaction() -> None:
    start = time.perf_counter()
    redact_secrets("-----BEGIN PRIVATE KEY-----" * 10_000)
    assert time.perf_counter() - start < 5


@pytest.mark.security
def test_gitattributes_cannot_hide_code(repo: Path, git: Any) -> None:
    (repo / ".gitattributes").write_text("*.py -diff\n*.js binary\n", encoding="utf-8")
    (repo / "sub").mkdir()
    (repo / "sub" / "a b.py").write_text("eval(x)\n", encoding="utf-8")
    (repo / "é.js").write_text("eval(y)\n", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\x00\x01eval(z)\n")
    git(repo, "add", ".")
    diff, _ = staged_diff(repo)
    assert "+eval(x)" in diff
    assert "+eval(y)" in diff
    assert "eval(z)" not in diff


# --- Broken surroundings ---


def test_damaged_history_gives_a_clear_error(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = repo.parent / "home"
    home.mkdir()
    (home / "argus.db").write_bytes(b"this is not a database" * 300)
    with pytest.raises(HistoryError, match="move it"):
        SharedState()
    monkeypatch.chdir(repo)
    assert cli.main(["check", "--staged"]) == cli.FAILED
    err = capsys.readouterr().err
    assert "Cannot use the history file" in err
    assert "Traceback" not in err


def test_commands_outside_a_repository_say_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    for command in (["claims"], ["log"], ["lessons"], ["learn"], ["check"]):
        assert cli.main(command) == cli.FAILED
        assert "inside a Git repository" in capsys.readouterr().err


# --- The AI provider ---


class DownModel(FakeModelClient):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def complete_structured(self, *args: Any, **kw: Any) -> Any:
        self.calls += 1
        raise ProviderError("Provider is down, key gsk_" + "a1" * 15)


def test_dead_provider_is_tried_once_and_reported(repo: Path) -> None:
    down = DownModel()
    svc = ArgusService(folder=repo, model=RedactingModel(down))
    try:
        guidance = svc.handlers()["get_security_guidance"]
        task = GetSecurityGuidanceInput(task="Add a login form using SQL", repo="shop")
        assert guidance("a", task, "e")["rules"]
        result = svc.check("a", VerifyChangeInput(repo="shop", diff="x = 1", change_id="c"))
        assert down.calls == 1
        assert result["ai_reviewed"] is False
        assert "Provider is down" in result["summary"]
        assert "gsk_" not in result["summary"]
    finally:
        svc.state.close()


def test_asking_for_ai_that_cannot_run_is_not_a_clean_pass(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    assert cli.main(["check", "--ai"]) == cli.OK
    monkeypatch.setattr("sys.stdin", None)
    (repo / "d.diff").write_text("x = 1\n", encoding="utf-8")
    assert cli.main(["check", "--ai", "--file", "d.diff"]) == cli.OK
    out = capsys.readouterr().out
    assert "passed with warnings" in out
    assert "AI review is off" in out


def test_monthly_limit_counts_every_process(tmp_path: Path) -> None:
    one, two = SharedState(tmp_path / "a.db"), SharedState(tmp_path / "a.db")
    budget = SharedBudget(1.0, two)
    budget.check()
    for _ in range(2):
        one.publish(
            "t",
            make_event(
                agent_id="argus-llm",
                repo="argus",
                event_type="llm.usage",
                payload={"estimated_cost_usd": 0.6},
            ),
        )
    with pytest.raises(BudgetExceededError):
        budget.check()
    SharedBudget(0.0, two).check()  # 0 means no limit.
    one.close()
    two.close()


def test_monthly_limit_comes_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path))
    monkeypatch.setenv("ARGUS_AI", "on")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("ARGUS_MONTHLY_BUDGET_USD", "3.5")
    state = SharedState()
    model = build_model(state)
    assert isinstance(model, RedactingModel)
    assert model.inner.budget.limit_usd == 3.5  # type: ignore[attr-defined]
    monkeypatch.setenv("ARGUS_MONTHLY_BUDGET_USD", "lots")
    with pytest.raises(ContractValidationError):
        build_model(state)
    state.close()


# --- Long-running use ---


def test_guidance_does_not_pile_up_in_memory(service: ArgusService) -> None:
    guidance = service.handlers()["get_security_guidance"]
    for _ in range(3):
        guidance("a", GetSecurityGuidanceInput(task="hash a password", repo="shop"), "e")
    assert not service.guidance._checkpointer.storage


def test_a_person_can_free_files_after_a_crash(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    svc = ArgusService(folder=repo)
    held = svc.claim("crashed", ClaimWorkInput(repo="shop", paths=["a.py"], reason="work"))
    svc.state.close()
    monkeypatch.chdir(repo)
    assert cli.main(["claims"]) == cli.OK
    assert held["claim_id"] in capsys.readouterr().out
    assert cli.main(["claims", "--release", held["claim_id"]]) == cli.OK
    assert cli.main(["claims", "--release", held["claim_id"]]) == cli.FAILED
    capsys.readouterr()
    cli.main(["claims"])
    assert "Nobody" in capsys.readouterr().out


# --- A team ---


@pytest.fixture
def team(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, TeamTokens]]:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "server"))
    monkeypatch.setenv("ARGUS_AI", "off")
    svc = ArgusService(folder=tmp_path)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(team_app(svc, port=port), port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    yield f"http://127.0.0.1:{port}/mcp", TeamTokens(svc.state)
    server.should_exit = True
    thread.join(10)
    svc.state.close()


async def _claim(url: str, token: str, repo: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        streamablehttp_client(url, headers=headers) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        result = await session.call_tool(
            "claim_work", {"repo": repo, "paths": ["src/auth.py"], "reason": "login fix"}
        )
        assert not result.isError, result.content
        return json.loads(result.content[0].text)  # type: ignore[union-attr]


@pytest.mark.integration
async def test_team_members_see_each_other_over_the_network(
    team: tuple[str, TeamTokens],
) -> None:
    url, tokens = team
    asha, ben = tokens.add("asha"), tokens.add("ben")
    assert (await _claim(url, asha, "acme/shop"))["released"] is False
    refused = await _claim(url, ben, "shop")  # A short name still finds the same repo.
    assert refused["released"] is True
    assert refused["warnings"][0]["conflicting_agent_id"] == "asha"

    assert tokens.remove("ben") is True
    async with httpx.AsyncClient() as client:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Bearer {ben}"}):
            assert (await client.post(url, json=body, headers=headers)).status_code == 401


def test_team_tokens_are_stored_only_as_hashes(tmp_path: Path) -> None:
    state = SharedState(tmp_path / "t.db")
    tokens = TeamTokens(state)
    raw = tokens.add("asha")
    assert raw not in json.dumps([r.payload for r in state.read_all()])
    assert TeamTokens(state).verify_raw(raw) == "asha"
    with pytest.raises(ContractValidationError):
        tokens.add("asha")
    tokens.remove("asha")
    assert tokens.remove("asha") is False
    with pytest.raises(ArgusError):
        tokens.verify_raw(raw)
    assert tokens.verify_raw(tokens.add("asha")) == "asha"
    state.close()


def test_team_command_and_connect(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["team"]) == cli.OK
    assert cli.main(["team", "--add", "asha"]) == cli.OK
    assert cli.main(["team", "--remove", "nobody"]) == cli.FAILED
    capsys.readouterr()
    cli.main(["team"])
    assert "asha" in capsys.readouterr().out
    cli.main(["connect", "claude-code", "--url", "http://server:8300/mcp"])
    entry = json.loads(capsys.readouterr().out)["mcpServers"]["argus"]
    assert entry["headers"]["Authorization"] == "Bearer ${ARGUS_TOKEN}"
    cli.main(["connect", "vscode"])
    assert "servers" in json.loads(capsys.readouterr().out)


def test_own_claims_are_not_conflicts(service: ArgusService) -> None:
    service.claim("a1", ClaimWorkInput(repo="shop", paths=["a.py"], reason="work"))
    inp = CheckConflictsInput(repo="shop", paths=["a.py"])
    assert service.conflicts("a1", inp) == []
    assert len(service.conflicts("a2", inp)) == 1


def test_agents_that_start_at_the_same_moment_all_get_the_history(tmp_path: Path) -> None:
    for turn in range(15):
        path = tmp_path / f"{turn}.db"
        with ThreadPoolExecutor(8) as pool:
            states = list(pool.map(lambda _, path=path: SharedState(path), range(8)))
        for state in states:
            state.close()
