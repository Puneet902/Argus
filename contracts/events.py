"""Frozen Kafka event schemas for Argus."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

CURRENT_SCHEMA_VERSION = "1.0"
SUPPORTED_SCHEMA_VERSIONS = frozenset({"1.0"})


class Topic(StrEnum):
    AGENT_EVENTS = "argus.agent.events"
    AGENT_CLAIMS = "argus.agent.claims"
    AGENT_FINDINGS = "argus.agent.findings"
    AGENT_LESSONS = "argus.agent.lessons"
    AUDIT_LOG = "argus.audit.log"
    DEAD_LETTER = "argus.dead_letter"


ALL_TOPICS: tuple[str, ...] = tuple(t.value for t in Topic)


class ArgusEvent(BaseModel):
    """Canonical envelope for every event flowing through Argus."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: f"evt_{uuid4().hex}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    agent_id: str = Field(..., min_length=1, max_length=128)
    repo: str = Field(..., min_length=1, max_length=200)
    event_type: str = Field(..., min_length=2, max_length=100)
    schema_version: str = Field(default=CURRENT_SCHEMA_VERSION)
    change_id: str | None = Field(default=None, max_length=128)
    key: str | None = Field(default=None, max_length=512)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schema_version")
    @classmethod
    def check_schema_version(cls, value: str) -> str:
        if value not in SUPPORTED_SCHEMA_VERSIONS:
            raise ValueError(f"Unsupported schema version: {value}")
        return value

    def partition_key(self) -> str:
        if self.key:
            return self.key
        return f"{self.repo}:{self.change_id or self.agent_id}"


def make_event(
    *,
    agent_id: str,
    repo: str,
    event_type: str,
    payload: dict[str, Any],
    change_id: str | None = None,
    file_path: str | None = None,
) -> ArgusEvent:
    key = f"{repo}:{file_path}" if file_path else None
    return ArgusEvent(
        agent_id=agent_id,
        repo=repo,
        event_type=event_type,
        change_id=change_id,
        key=key,
        payload=payload,
    )


def validate_event_dict(data: dict[str, Any]) -> ArgusEvent:
    """Strictly validate an incoming raw event dictionary."""
    return ArgusEvent.model_validate(data)
