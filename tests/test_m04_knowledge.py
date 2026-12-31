"""Milestone 4 tests: 120 curated rules, validator, ingestion, and hybrid search recall."""

from __future__ import annotations

import pytest

from contracts import ContractValidationError
from knowledge import HybridRuleStore, load_curated_rules, validate_rules
from testkit import deterministic_embed

LABELLED_QUESTIONS: list[tuple[str, str]] = [
    ("parameterized sql query injection", "INP-001"),
    ("subprocess shell=True command injection", "INP-002"),
    ("child_process exec command injection", "INP-003"),
    ("eval arbitrary code execution", "INP-004"),
    ("innerHTML xss untrusted string", "INP-005"),
    ("dangerouslySetInnerHTML sanitize html", "INP-006"),
    ("prototype pollution Object.assign merge", "INP-010"),
    ("template injection jinja render_template_string", "INP-009"),
    ("hardcoded aws access key AKIA", "SEC-001"),
    ("hardcoded github token source code", "SEC-002"),
    ("commit private key PEM block", "SEC-003"),
    ("store hashed api tokens sha256", "SEC-006"),
    ("md5 hash passwords collision", "CRY-001"),
    ("sha1 weak hash signature", "CRY-002"),
    ("csprng random token secrets", "CRY-003"),
    ("aes gcm authenticated encryption ecb", "CRY-004"),
    ("rsa 1024 key size ed25519", "CRY-006"),
    ("path traversal dotdot join", "FIL-001"),
    ("zip slip archive extractall", "FIL-002"),
    ("file upload mime content extension", "FIL-003"),
    ("tempfile predictable tmp path", "FIL-005"),
    ("pin dependency lockfile versions", "DEP-001"),
    ("pip-audit npm audit ci cve", "DEP-002"),
    ("curl pipe bash install script", "DEP-003"),
    ("typosquatting package name", "DEP-004"),
    ("never log passwords tokens keys", "LOG-001"),
    ("crlf log injection structured json", "LOG-002"),
    ("stack trace leak client error", "LOG-003"),
    ("hash chain tamper evident audit log", "LOG-005"),
    ("disable tls verify=False certificate", "NET-001"),
    ("ssrf metadata 169.254.169.254 allowlist", "NET-002"),
    ("cors wildcard allow_origins credentials", "NET-004"),
    ("pickle loads untrusted deserialization", "DES-001"),
    ("yaml.load safe_load", "DES-002"),
    ("xml external entities xxe defusedxml", "DES-004"),
    ("jwt none algorithm verify_signature", "AUTH-004"),
    ("httponly secure samesite cookie", "AUTH-006"),
    ("oauth state parameter csrf", "AUTH-009"),
    ("argon2 bcrypt password hash", "AUTH-011"),
    ("delimit untrusted_data prompt injection", "CFG-002"),
]


def test_curated_rules_count_and_validation() -> None:
    rules = load_curated_rules()
    assert len(rules) >= 120
    validated = validate_rules(rules)
    assert len(validated) == len(rules)

    # Duplicate ID rejected
    with pytest.raises(ContractValidationError):
        validate_rules([rules[0], rules[0]])


def test_idempotent_ingestion_and_delete() -> None:
    rules = load_curated_rules()
    store = HybridRuleStore()
    assert store.ingest_rules(rules) == len(rules)
    assert store.ingest_rules(rules) == len(rules)
    store.delete("INP-001")
    assert store.get_rule("INP-001") is None


@pytest.mark.eval
def test_hybrid_search_top3_recall_over_90_percent() -> None:
    store = HybridRuleStore()
    store.ingest_rules(load_curated_rules())
    hits_in_top3 = 0
    for query, expected_id in LABELLED_QUESTIONS:
        results = store.search_rules(query, top_k=3)
        ids = [r.id for r, _s in results]
        if expected_id in ids:
            hits_in_top3 += 1
    recall = hits_in_top3 / len(LABELLED_QUESTIONS)
    assert recall >= 0.90, f"Top-3 recall {recall:.2%} below 90% threshold"


def test_search_worst_cases() -> None:
    store = HybridRuleStore()
    store.ingest_rules(load_curated_rules())
    assert store.search("", deterministic_embed(""), top_k=3) is not None
    assert store.search("zqxjvk" * 20, deterministic_embed("zqxjvk"), top_k=3) is not None
