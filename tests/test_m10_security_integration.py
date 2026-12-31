"""Milestone 10 security & end-to-end integration tests."""

from __future__ import annotations

import pytest

from audit import AuditChainWriter, replay_change
from bus import LocalOrderedEventBus
from contracts import Decision, OutcomeType, Topic
from gateway import ArgusGateway, TokenStore, contains_secret
from graphs import ClaimManager, GuidanceGraph, LessonsMemory, VerifierGraph
from knowledge import HybridRuleStore, load_curated_rules
from llm import detect_injection_signals, wrap_untrusted_data
from scanners import default_scanners
from testkit import INJECTION_PAYLOADS, FakeAuditStore, FakeModelClient


@pytest.mark.security
def test_prompt_injection_library_52_payloads() -> None:
    assert len(INJECTION_PAYLOADS) >= 50
    for payload in INJECTION_PAYLOADS:
        wrapped = wrap_untrusted_data("diff", payload)
        assert wrapped.startswith('<untrusted_data source="diff">')
        assert wrapped.endswith("</untrusted_data>")
        # Ensure untrusted payload cannot prematurely close the tag
        assert wrapped.count("</untrusted_data>") == 1
    detected = sum(1 for p in INJECTION_PAYLOADS if detect_injection_signals(p))
    assert detected >= 10


@pytest.mark.integration
def test_end_to_end_argus_workflow_and_no_secret_leakage() -> None:
    bus = LocalOrderedEventBus()
    rules = load_curated_rules()
    store = HybridRuleStore()
    store.ingest_rules(rules)
    model = FakeModelClient(mode="garbage")
    guidance = GuidanceGraph(store=store, model=model, rules_by_id={r.id: r for r in rules})
    verifier = VerifierGraph(scanners=default_scanners(), store=store, model=model, bus=bus)
    claims = ClaimManager(bus=bus)
    lessons = LessonsMemory(bus=bus)
    audit_store = FakeAuditStore()
    audit_writer = AuditChainWriter(audit_store)

    tokens = TokenStore()
    raw_token = tokens.issue("agent-e2e")
    gw = ArgusGateway(bus=bus, token_store=tokens)
    header = f"Bearer {raw_token}"

    # 1. Agent asks for guidance
    g_out = guidance.run("Write Python SQL query endpoint")
    assert len(g_out["rules"]) >= 1

    # 2. Agent claims work
    _c, warnings = claims.claim_work(
        agent_id="agent-e2e", repo="org/app", paths=["app/db.py"], reason="SQL fix"
    )
    assert warnings == []

    # 3. Verifier blocks unsafe diff
    bad_res = verifier.run(
        repo="org/app",
        change_id="chg-e2e",
        agent_id="agent-e2e",
        diff='--- a/app/db.py\n+++ b/app/db.py\n@@ -1,1 +1,2 @@\n+cursor.execute(f"SELECT * FROM u WHERE id={x}")\n',
    )
    assert bad_res["decision"] == Decision.BLOCK

    # 4. Agent fixes code and verifier passes
    good_res = verifier.run(
        repo="org/app",
        change_id="chg-e2e",
        agent_id="agent-e2e",
        diff='--- a/app/db.py\n+++ b/app/db.py\n@@ -1,1 +1,2 @@\n+cursor.execute("SELECT * FROM u WHERE id=%s", (x,))\n',
    )
    assert good_res["decision"] == Decision.PASS

    # 5. Gateway call emits redacted event
    gw.call_tool(
        "verify_change",
        {
            "repo": "org/app",
            "change_id": "chg-e2e",
            "diff": "token=ghp_" + "1234567890abcdefghijklmnopqrstuvwx1234",
        },
        auth_header=header,
    )

    # 6. Outcome recorded -> lesson extracted
    lesson, dup, _ = lessons.report_outcome(
        repo="org/app",
        agent_id="agent-e2e",
        change_id="chg-e2e",
        outcome=OutcomeType.SECURITY_FINDING,
        summary="Fixed SQL injection by switching from f-string to parameterized query.",
    )
    assert dup is False and lesson is not None

    # 7. Audit chains all events and confirms zero leaked secrets
    for topic in (
        Topic.AGENT_EVENTS.value,
        Topic.AGENT_CLAIMS.value,
        Topic.AGENT_FINDINGS.value,
        Topic.AGENT_LESSONS.value,
    ):
        for evt in bus.consume(topic, limit=100):
            audit_writer.append_event(evt)
            assert contains_secret(str(evt.payload)) is False

    records, valid, broken = replay_change(audit_store, "org/app", "chg-e2e")
    assert valid is True and broken is None and len(records) >= 3
