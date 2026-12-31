"""Kafka topic definitions and idempotent topic creation script."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from contracts.events import ALL_TOPICS, Topic


# A replication factor of -1 means the default of the Kafka server. Cloud services insist on 3.
@dataclass(frozen=True)
class TopicSpec:
    name: str
    partitions: int
    replication_factor: int
    retention_ms: int


DEFAULT_TOPIC_SPECS: tuple[TopicSpec, ...] = (
    TopicSpec(
        Topic.AGENT_EVENTS.value, partitions=6, replication_factor=-1, retention_ms=7 * 86400_000
    ),
    TopicSpec(
        Topic.AGENT_CLAIMS.value, partitions=6, replication_factor=-1, retention_ms=2 * 86400_000
    ),
    TopicSpec(
        Topic.AGENT_FINDINGS.value, partitions=6, replication_factor=-1, retention_ms=30 * 86400_000
    ),
    TopicSpec(
        Topic.AGENT_LESSONS.value, partitions=3, replication_factor=-1, retention_ms=90 * 86400_000
    ),
    TopicSpec(
        Topic.AUDIT_LOG.value, partitions=1, replication_factor=-1, retention_ms=365 * 86400_000
    ),
    TopicSpec(
        Topic.DEAD_LETTER.value, partitions=3, replication_factor=-1, retention_ms=30 * 86400_000
    ),
)


def ensure_topics(
    admin_client: Any, specs: tuple[TopicSpec, ...] = DEFAULT_TOPIC_SPECS, *, timeout: float = 15
) -> list[str]:
    """Idempotently create Argus Kafka topics if missing."""
    from confluent_kafka import KafkaError, KafkaException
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
        try:
            future.result(timeout=timeout)
        except KafkaException as exc:
            if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise
            continue  # Another Argus made it a moment ago.
        created.append(name)
    return created


def list_expected_topics() -> tuple[str, ...]:
    return ALL_TOPICS
