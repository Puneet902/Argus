"""Kafka topic definitions and idempotent topic creation script."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from contracts.events import ALL_TOPICS, Topic


@dataclass(frozen=True)
class TopicSpec:
    name: str
    partitions: int
    replication_factor: int
    retention_ms: int


DEFAULT_TOPIC_SPECS: tuple[TopicSpec, ...] = (
    TopicSpec(Topic.AGENT_EVENTS.value, partitions=6, replication_factor=1, retention_ms=7 * 86400_000),
    TopicSpec(Topic.AGENT_CLAIMS.value, partitions=6, replication_factor=1, retention_ms=2 * 86400_000),
    TopicSpec(Topic.AGENT_FINDINGS.value, partitions=6, replication_factor=1, retention_ms=30 * 86400_000),
    TopicSpec(Topic.AGENT_LESSONS.value, partitions=3, replication_factor=1, retention_ms=90 * 86400_000),
    TopicSpec(Topic.AUDIT_LOG.value, partitions=1, replication_factor=1, retention_ms=365 * 86400_000),
    TopicSpec(Topic.DEAD_LETTER.value, partitions=3, replication_factor=1, retention_ms=30 * 86400_000),
)


def ensure_topics(admin_client: Any, specs: tuple[TopicSpec, ...] = DEFAULT_TOPIC_SPECS) -> list[str]:
    """Idempotently create Argus Kafka topics if missing."""
    from confluent_kafka.admin import NewTopic  # type: ignore[attr-defined]

    existing = set(admin_client.list_topics(timeout=10).topics.keys())
    to_create = [
        NewTopic(
            s.name,
            num_partitions=s.partitions,
            replication_factor=s.replication_factor,
            config={"retention.ms": str(s.retention_ms)},
        )
        for s in specs
        if s.name not in existing
    ]
    if not to_create:
        return []
    futures = admin_client.create_topics(to_create)
    created: list[str] = []
    for name, future in futures.items():
        future.result(timeout=15)
        created.append(name)
    return created


def list_expected_topics() -> tuple[str, ...]:
    return ALL_TOPICS
