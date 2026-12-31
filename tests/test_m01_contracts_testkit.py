"""Milestone 1 tests: frozen contracts, schemas, Hypothesis fuzzing, fakes, migrations, stress."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from contracts import (
    ALL_TOPICS,
    TOOL_SCHEMAS,
    ArgusEvent,
    EmbeddingMismatchError,
    GetSecurityGuidanceInput,
    ProviderError,
    TamperDetectedError,
    Topic,
    export_tool_json_schemas,
    make_event,
    validate_event_dict,
)
from testkit import (
    FakeAuditStore,
    FakeEventBus,
    FakeModelClient,
    FakeStaticScanner,
    FakeVectorStore,
    deterministic_embed,
    sample_event,
    sample_rule,
)

ROOT = Path(__file__).resolve().parent.parent


def test_event_schema_valid_and_invalid() -> None:
    evt = sample_event()
    validated = validate_event_dict(evt.model_dump())
    assert validated.event_id == evt.event_id
    assert len(ALL_TOPICS) == 6

    bad_extra = evt.model_dump()
    bad_extra["unexpected"] = True
    with pytest.raises(ValidationError):
        validate_event_dict(bad_extra)

    bad_version = evt.model_dump()
    bad_version["schema_version"] = "99.0"
    with pytest.raises(ValidationError):
        validate_event_dict(bad_version)

    bad_missing = evt.model_dump()
    bad_missing.pop("agent_id")
    with pytest.raises(ValidationError):
        validate_event_dict(bad_missing)


def test_all_tool_schemas_export() -> None:
    exported = export_tool_json_schemas()
    assert len(TOOL_SCHEMAS) == 9
    assert set(exported.keys()) == {
        "get_security_guidance",
        "check_conflicts",
        "claim_work",
        "search_lessons",
        "verify_change",
        "report_outcome",
        "get_audit_trail",
        "optimize_context",
        "plan_project",
    }
    for name, spec in exported.items():
        assert "properties" in spec["input"], name
        assert "properties" in spec["output"], name


@given(
    task=st.text(min_size=3, max_size=200),
    repo=st.text(min_size=1, max_size=50),
    max_rules=st.integers(min_value=1, max_value=20),
)
@settings(max_examples=40)
def test_hypothesis_guidance_input(task: str, repo: str, max_rules: int) -> None:
    inp = GetSecurityGuidanceInput(task=task, repo=repo, max_rules=max_rules)
    assert 1 <= inp.max_rules <= 20


def test_sql_migrations_present_and_well_formed() -> None:
    up = (ROOT / "contracts" / "migrations" / "001_initial.sql").read_text(encoding="utf-8")
    down = (ROOT / "contracts" / "migrations" / "001_rollback.sql").read_text(encoding="utf-8")
    for table in ("rules", "lessons", "claims", "findings", "checkpoints", "audit_log"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in up
        assert f"DROP TABLE IF EXISTS {table}" in down


def test_fake_interfaces_contract() -> None:
    bus = FakeEventBus()
    evt = sample_event()
    assert bus.health() is True
    assert bus.publish(Topic.AGENT_EVENTS.value, evt) == evt.event_id
    # Idempotency check
    bus.publish(Topic.AGENT_EVENTS.value, evt)
    assert len(bus.consume(Topic.AGENT_EVENTS.value)) == 1

    store = FakeVectorStore(vector_dim=128)
    rule = sample_rule()
    vec = deterministic_embed(rule.title, dim=128)
    store.upsert(
        rule.id, rule.title, vec, {"area": rule.area.value, "embedding_model": "argus-hash-v1"}
    )
    hits = store.search("sql query", deterministic_embed("sql query", dim=128), top_k=3)
    assert hits and hits[0].doc_id == rule.id
    with pytest.raises(EmbeddingMismatchError):
        store.upsert("bad", "bad", [0.1, 0.2], {})

    model = FakeModelClient(canned_text="hello")
    assert model.complete("hi").content == "hello"
    model.mode = "timeout"
    with pytest.raises(ProviderError):
        model.complete("hi")

    scanner = FakeStaticScanner()
    assert scanner.scan("a.py", "x=1") == []

    astore = FakeAuditStore()
    with pytest.raises(TamperDetectedError):
        from contracts.domain import AuditRecord

        astore.append(
            AuditRecord(
                index=5,
                event_id="e1",
                timestamp=evt.timestamp,
                agent_id="a1",
                repo="r",
                event_type="t",
                prev_hash="0" * 64,
                record_hash="1" * 64,
            )
        )


@pytest.mark.stress
def test_stress_validate_10000_events() -> None:
    raw = make_event(
        agent_id="a1", repo="org/repo", event_type="tool.call", payload={"ok": True}
    ).model_dump()
    start = time.perf_counter()
    for _ in range(10_000):
        ArgusEvent.model_validate(raw)
    elapsed = time.perf_counter() - start
    assert elapsed < 10.0, f"Event validation too slow: {elapsed:.2f}s"
