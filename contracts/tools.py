"""Frozen input and output schemas for every Argus MCP tools."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contracts.domain import (
    AuditRecord,
    ConflictWarning,
    Decision,
    Lesson,
    OutcomeType,
    RiskArea,
    RuleCitation,
    StaticFinding,
)


class ToolSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


# 1. get_security_guidance
class GetSecurityGuidanceInput(ToolSchema):
    task: str = Field(..., min_length=3, max_length=4000)
    repo: str = Field(..., min_length=1, max_length=200)
    language: str | None = Field(default=None, max_length=40)
    framework: str | None = Field(default=None, max_length=60)
    max_rules: int = Field(default=6, ge=1, le=20)


class GetSecurityGuidanceOutput(ToolSchema):
    language: str
    framework: str
    risk_areas: list[RiskArea]
    rules: list[RuleCitation]
    retries_used: int = Field(ge=0, le=2)
    summary: str
    event_id: str


# 2. check_conflicts
class CheckConflictsInput(ToolSchema):
    repo: str = Field(..., min_length=1, max_length=200)
    paths: list[str] = Field(..., min_length=1, max_length=100)
    exclude_agent_id: str | None = Field(default=None, max_length=128)

    @field_validator("paths")
    @classmethod
    def check_non_empty_paths(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise ValueError("At least one non-empty path is required.")
        return cleaned


class CheckConflictsOutput(ToolSchema):
    has_conflicts: bool
    warnings: list[ConflictWarning]
    event_id: str


# 3. claim_work
class ClaimWorkInput(ToolSchema):
    repo: str = Field(..., min_length=1, max_length=200)
    paths: list[str] = Field(..., min_length=1, max_length=100)
    reason: str = Field(..., min_length=3, max_length=500)
    ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    release: bool = False
    claim_id: str | None = Field(default=None, max_length=64)


class ClaimWorkOutput(ToolSchema):
    claim_id: str
    repo: str
    paths: list[str]
    expires_at: datetime
    released: bool
    warnings: list[ConflictWarning]
    event_id: str


# 4. search_lessons
class SearchLessonsInput(ToolSchema):
    query: str = Field(..., min_length=2, max_length=2000)
    repo: str | None = Field(default=None, max_length=200)
    areas: list[RiskArea] = Field(default_factory=list)
    limit: int = Field(default=5, ge=1, le=20)
    include_unverified: bool = False


class SearchLessonsOutput(ToolSchema):
    lessons: list[Lesson]
    event_id: str


# 5. verify_change
class VerifyChangeInput(ToolSchema):
    repo: str = Field(..., min_length=1, max_length=200)
    diff: str = Field(default="", max_length=2_000_000)
    change_id: str = Field(..., min_length=1, max_length=128)
    context: str | None = Field(default=None, max_length=2000)
    require_approval_on_block: bool = False


class VerifyChangeOutput(ToolSchema):
    change_id: str
    decision: Decision
    findings: list[StaticFinding]
    rules_checked: list[str]
    awaiting_human_approval: bool = False
    summary: str
    event_id: str


# 6. report_outcome
class ReportOutcomeInput(ToolSchema):
    repo: str = Field(..., min_length=1, max_length=200)
    change_id: str = Field(..., min_length=1, max_length=128)
    outcome: OutcomeType
    summary: str = Field(..., min_length=5, max_length=4000)
    paths: list[str] = Field(default_factory=list, max_length=100)
    areas: list[RiskArea] = Field(default_factory=list)
    diff_excerpt: str | None = Field(default=None, max_length=50_000)


class ReportOutcomeOutput(ToolSchema):
    recorded: bool
    duplicate: bool = False
    lesson_id: str | None = None
    needs_human_review: bool = False
    event_id: str


# 7. get_audit_trail
class GetAuditTrailInput(ToolSchema):
    repo: str = Field(..., min_length=1, max_length=200)
    change_id: str = Field(..., min_length=1, max_length=128)
    verify_chain: bool = True


class GetAuditTrailOutput(ToolSchema):
    repo: str
    change_id: str
    records: list[AuditRecord]
    chain_valid: bool
    broken_index: int | None = None
    event_id: str


# 8. optimize_context
class OptimizeContextInput(ToolSchema):
    repo: str = Field(default="local", min_length=1, max_length=200)
    text: str = Field(..., max_length=500_000)
    mode: str = Field(default="concise", pattern=r"^(standard|concise|caveman)$")
    preserve_code: bool = True


class OptimizeContextOutput(ToolSchema):
    mode: str
    compressed_text: str
    system_directive: str
    original_tokens: int = Field(ge=0)
    compressed_tokens: int = Field(ge=0)
    saved_tokens: int = Field(ge=0)
    savings_pct: float = Field(ge=0.0, le=100.0)
    event_id: str


# 9. plan_project
class PlanProjectInput(ToolSchema):
    idea: str = Field(..., min_length=3, max_length=4000)
    repo: str = Field(..., min_length=1, max_length=200)


class PlanProjectOutput(ToolSchema):
    questions: list[str]
    build: list[str]
    tests: list[str]
    before_launch: list[str]
    summary: str
    event_id: str


TOOL_SCHEMAS: dict[str, tuple[type[ToolSchema], type[ToolSchema]]] = {
    "get_security_guidance": (GetSecurityGuidanceInput, GetSecurityGuidanceOutput),
    "check_conflicts": (CheckConflictsInput, CheckConflictsOutput),
    "claim_work": (ClaimWorkInput, ClaimWorkOutput),
    "search_lessons": (SearchLessonsInput, SearchLessonsOutput),
    "verify_change": (VerifyChangeInput, VerifyChangeOutput),
    "report_outcome": (ReportOutcomeInput, ReportOutcomeOutput),
    "get_audit_trail": (GetAuditTrailInput, GetAuditTrailOutput),
    "optimize_context": (OptimizeContextInput, OptimizeContextOutput),
    "plan_project": (PlanProjectInput, PlanProjectOutput),
}


def export_tool_json_schemas() -> dict[str, dict[str, Any]]:
    """Return MCP-compatible JSON schemas for every tool."""
    return {
        name: {
            "input": inp.model_json_schema(),
            "output": out.model_json_schema(),
        }
        for name, (inp, out) in TOOL_SCHEMAS.items()
    }
