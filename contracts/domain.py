"""Frozen domain models shared across Argus modules."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RiskArea(StrEnum):
    AUTH = "auth"
    INPUT = "input"
    SECRETS = "secrets"
    CRYPTO = "crypto"
    FILES = "files"
    DEPS = "dependencies"
    LOGGING = "logging"
    NETWORK = "network"
    DESERIALIZATION = "deserialization"
    CONFIG = "config"


class Decision(StrEnum):
    PASS = "pass"
    WARN = "warn"
    BLOCK = "block"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class OutcomeType(StrEnum):
    MERGED = "merged"
    REVERTED = "reverted"
    TEST_FAILED = "test_failed"
    SECURITY_FINDING = "security_finding"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False, frozen=False)


class SecurityRule(FrozenModel):
    """Curated, versioned secure coding rule."""

    id: str = Field(..., min_length=3, max_length=64)
    title: str = Field(..., min_length=5, max_length=200)
    version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    languages: list[str] = Field(..., min_length=1)
    frameworks: list[str] = Field(default_factory=lambda: ["generic"])
    area: RiskArea
    severity: Severity = Severity.HIGH
    rule: str = Field(..., min_length=10, max_length=2000)
    bad_example: str = Field(..., min_length=5, max_length=2000)
    good_example: str = Field(..., min_length=5, max_length=2000)
    source_url: str = Field(..., pattern=r"^https?://")
    tags: list[str] = Field(default_factory=list)
    cwe_id: str | None = Field(default=None, pattern=r"^CWE-\d+$")
    deleted: bool = False

    @field_validator("languages")
    @classmethod
    def normalize_languages(cls, value: list[str]) -> list[str]:
        return [item.strip().lower() for item in value if item.strip()]


class RuleCitation(FrozenModel):
    rule_id: str
    rule_version: str
    title: str
    area: RiskArea
    severity: Severity
    rule: str
    good_example: str
    source_url: str
    relevance_score: float = Field(ge=0.0, le=1.0)


class Lesson(FrozenModel):
    """A lesson extracted from an agent outcome."""

    id: str = Field(..., min_length=3, max_length=64)
    repo: str = Field(..., min_length=1, max_length=200)
    agent_id: str = Field(..., min_length=1, max_length=128)
    outcome: OutcomeType
    title: str = Field(..., min_length=5, max_length=200)
    summary: str = Field(..., min_length=10, max_length=2000)
    areas: list[RiskArea] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    verified: bool = False
    needs_human_review: bool = False
    flagged_poison: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_event_id: str = Field(..., min_length=1)


class Claim(FrozenModel):
    """Temporary claim that an agent is working on specific paths."""

    claim_id: str = Field(..., min_length=3, max_length=64)
    agent_id: str = Field(..., min_length=1, max_length=128)
    repo: str = Field(..., min_length=1, max_length=200)
    paths: list[str] = Field(..., min_length=1)
    reason: str = Field(..., min_length=3, max_length=500)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    released: bool = False


class ConflictWarning(FrozenModel):
    path: str
    conflicting_agent_id: str
    conflicting_claim_id: str
    level: str = Field(..., pattern=r"^(file|directory)$")
    reason: str
    expires_at: datetime


class StaticFinding(FrozenModel):
    """Normalized finding from a static scanner or quoting LLM judge."""

    tool: str = Field(..., min_length=1, max_length=64)
    rule_id: str = Field(..., min_length=1, max_length=128)
    file_path: str = Field(..., min_length=1, max_length=500)
    line_number: int = Field(..., ge=1)
    quoted_line: str = Field(..., min_length=1, max_length=1000)
    severity: Severity
    message: str = Field(..., min_length=3, max_length=1000)
    area: RiskArea = RiskArea.CONFIG
    source_url: str | None = None
    verified_quote: bool = True


class ParsedFileDiff(FrozenModel):
    path: str
    old_path: str | None = None
    status: str = Field(..., pattern=r"^(added|modified|deleted|renamed|binary)$")
    added_lines: dict[int, str] = Field(default_factory=dict)
    removed_lines: dict[int, str] = Field(default_factory=dict)
    functions: list[str] = Field(default_factory=list)


class ParsedDiff(FrozenModel):
    files: list[ParsedFileDiff] = Field(default_factory=list)
    total_added: int = 0
    total_removed: int = 0
    truncated: bool = False


class AuditRecord(FrozenModel):
    """Hash-chained immutable audit entry."""

    index: int = Field(..., ge=0)
    event_id: str = Field(..., min_length=1)
    timestamp: datetime
    agent_id: str = Field(..., min_length=1)
    repo: str = Field(..., min_length=1)
    event_type: str = Field(..., min_length=1)
    change_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = Field(..., min_length=64, max_length=64)
    record_hash: str = Field(..., min_length=64, max_length=64)


class UsageRecord(FrozenModel):
    model: str
    provider: str
    role: str
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    estimated_cost_usd: float = Field(ge=0.0)
    fallback_used: bool = False


class ModelResponse(FrozenModel):
    content: str
    usage: UsageRecord
    raw: dict[str, Any] = Field(default_factory=dict)


class SearchHit(FrozenModel):
    doc_id: str
    score: float
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)
