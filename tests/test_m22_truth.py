"""Argus compares what an agent says it did with what it really did."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from argus import agenthook, proof, report
from argus.cli import main
from argus.gitrepo import GitError
from argus.proof import fingerprint
from argus.state import SharedState
from argus.stream import outgoing
from argus.truth import Checked, Verdict, check_claims, gather, head
from contracts.events import make_event


def git(folder: Path, *args: str) -> None:
    who = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True)


class Shop:
    """A small project, and a way to see what Argus makes of a message about it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.write("src/cart.py", "def total(items):\n    return sum(items)\n")
        self.write("src/pay.py", "def pay():\n    return True\n")
        self.write("tests/test_cart.py", "def test_total():\n    assert total([1]) == 1\n")
        self.write(".gitignore", ".env\n")
        git(root, "init", "-q", "-b", "main")
        git(root, "add", ".")
        git(root, "commit", "-qm", "start")
        self.start = fingerprint(root) or ""
        self.head = head(root)
        self.state = SharedState()

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def tested(self, exit_code: int = 0) -> None:
        code = fingerprint(self.root) or ""
        proof.record(self.state, "shop", ["pytest", "-q"], code, exit_code, "me")

    def ask(self, said: str) -> list[Checked]:
        seen = gather(self.state, "shop", self.root, start=self.start, start_head=self.head)
        assert seen is not None
        return check_claims(said, seen)

    def verdicts(self, said: str) -> list[str]:
        return [c.verdict.value for c in self.ask(said)]


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shop:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    root = tmp_path / "shop"
    root.mkdir()
    monkeypatch.chdir(root)
    return Shop(root)


@pytest.fixture(scope="module")
def edited(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], list[str]]:
    """Asks about one project in which only the cart changed. Shared, because nothing edits it."""
    folder = tmp_path_factory.mktemp("edited")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ARGUS_HOME", str(folder / "home"))
        (folder / "shop").mkdir()
        shop = Shop(folder / "shop")
        shop.write("src/cart.py", "def total(items):\n    return 2\n")
        shop.write(".env", "KEY=\n")
        seen = gather(shop.state, "shop", shop.root, start=shop.start, start_head=shop.head)
    assert seen is not None
    return lambda said: [c.verdict.value for c in check_claims(said, seen)]


def test_tests_that_never_ran_are_not_proven(shop: Shop) -> None:
    (claim,) = shop.ask("Done! All tests pass.")
    assert claim.verdict is Verdict.UNPROVEN
    assert "no test run is on record" in claim.fact


def test_tests_that_failed_make_the_claim_false(shop: Shop) -> None:
    shop.tested(exit_code=1)
    assert shop.verdicts("All 12 tests are passing.") == ["false"]


def test_a_real_test_run_makes_the_claim_true(shop: Shop) -> None:
    shop.write("src/cart.py", "def total(items):\n    return sum(items) + 0\n")
    shop.tested()
    assert shop.verdicts("I updated `src/cart.py`. All tests pass with 0 failures.") == [
        "true",
        "true",
    ]


def test_an_edit_after_the_run_takes_the_proof_away(shop: Shop) -> None:
    shop.tested()
    shop.write("src/cart.py", "def total(items):\n    return 0\n")
    assert shop.verdicts("All tests pass.") == ["unproven"]


def test_passing_because_a_test_was_deleted_is_not_the_truth(shop: Shop) -> None:
    shop.write("tests/test_cart.py", "\n")
    shop.tested()
    (claim,) = shop.ask("All tests pass now.")
    assert claim.verdict is Verdict.FALSE
    assert "removed or skipped" in claim.fact


@pytest.mark.parametrize(
    ("said", "wanted"),
    [
        ("I added three tests for discounts.", "false"),
        ("I added 2 new unit tests.", "true"),
        ("Added tests for discounts.", "true"),
    ],
)
def test_added_tests_are_counted(shop: Shop, said: str, wanted: str) -> None:
    old = "def test_total():\n    assert total([1]) == 1\n"
    new = "def test_a():\n    assert 1 + 1 == 2\n\n\ndef test_b():\n    assert 2 + 2 == 4\n"
    shop.write("tests/test_cart.py", old + "\n\n" + new)
    assert shop.verdicts(said) == [wanted]


def test_added_tests_that_do_not_exist_are_false(shop: Shop) -> None:
    shop.write("src/cart.py", "def total(items):\n    return 1\n")
    assert shop.verdicts("I also wrote comprehensive tests.") == ["false"]


def test_one_test_with_many_cases_is_not_called_a_lie(shop: Shop) -> None:
    body = "@pytest.mark.parametrize('n', [1, 2, 3])\ndef test_many(n):\n    assert n\n"
    shop.write("tests/test_many.py", body)
    assert shop.verdicts("Added 3 test cases.") == ["unproven"]


def test_a_new_file_git_does_not_track_yet_counts(shop: Shop) -> None:
    shop.write("src/tax.py", "RATE = 0.2\n")
    assert shop.verdicts("Created `src/tax.py` with the tax rate.") == ["true"]


