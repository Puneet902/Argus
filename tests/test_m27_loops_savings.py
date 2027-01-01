"""Milestone 27: an agent that goes in circles is stopped, and people see what they save."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from argus import agenthook, loops, savings, thrift
from argus.cli import main
from argus.state import SharedState
from contracts.events import make_event

Hook = Any


@pytest.fixture
def hook(repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Hook:
    monkeypatch.delenv("ARGUS_LOOPS", raising=False)

    def send(agent: str, data: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps({"cwd": str(repo), "session_id": "s", "conversationId": "s", **data})
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw.encode())))
        monkeypatch.setattr(sys, "argv", ["thrift", agent])
        assert thrift.main() == 0
        return dict(json.loads(capsys.readouterr().out))

    return send


def claude(hook: Hook, event: str, error: str = "", command: str = "npm start") -> dict[str, Any]:
    data: dict[str, Any] = {"hook_event_name": event, "tool_name": "Bash"}
    data["tool_input"] = {"command": command}
    if event == "PostToolUse":
        data["tool_response"] = {"stdout": "fine", "stderr": ""}
    answer = hook("claude-code", {**data, "error": error})
    return dict(answer.get("hookSpecificOutput", {}))


def test_the_third_same_failure_is_a_loop(hook: Hook, repo: Path) -> None:
    for i in range(2):
        assert claude(hook, "PreToolUse") == {}
        assert claude(hook, "PostToolUseFailure", f"Exit code 1\nport busy, took 0.{i}1s") == {}
    note = claude(hook, "PostToolUseFailure", "Exit code 1\nport busy, took 2.5s")
    assert "failed 3 times" in note["additionalContext"]

    refused = claude(hook, "PreToolUse")
    assert refused["permissionDecision"] == "deny"
    assert "no file has changed" in refused["permissionDecisionReason"]
    assert claude(hook, "PreToolUse") == {}  # Never twice in a row.
    claude(hook, "PostToolUseFailure", "Exit code 1\nport busy, took 1s")
    (repo / "app.py").write_text("print('fixed')\n", encoding="utf-8")
    assert claude(hook, "PreToolUse") == {}  # It changed something, so it may try.

    found = savings.build(SharedState(), "acme/shop")
    assert (found.caught, found.stopped) == (1, 1)
    assert found.loops == [("npm start", 3)]


def test_progress_and_success_are_not_a_loop(hook: Hook) -> None:
    for left in (9, 8, 7, 6):  # Fewer failures each time: it is getting somewhere.
        assert claude(hook, "PostToolUseFailure", f"Exit code 1\n{left} failed") == {}
    for _ in range(3):
        assert claude(hook, "PostToolUseFailure", "Exit code 1\nbusy") == {}
        assert claude(hook, "PostToolUseFailure", "Exit code 1\nbusy") == {}
        assert claude(hook, "PostToolUse") == {}
    for command in ("a", "b", "c", "d"):
        assert claude(hook, "PostToolUseFailure", "Exit code 1\nno", command) == {}


@pytest.mark.parametrize(
    "text", ["at {} 1798795789.14", "12:04:{}1 failed", "see 0x7f{}a", "in {}.2 seconds"]
)
def test_clocks_and_addresses_do_not_hide_a_loop(hook: Hook, text: str) -> None:
    text = text.replace("at {} 1798795789.14", "at 179879578{}.14")
    notes = [loops.failed("a", "s", ".", "x", text.format(i)) for i in range(3)]
    assert notes[:2] == [None, None] and notes[2]


def antigravity(hook: Hook, event: str, code: int = 1) -> dict[str, Any]:
    data: dict[str, Any] = {"hookEventName": event}
    data["toolCall"] = {"name": "run_command", "args": {"CommandLine": "npm start"}}
    if event == "PostToolUse":
        data["result"] = f"Command exited with code {code}.\n\nCommand output:\nport busy"
    return dict(hook("antigravity", data))


def test_antigravity_is_always_given_a_clear_answer(hook: Hook) -> None:
    for _ in range(2):
        assert antigravity(hook, "PreToolUse") == {"decision": "allow"}
        assert antigravity(hook, "PostToolUse") == {}
    told = antigravity(hook, "PostToolUse")["overwriteResult"]
    assert told.startswith("Command exited with code 1.") and "port busy" in told
    assert "failed 3 times" in told
    assert antigravity(hook, "PreToolUse")["decision"] == "deny"
    assert antigravity(hook, "PreToolUse") == {"decision": "allow"}
    assert antigravity(hook, "PostToolUse", code=0) == {}


def test_a_mistake_in_argus_never_blocks_a_command(
    hook: Hook, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr(loops, "refuse", broken)
    assert antigravity(hook, "PreToolUse") == {"decision": "allow"}
    assert claude(hook, "PreToolUse") == {}


def test_loops_can_be_switched_off(hook: Hook, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARGUS_LOOPS", "off")
    assert [claude(hook, "PostToolUseFailure", "Exit code 1\nx") for _ in range(4)] == [{}] * 4


def test_nothing_private_is_kept_on_disk(hook: Hook, tmp_path: Path) -> None:
    claude(hook, "PostToolUseFailure", "Exit code 1\nmy private output", "deploy private-name")
    kept = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "home/loops").iterdir())
    assert kept and "private" not in kept


def save(repo: str, tokens: int, before: int | None = None, session: str = "") -> None:
    payload: dict[str, Any] = {"kind": "output", "tokens": tokens, "session": session}
    if before:
        payload["before"] = before
    state = SharedState()
    event = make_event(agent_id="a", repo=repo, event_type="tokens.saved", payload=payload)
    state.publish("argus.tokens", event)
    state.close()


def test_savings_add_up_and_the_page_is_safe(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(repo)
    assert main(["saved"]) == 0
    assert "About 0 tokens" in capsys.readouterr().out
    save("acme/shop", 900, 1000)
    save("acme/shop", 100)  # From before Argus noted the full size.
    save("acme/<b>blog", 5000, 6000)
    assert main(["saved", "--price", "3"]) == 0
    out = capsys.readouterr().out
    assert "About 1,000 tokens saved in acme/shop" in out
    assert "from 1,000 to 100 tokens" in out and "$0.00" in out
    page = tmp_path / "out" / "page.html"
    assert main(["saved", "--all", "--out", str(page)]) == 0
    text = page.read_text(encoding="utf-8")
    assert "<h1>6,000</h1>" in text and "&lt;b&gt;blog" in text and "<b>blog" not in text
    assert "$total" not in text and "$body" not in text


@pytest.mark.parametrize("price", ["nan", "-1", "0", "free"])
def test_a_strange_price_is_turned_away(repo: Path, price: str) -> None:
    with pytest.raises(SystemExit):
        main(["saved", "--price", price])


def test_the_person_sees_what_a_session_saved(repo: Path) -> None:
    save("acme/shop", 700, 1000, "mine")
    save("acme/shop", 9000, 9900, "another")
    state = SharedState()
    add = agenthook._and_savings
    line = "Argus saved you about 700 tokens in this session."
    assert add({}, state, "acme/shop", "mine") == {"systemMessage": line}
    assert add({"systemMessage": "All true."}, state, "acme/shop", "mine") == {
        "systemMessage": f"All true. {line}"
    }
    block = {"decision": "block", "reason": "x"}
    assert add(block, state, "acme/shop", "mine") == block
    assert add({}, state, "acme/shop", "new") == {}
    state.close()


@pytest.mark.parametrize(
    ("agent", "before", "tokens", "counted"),
    [
        ("claude-code", 7_500, 6_483, (0, 0)),  # It would have been cut without Argus too.
        ("claude-code", 7_499, 6_483, (0, 0)),
        ("claude-code", 4_247, 2_598, (4_247, 2_598)),
        ("command-line", 464, 5, (464, 5)),
        ("command-line", 100_000, 99_000, (7_500, 6_500)),  # Nobody reads 100,000 anyway.
        ("command-line", 100_000, 50_000, (7_500, 0)),
        ("command-line", None, 50_000, (0, 7_500)),
    ],
)
def test_only_what_argus_really_saved_is_counted(
    agent: str, before: int | None, tokens: int, counted: tuple[int, int]
) -> None:
    from argus.report import build as report
    from argus.savings import build, credited

    payload = {"kind": "output", "tokens": tokens, "before": before}
    event = make_event(agent_id=agent, repo="a/b", event_type="tokens.saved", payload=payload)
    assert credited(event) == counted
    state = SharedState()
    state.publish("argus.tokens", event)
    assert build(state, "a/b").total == report(state, "a/b", 7).tokens == counted[1]
    state.close()
