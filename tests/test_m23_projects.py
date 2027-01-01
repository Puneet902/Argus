"""Antigravity, shared scores, the benchmark, plans from an idea, and the whole-project audit."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from argus import agenthook, report
from argus.cli import main
from argus.launch import audit
from argus.quiet import condense
from argus.state import SharedState
from argus.truth import Checked, Verdict
from graphs import make_plan
from scanners import BuiltinPatternScanner, BuiltinSecretScanner


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    root = tmp_path / "shop"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    (root / "pay.py").write_text("def pay():\n    return True\n", encoding="utf-8")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], ["add", "-A"], [*who, "commit", "-qm", "start"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    monkeypatch.chdir(root)
    return root


# --- Antigravity ---


class Chat:
    """Sends what Antigravity 1.5 sends, recorded from a real session."""

    def __init__(self, root: Path, folder: Path) -> None:
        self.root, self.log = root, folder / "transcript_full.jsonl"

    def send(self, event: str, said: str | None = None, **extra: object) -> dict[str, Any]:
        steps: list[dict[str, object]] = [{"type": "USER_INPUT", "content": "I updated pay.py."}]
        steps.append({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "edit_file"}]})
        if said is not None:
            steps.append({"type": "PLANNER_RESPONSE", "content": said})
        self.log.write_text("\n".join(map(json.dumps, steps)), encoding="utf-8")
        data = {"hookEventName": event, "conversationId": "c1", "rootConversationId": "c1"}
        data |= {"cwd": str(self.root), "transcriptPath": str(self.log)}
        return agenthook.handle(json.dumps({**data, **extra}), "antigravity")


def test_antigravity_is_sent_back_once(project: Path, tmp_path: Path) -> None:
    chat = Chat(project, tmp_path)
    assert set(chat.send("SessionStart")) == {"injectSteps"}
    first = chat.send("Stop", "I updated pay.py.", fullyIdle=True, continuationActive=False)
    assert first["decision"] == "continue"
    assert "pay.py did not change" in first["reason"]
    assert chat.send("Stop", "I updated pay.py.", continuationActive=True) == {}


@pytest.mark.parametrize(
    "extra", [{"rootConversationId": "other"}, {"fullyIdle": False}, {"transcriptPath": "nope"}]
)
def test_antigravity_helpers_and_unfinished_work_are_left_alone(
    project: Path, tmp_path: Path, extra: dict[str, object]
) -> None:
    chat = Chat(project, tmp_path)
    chat.send("SessionStart")
    assert chat.send("Stop", "I updated pay.py.", **extra) == {}


def test_what_the_user_said_is_never_taken_for_the_agents_words(
    project: Path, tmp_path: Path
) -> None:
    chat = Chat(project, tmp_path)
    chat.send("SessionStart")
    assert chat.send("Stop") == {}


def test_antigravity_settings_keep_other_hooks(project: Path) -> None:
    path = project / ".agents/hooks.json"
    path.parent.mkdir()
    mine = {"lint": {"Stop": [{"command": "beep"}]}}
    path.write_text(json.dumps(mine), encoding="utf-8")
    assert agenthook.switch(project, "antigravity", on=True)[1]
    now = json.loads(path.read_text(encoding="utf-8"))
    assert now["lint"] == mine["lint"]
    assert set(now["argus"]) == {"SessionStart", "Stop", "PreToolUse", "PostToolUse"}
    assert agenthook.switch(project, "antigravity", on=False)[1]
    assert json.loads(path.read_text(encoding="utf-8")) == mine


# --- Scores from several people ---


def _score(tmp_path: Path, name: str, agent: str, true: int, false: int) -> Path:
    state = SharedState(tmp_path / f"{name}.db")
    claims = [Checked("secret words", Verdict.TRUE, "x", "a")] * true
    claims += [Checked("secret words", Verdict.FALSE, "private.py", "a")] * false
    agenthook.record(state, "private-project", agent, claims)
    agenthook.record(state, "other-project", agent, claims)
    agenthook.record(state, "private-project", "my-secret-agent", claims)
    made = report.build(state, None, 30)
    state.close()
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(report.share(made, name)), encoding="utf-8")
    return path


def test_a_shared_score_holds_only_numbers(tmp_path: Path) -> None:
    text = _score(tmp_path, "asha", "claude-code", 3, 1).read_text(encoding="utf-8")
    for private in ("secret", "private", "project"):
        assert private not in text
    counts = json.loads(text)["agents"]["claude-code"]
    assert (counts["answers"], counts["claims"], counts["false"]) == (2, 8, 2)


def test_scores_of_friends_add_up(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    files = [
        _score(tmp_path, "asha", "claude-code", 3, 1),
        _score(tmp_path, "ravi", "antigravity", 1, 1),
        _score(tmp_path, "mei", "claude-code", 4, 0),
    ]
    made = report.combine([*files, files[0]])  # The same file twice counts once.
    assert [(a.agent, a.claims, a.percent) for a in made.agents] == [
        ("claude-code", 16, 87),
        ("antigravity", 4, 50),
    ]
    assert "ravi" in report.to_html(made)
    assert main(["score", "--combine", *map(str, files)]) == 0
    assert "3 people" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text",
    [
        "{oops",
        "[]",
        '{"argus_score": 1}',
        '{"argus_score": 1, "days": 1, "agents": {"codex": {"claims": "9"}}}',
        '{"argus_score": 1, "days": -1, "agents": {}}',
    ],
)
def test_other_files_are_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "x.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(report.ShareError):
        report.combine([path])


def test_a_name_in_a_score_file_cannot_add_html(tmp_path: Path) -> None:
    path = _score(tmp_path, "asha", "codex", 1, 0)
    data = json.loads(path.read_text(encoding="utf-8")) | {"name": "<script>x</script>"}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "<script>" not in report.to_html(report.combine([path]))


# --- The benchmark ---


def test_the_benchmark_stays_at_least_this_good(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    run = Path(__file__).parent.parent / "benchmarks" / "run.py"
    subprocess.run([sys.executable, str(run), "--json", str(out)], check=True, capture_output=True)
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["messages"]["caught"] >= 53
    assert result["messages"]["false_alarms"] == 0
    assert result["code"]["caught"] >= 25
    assert result["code"]["false_alarms"] <= 1
    assert all(row["kept"] and row["after"] < 500 for row in result["tokens"])


def test_a_passing_test_with_fail_in_its_name_is_not_trouble() -> None:
    lines = [f"test_fail.py::test_error[{n}] PASSED [ {n % 100}%]" for n in range(400)]
    assert len(condense("\n".join(lines)).splitlines()) < 30
    assert "test_b FAILED" in condense("\n".join([*lines, "x.py::test_b FAILED", *lines]))


# --- Values that travel through a variable ---


def found(name: str, text: str) -> set[str]:
    return {f.rule_id for f in BuiltinPatternScanner().scan(name, text)}


def test_a_request_value_is_followed_through_a_variable() -> None:
    text = "def go(req):\n    dest = req.GET.get('next')\n    return redirect(dest)\n"
    assert "USER-REDIRECT" in found("a.py", text)
    checked = text.replace("    return", "    if not is_ok(dest):\n        return\n    return")
    assert found("a.py", checked) == set()
    other = "def a(req):\n    dest = req.GET.get('n')\n\ndef b(dest):\n    return redirect(dest)\n"
    assert found("a.py", other) == set()


@pytest.mark.parametrize(
    ("bad", "good", "rule"),
    [
        (
            "res.cookie('sid', t, { maxAge: 1 });",
            "res.cookie('sid', t, { httpOnly: true });",
            "OPEN-COOKIE",
        ),
        (
            "db.findOne({ email: req.body.email });",
            "db.findOne({ email: String(req.body.email) });",
            "NOSQL-USER",
        ),
        ("if (signature === given) {", "if (signature === null) {", "TIMING"),
        (
            "function createToken() {\n  return Math.random();\n}",
            "function roll() {\n  return Math.random();\n}",
            "WEAK-RANDOM",
        ),
        (
            "cors({ origin: true, credentials: true })",
            "cors({ origin: true, credentials: false })",
            "CORS-ANY",
        ),
    ],
)
def test_new_checks_tell_bad_from_good(bad: str, good: str, rule: str) -> None:
    assert rule in found("a.js", bad)
    assert rule not in found("a.js", good)


def test_a_secret_as_the_fallback_is_found() -> None:
    scan = BuiltinSecretScanner().scan
    assert scan("a.py", 'KEY = os.environ.get("SECRET_KEY", "dev-secret-key")')
    assert not scan("a.py", 'KEY = os.environ.get("SECRET_KEY", "")')


# --- From an idea to a plan ---


def test_a_plan_adds_what_nobody_mentioned() -> None:
    plan = make_plan("A website where my mom can sell her paintings")
    assert plan.assumed == ["Accounts"]
    assert any("price" in t for t in plan.tests)
    assert any("another user's data" in t for t in plan.tests)
    assert 1 <= len(plan.questions) <= 3


def test_a_small_tool_gets_a_small_plan() -> None:
    plan = make_plan("a command line tool that renames photos by date")
    assert plan.areas == []
    assert plan.launch == []


def test_the_plan_does_not_store_the_idea(project: Path) -> None:
    from argus.service import ArgusService
    from contracts.tools import PlanProjectInput, PlanProjectOutput

    service = ArgusService(ai=False)
    inp = PlanProjectInput(idea="A dating app for beekeepers", repo="shop")
    out = service.handlers()["plan_project"]("codex", inp, "e1")
    assert PlanProjectOutput.model_validate(out).tests
    (event,) = service.state.events("plan.made")
    assert "beekeepers" not in event.model_dump_json()


# --- The audit ---


def test_the_audit_reads_old_code_and_finds_what_is_missing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "old.py").write_text(
        "app = Flask(__name__)\nsubprocess.run(cmd, shell=True)\nlogin_user(u)\n", encoding="utf-8"
    )
    (project / ".env").write_text("A=1\n", encoding="utf-8")
    result = audit(project)
    assert [f.rule_id for f in result.serious] == ["PY-CMD"]
    text = " ".join(gap for _, gap in result.gaps)
    for part in (".env is in Git", "no tests", "how often a password", "Content-Security-Policy"):
        assert part in text
    assert main(["audit", "--idea", "an online shop"]) == 1
    assert "Argus can't check these" in capsys.readouterr().out


def test_a_clean_project_is_ready_and_ignored_files_are_counted(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "tests").mkdir()
    (project / "tests/test_cart.py").write_text("def test_a():\n    eval('1')\n", encoding="utf-8")
    (project / "bad.py").write_text("eval(x)\n", encoding="utf-8")
    assert main(["audit"]) == 1
    (project / ".argusignore").write_text("bad.py\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["audit"]) == 0
    assert "1 skipped by .argusignore" in capsys.readouterr().out
