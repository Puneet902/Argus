"""Milestone 5 tests: Agentic RAG GuidanceGraph, retry cap, checkpointing, concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from graphs import GuidanceGraph, heuristic_classify, heuristic_rewrite
from knowledge import HybridRuleStore, load_curated_rules
from testkit import FakeModelClient


def _build_graph(mode: str = "ok") -> GuidanceGraph:
    rules = load_curated_rules()
    store = HybridRuleStore()
    store.ingest_rules(rules)
    model = FakeModelClient(mode=mode)
    return GuidanceGraph(store=store, model=model, rules_by_id={r.id: r for r in rules})


def test_guidance_graph_returns_cited_rules() -> None:
    graph = _build_graph(mode="garbage")
    out = graph.run("Build a FastAPI endpoint that executes SQL queries for user login")
    assert out["language"] == "python"
    assert out["framework"] == "fastapi"
    assert len(out["rules"]) >= 1
    assert out["retries_used"] <= 2
    assert all(r.rule_id and r.rule_version and r.source_url for r in out["rules"])


def test_classifier_and_rewriter_bounds() -> None:
    cls = heuristic_classify("React component rendering user comment with innerHTML", None, None)
    assert cls.language == "typescript"
    queries = heuristic_rewrite("sql query password hash", cls.risk_areas, 0)
    assert 1 <= len(queries) <= 4


def test_guidance_retry_terminates_on_timeout_model() -> None:
    graph = _build_graph(mode="timeout")
    out = graph.run("zzzzqqqq", max_rules=3, thread_id="retry-term")
    assert out["retries_used"] <= 2


@pytest.mark.concurrency
def test_guidance_concurrent_runs() -> None:
    graph = _build_graph(mode="garbage")

    def run_one(i: int) -> int:
        res = graph.run(f"Python SQL query task {i}", thread_id=f"t-{i}")
        return len(res["rules"])

    with ThreadPoolExecutor(max_workers=8) as pool:
        counts = list(pool.map(run_one, range(20)))
    assert all(c >= 1 for c in counts)
