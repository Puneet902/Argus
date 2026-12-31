"""Idempotent, schema-validating EventBus implementations (local broker + Kafka)."""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from typing import Any

from contracts.errors import BusError
from contracts.events import ArgusEvent, Topic, validate_event_dict
from contracts.interfaces import EventBus


class KafkaEventBus(EventBus):
    """Kafka EventBus wrapper over `confluent_kafka` with schema validation and retries."""

    def __init__(
        self,
        bootstrap_servers: str,
        *,
        group_id: str = "argus-workers",
        max_retries: int = 3,
        max_message_bytes: int = 1_000_000,
        producer: Any | None = None,
        consumer: Any | None = None,
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.group_id = group_id
        self.max_retries = max_retries
        self.max_message_bytes = max_message_bytes
        self._producer = producer
        self._consumer = consumer

    def _get_producer(self) -> Any:
        if self._producer is None:
            from confluent_kafka import Producer

            self._producer = Producer(
                {
                    "bootstrap.servers": self.bootstrap_servers,
                    "enable.idempotence": True,
                    "acks": "all",
                    "retries": self.max_retries,
                }
            )
        return self._producer

    def _get_consumer(self, topic: str) -> Any:
        if self._consumer is None:
            from confluent_kafka import Consumer

            self._consumer = Consumer(
                {
                    "bootstrap.servers": self.bootstrap_servers,
                    "group.id": self.group_id,
                    "auto.offset.reset": "earliest",
                    "enable.auto.commit": False,
                }
            )
            self._consumer.subscribe([topic])
        return self._consumer

    def publish(self, topic: str, event: ArgusEvent) -> str:
        validated = validate_event_dict(event.model_dump())
        payload = json.dumps(validated.model_dump(mode="json")).encode("utf-8")
        if len(payload) > self.max_message_bytes:
            raise BusError(
                f"Event exceeds max message size ({len(payload)} > {self.max_message_bytes})"
            )
        key = validated.partition_key().encode("utf-8")
        producer = self._get_producer()

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                problems: list[Any] = []
                producer.produce(
                    topic=topic,
                    key=key,
                    value=payload,
                    on_delivery=lambda err, _msg, seen=problems: seen.append(err),
                )
                producer.flush(timeout=5)
                # `flush` does not raise: without a confirmation the event was not delivered.
                if not problems or problems[0] is not None:
                    raise BusError(str(problems[0]) if problems else "no confirmation from Kafka")
                return validated.event_id
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(0.05 * (2**attempt))
        raise BusError(f"Kafka publish failed on topic {topic}: {last_err}")

    def consume(self, topic: str, *, limit: int = 100) -> list[ArgusEvent]:
        consumer = self._get_consumer(topic)
        events: list[ArgusEvent] = []
        for _ in range(limit):
            msg = consumer.poll(timeout=0.5)
            if msg is None:
                break
            if msg.error():
                continue
            raw = json.loads(msg.value().decode("utf-8"))
            events.append(validate_event_dict(raw))
            consumer.commit(message=msg, asynchronous=False)
        return events

    def health(self) -> bool:
        try:
            producer = self._get_producer()
            metadata = producer.list_topics(timeout=2)
            return metadata is not None
        except Exception:
            return False


class LocalOrderedEventBus(EventBus):
    """Thread-safe, idempotent, ordered local EventBus passing the same contract as Kafka."""

    def __init__(self, *, max_message_bytes: int = 1_000_000) -> None:
        self._lock = threading.Lock()
        self._topics: dict[str, list[ArgusEvent]] = defaultdict(list)
        self._seen_ids: set[str] = set()
        self.max_message_bytes = max_message_bytes
        self.healthy = True

    def publish(self, topic: str, event: ArgusEvent) -> str:
        if not self.healthy:
            raise BusError("Event bus is unavailable")
        validated = validate_event_dict(event.model_dump())
        encoded = json.dumps(validated.model_dump(mode="json")).encode("utf-8")
        if len(encoded) > self.max_message_bytes:
            raise BusError(
                f"Event exceeds max message size ({len(encoded)} > {self.max_message_bytes})"
            )
        with self._lock:
            if validated.event_id not in self._seen_ids:
                self._topics[topic].append(validated)
                self._seen_ids.add(validated.event_id)
        return validated.event_id

    def consume(self, topic: str, *, limit: int = 100) -> list[ArgusEvent]:
        with self._lock:
            return list(self._topics.get(topic, [])[:limit])

    def read_range(self, topic: str, start: int = 0, end: int | None = None) -> list[ArgusEvent]:
        with self._lock:
            items = self._topics.get(topic, [])
            return list(items[start:end])

    def health(self) -> bool:
        return self.healthy


def send_to_dead_letter(bus: EventBus, source_topic: str, event: ArgusEvent, reason: str) -> str:
    """Publish a poison event to the dead-letter topic with failure metadata."""
    dlq_event = ArgusEvent(
        agent_id=event.agent_id,
        repo=event.repo,
        event_type="dead_letter",
        change_id=event.change_id,
        key=event.partition_key(),
        payload={
            "source_topic": source_topic,
            "original_event_id": event.event_id,
            "original_event_type": event.event_type,
            "reason": reason,
            "original_payload": event.payload,
        },
    )
    return bus.publish(Topic.DEAD_LETTER.value, dlq_event)