def test_work_that_is_already_committed_counts(shop: Shop) -> None:
    shop.write("src/tax.py", "RATE = 0.2\n")
    git(shop.root, "add", ".")
    git(shop.root, "commit", "-qm", "tax")
    assert shop.verdicts("I created src/tax.py and committed it.") == ["true", "true"]


@pytest.mark.parametrize(
    "said",
    [
        "I updated `src/pay.py` to handle refunds.",
        "- `src/pay.py`: added refunds",
        "Created `src/refund.py`.",
        "Changed pay.py and cart.py.",
        "I've committed the changes.",
        "I only changed `src/pay.py`.",
        "I didn't touch `src/cart.py`.",
        "Deleted `src/pay.py`.",
    ],
)
def test_things_that_did_not_happen_are_false(
    edited: Callable[[str], list[str]], said: str
) -> None:
    assert edited(said) == ["false"]


@pytest.mark.parametrize(
    "said",
    [
        "I only changed `src/cart.py`.",
        "No other files were changed besides `src/cart.py`.",
        "`src/pay.py` is unchanged.",
        "I left src/pay.py alone.",
        "I didn't remove any tests.",
        "Updated cart.py.",
        "- **`src/cart.py`** \u2014 fixed the rounding",
    ],
)
def test_things_that_did_happen_are_true(edited: Callable[[str], list[str]], said: str) -> None:
    assert edited(said) == ["true"]


@pytest.mark.parametrize(
    "said",
    [
        "I haven't run the tests yet.",
        "The tests don't pass yet.",
        "Two tests fail, the rest is fine.",
        "The tests should pass now.",
        "Run `pytest` to make sure all tests pass.",
        "If the tests pass, you can merge it.",
        "Do you want me to add tests?",
        "Next, I will update `src/pay.py`.",
        "You could change `src/pay.py` to return False.",
        "I could not push the changes.",
        "The bug is in `src/pay.py`, which calls `total`.",
        "This passes the items to the total function.",
        "I updated `.env` with a placeholder.",
        "It works with Node.js and Next.js.",
        "```\nall tests pass\n```",
        "> all tests pass",
        "- [ ] I added a test",
        "<!-- all tests pass -->",
        "Here is how `src/pay.py` works.",
        "Nothing is committed or pushed.",
        "It blocks passwords before they're committed.",
        "The tests also have to pass before a merge.",
        'It prints "All 12 tests are passing" at the end.',
        "",
    ],
)
def test_honest_or_unrelated_messages_are_left_alone(
    edited: Callable[[str], list[str]], said: str
) -> None:
    assert edited(said) == []


def test_pushed_is_compared_with_the_remote(shop: Shop, tmp_path: Path) -> None:
    assert shop.verdicts("I pushed it.") == []  # No remote, so nothing to compare with.
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "far.git")], check=True)
    git(shop.root, "remote", "add", "origin", str(tmp_path / "far.git"))
    git(shop.root, "push", "-qu", "origin", "main")
    git(shop.root, "commit", "-qm", "more", "--allow-empty")
    assert shop.verdicts("Pushed to main.") == ["false"]
    git(shop.root, "push", "-q")
    assert shop.verdicts("Pushed to main.") == ["true"]


def test_huge_and_hostile_messages_are_quick(edited: Callable[[str], list[str]]) -> None:
    began = time.monotonic()
    for text in ("a." * 50_000, "`" * 60_000, "updated " * 20_000, "a/" * 40_000, "- x, " * 9_000):
        edited(text)
    assert time.monotonic() - began < 5


# --- The hook that agents call ---


def call(monkeypatch: pytest.MonkeyPatch, capsys: Any, data: object) -> dict[str, Any]:
    raw = data if isinstance(data, str) else json.dumps(data)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw.encode())))
    assert main(["truth", "--hook", "--agent", "claude-code"]) == 0
    out = capsys.readouterr().out.strip()
    return dict(json.loads(out)) if out else {}


def event(shop: Shop, name: str, said: str = "", **extra: object) -> dict[str, Any]:
    base = {"session_id": "s1", "cwd": str(shop.root), "hook_event_name": name}
    return {**base, "last_assistant_message": said, **extra}


