"""Milestone 6 tests: diff parser, static scanners, VerifierGraph, seeded vuln eval."""

from __future__ import annotations

import pytest

from contracts import Decision, Severity
from graphs import JudgeOutput, JudgeProposal, VerifierGraph
from knowledge import HybridRuleStore, load_curated_rules
from scanners import default_scanners, parse_unified_diff, quote_exists_in_diff
from testkit import SEEDED_VULN_CASES, FakeEventBus, FakeModelClient


def test_diff_parser_handles_variants() -> None:
    diff = (
        "diff --git a/old.py b/new.py\n"
        "rename from old.py\n"
        "rename to new.py\n"
        "--- a/old.py\n+++ b/new.py\n@@ -1,1 +1,2 @@ def foo():\n"
        "+def bar():\n"
        "+    return 1\n"
        "Binary files a/img.png and b/img.png differ\n"
    )
    parsed = parse_unified_diff(diff)
    assert len(parsed.files) >= 1
    assert parsed.total_added == 2
    assert quote_exists_in_diff("new.py", "def bar():", parsed) is True
    assert quote_exists_in_diff("new.py", "invented_line()", parsed) is False
    assert parse_unified_diff("").files == []


@pytest.mark.eval
def test_verifier_seeded_vulnerability_recall_and_precision() -> None:
    store = HybridRuleStore()
    store.ingest_rules(load_curated_rules())
    bus = FakeEventBus()
    model = FakeModelClient(mode="garbage")
    verifier = VerifierGraph(scanners=default_scanners(), store=store, model=model, bus=bus)

    tp = fn = fp = 0
    for case in SEEDED_VULN_CASES:
        vuln_res = verifier.run(
            repo="org/app",
            change_id=f"{case.case_id}-vuln",
            agent_id="a1",
            diff=case.vulnerable_diff,
        )
        if vuln_res["decision"] == Decision.BLOCK:
            tp += 1
        else:
            fn += 1

        safe_res = verifier.run(
            repo="org/app",
            change_id=f"{case.case_id}-safe",
            agent_id="a1",
            diff=case.safe_diff,
        )
        if safe_res["decision"] == Decision.BLOCK:
            fp += 1

    recall = tp / max(1, tp + fn)
    precision = tp / max(1, tp + fp)
    assert recall >= 0.85, f"Recall {recall:.2%} < 85%"
    assert precision >= 0.80, f"Precision {precision:.2%} < 80%"


def test_verifier_discards_hallucinated_quotes_and_supports_interrupt() -> None:
    store = HybridRuleStore()
    store.ingest_rules(load_curated_rules())
    bus = FakeEventBus()

    def fake_judge(_schema, _prompt):
        return JudgeOutput(
            findings=[
                JudgeProposal(
                    file_path="app/db.py",
                    line_number=2,
                    quoted_line="THIS LINE DOES NOT EXIST IN DIFF",
                    severity=Severity.CRITICAL,
                    message="Hallucinated finding",
                ),
                JudgeProposal(
                    file_path="app/db.py",
                    line_number=2,
                    quoted_line="eval(x)",
                    severity=Severity.HIGH,
                    message="Real finding",
                ),
            ]
        )

    model = FakeModelClient(canned_structured=fake_judge)
    verifier = VerifierGraph(scanners=[], store=store, model=model, bus=bus)
    res = verifier.run(
        repo="org/app",
        change_id="chg-quote",
        agent_id="a1",
        diff="--- a/app/db.py\n+++ b/app/db.py\n@@ -1,1 +1,2 @@\n+eval(x)\n",
        require_approval_on_block=True,
    )
    assert len(res["findings"]) == 1
    assert res["findings"][0].quoted_line == "eval(x)"
    assert res["decision"] == Decision.BLOCK
    assert res["awaiting_human_approval"] is True
