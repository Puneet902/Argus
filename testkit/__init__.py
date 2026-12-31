"""Argus shared testkit package: fakes, fixtures, deterministic embeddings, injection vectors."""

from testkit.embeddings import cosine_similarity, deterministic_embed, tokenize
from testkit.fakes import (
    FakeAuditStore,
    FakeEventBus,
    FakeModelClient,
    FakeStaticScanner,
    FakeVectorStore,
)
from testkit.fixtures import SEEDED_VULN_CASES, SeededVulnCase, sample_event, sample_rule
from testkit.injection_library import INJECTION_PAYLOADS

__all__ = [
    "FakeAuditStore",
    "FakeEventBus",
    "FakeModelClient",
    "FakeStaticScanner",
    "FakeVectorStore",
    "INJECTION_PAYLOADS",
    "SEEDED_VULN_CASES",
    "SeededVulnCase",
    "cosine_similarity",
    "deterministic_embed",
    "sample_event",
    "sample_rule",
    "tokenize",
]