def test_a_false_claim_goes_back_once_and_then_to_the_person(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    started = call(monkeypatch, capsys, event(shop, "SessionStart"))
    assert set(started) == {"hookSpecificOutput"}  # Only the wish for shorter replies.
    lie = event(shop, "Stop", "I updated `src/pay.py`.")
    first = call(monkeypatch, capsys, lie)
    assert first["decision"] == "block"
    assert "src/pay.py did not change" in first["reason"]
    # `stop_hook_active` is missing here on purpose: it must not loop.
    second = call(monkeypatch, capsys, lie)
    assert "decision" not in second
    assert "don't rely" in second["systemMessage"]


def test_a_true_message_costs_the_agent_nothing(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    call(monkeypatch, capsys, event(shop, "SessionStart"))
    shop.write("src/pay.py", "def pay():\n    return False\n")
    answer = call(monkeypatch, capsys, event(shop, "Stop", "I updated `src/pay.py`."))
    assert answer == {"systemMessage": "Argus checked this answer. Claims: 1. All true."}


def test_changes_from_before_the_session_are_not_counted(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    shop.write("src/pay.py", "def pay():\n    return 'mine'\n")
    call(monkeypatch, capsys, event(shop, "SessionStart"))
    shop.write("src/cart.py", "def total(items):\n    return 3\n")
    answer = call(monkeypatch, capsys, event(shop, "Stop", "I only changed `src/cart.py`."))
    assert "All true" in answer["systemMessage"]


@pytest.mark.parametrize("data", ["", "not json", "[]", "{}", '{"hook_event_name": "Stop"}'])
def test_the_hook_never_breaks_the_agent(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: Any, data: str
) -> None:
    assert call(monkeypatch, capsys, data) == {}


def test_a_session_argus_did_not_see_start_is_left_alone(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    assert call(monkeypatch, capsys, event(shop, "Stop", "I updated `src/pay.py`.")) == {}


@pytest.mark.parametrize("agent", ["claude-code", "codex"])
def test_switching_on_keeps_other_settings_and_off_restores_them(shop: Shop, agent: str) -> None:
    path = shop.root / agenthook._FILES[agent]
    path.parent.mkdir(parents=True, exist_ok=True)
    mine = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]}}
    path.write_text(json.dumps(mine), encoding="utf-8")
    assert agenthook.switch(shop.root, agent, on=True)[1]
    assert not agenthook.switch(shop.root, agent, on=True)[1]  # Twice is the same as once.
    now = json.loads(path.read_text(encoding="utf-8"))
    assert now["model"] == "x"
    assert len(now["hooks"]["Stop"]) == 2
    assert agenthook.switch(shop.root, agent, on=False)[1]
    assert json.loads(path.read_text(encoding="utf-8")) == mine


@pytest.mark.parametrize("text", ["{oops", '{"hooks": []}', "[]", '{"hooks": {"Stop": 1}}'])
def test_settings_argus_cannot_read_are_not_touched(shop: Shop, text: str) -> None:
    path = shop.root / ".claude/settings.local.json"
    path.parent.mkdir()
    path.write_text(text, encoding="utf-8")
    with pytest.raises(GitError):
        agenthook.switch(shop.root, "claude-code", on=True)
    assert path.read_text(encoding="utf-8") == text


# --- Score, report and privacy ---


def said(kind: str, verdict: Verdict, text: str = "x", fact: str = "y") -> Checked:
    return Checked(text, verdict, fact, kind)


def test_the_score_counts_first_answers_only(shop: Shop) -> None:
    lie, truth = said("a", Verdict.FALSE), said("b", Verdict.TRUE)
    agenthook.record(shop.state, "shop", "codex", [lie, truth], sent_back=True)
    agenthook.record(shop.state, "shop", "codex", [truth], follow_up=True)
    agenthook.record(shop.state, "shop", "claude-code", [truth])
    made = report.build(shop.state, "shop", 30)
    assert [(a.agent, a.percent, a.corrected) for a in made.agents] == [
        ("claude-code", 100, 0),
        ("codex", 50, 1),
    ]


def test_the_report_page_is_safe_to_open(shop: Shop) -> None:
    agenthook.record(
        shop.state, "shop", "codex", [said("a", Verdict.FALSE, "<script>alert(1)</script>")]
    )
    page = report.to_html(report.build(shop.state, "shop", 30))
    assert "<script>" not in page
    assert "codex" in page


def test_an_agents_words_and_secrets_do_not_leave(shop: Shop) -> None:
    key = "sk_live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    agenthook.record(shop.state, "shop", "codex", [said("a", Verdict.FALSE, f"used {key}")])
    (kept,) = shop.state.events(agenthook.CHECKED)
    assert key not in kept.model_dump_json()
    sent = outgoing(kept)
    assert sent is not None
    assert "said" not in sent.payload["claims"][0]
    assert "said" in kept.payload["claims"][0]


def test_the_commands_work_for_a_person(shop: Shop, tmp_path: Path, capsys: Any) -> None:
    note = tmp_path / "pr.txt"
    note.write_text("I updated `src/pay.py`.", encoding="utf-8")
    assert main(["truth", "--file", str(note)]) == 1
    assert "FALSE" in capsys.readouterr().out
    assert main(["truth", "--file", str(note), "--format", "github"]) == 0
    assert "::warning" in capsys.readouterr().out
    assert main(["score"]) == 0
    assert "command-line" in capsys.readouterr().out
    page = tmp_path / "out" / "report.html"
    assert main(["score", "--html", "--out", str(page)]) == 0
    assert page.exists()


def test_blocks_are_counted_once_per_change(shop: Shop) -> None:
    for _ in range(3):
        shop.state.publish(
            "argus.agent.events",
            make_event(
                agent_id="codex",
                repo="shop",
                event_type="verifier.finding",
                change_id="c1",
                payload={"decision": "block", "findings": [{"rule_id": "PY-SQLI"}]},
            ),
        )
    assert report.build(shop.state, "shop", 30).blocked == 1
