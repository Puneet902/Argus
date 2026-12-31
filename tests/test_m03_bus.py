"""Milestone 3 tests: event bus, DLT, replay, and 50-producer concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from bus import BaseEventConsumer, LocalOrderedEventBus, list_expected_topics, replay_topic_range
from contracts import BusError, Topic, make_event
from testkit import sample_event


def test_bus_idempotency_and_failure_mode() -> None:
    bus = LocalOrderedEventBus(max_message_bytes=2000)
    evt = sample_event()
    bus.publish(Topic.AGENT_EVENTS.value, evt)
    bus.publish(Topic.AGENT_EVENTS.value, evt)
    assert len(bus.consume(Topic.AGENT_EVENTS.value)) == 1
    assert len(list_expected_topics()) == 6

    big = make_event(agent_id="a1", repo="r", event_type="big.event", payload={"blob": "x" * 3000})
    with pytest.raises(BusError):
        bus.publish(Topic.AGENT_EVENTS.value, big)

    bus.healthy = False
    with pytest.raises(BusError):
        bus.publish(Topic.AGENT_EVENTS.value, sample_event())


def test_consumer_retry_dlt_and_idempotent_replay() -> None:
    bus = LocalOrderedEventBus()
    good = make_event(agent_id="a1", repo="r", event_type="ok", payload={"n": 1})
    poison = make_event(agent_id="a1", repo="r", event_type="poison", payload={"n": 2})
    bus.publish(Topic.AGENT_EVENTS.value, good)
    bus.publish(Topic.AGENT_EVENTS.value, poison)

    seen: list[str] = []

    def handler(evt) -> None:
        if evt.event_type == "poison":
            raise RuntimeError("boom")
        seen.append(evt.event_id)

    consumer = BaseEventConsumer(
        bus, topic=Topic.AGENT_EVENTS.value, handler=handler, max_retries=1
    )
    assert consumer.drain() == 1
    assert consumer.dead_lettered == 1
    assert seen == [good.event_id]
    assert len(bus.consume(Topic.DEAD_LETTER.value)) == 1

    # Replay same range twice -> idempotent
    assert replay_topic_range(bus, Topic.AGENT_EVENTS.value, consumer) == 0
    assert seen == [good.event_id]


@pytest.mark.concurrency
def test_bus_50_concurrent_producers() -> None:
    bus = LocalOrderedEventBus()

    def produce(idx: int) -> str:
        evt = make_event(
            agent_id=f"agent-{idx}",
            repo="org/app",
            event_type="concurrent.test",
            file_path="shared/file.py",
            payload={"idx": idx},
        )
        return bus.publish(Topic.AGENT_EVENTS.value, evt)

    with ThreadPoolExecutor(max_workers=16) as pool:
        ids = list(pool.map(produce, range(50)))

    assert len(set(ids)) == 50
    consumed = bus.consume(Topic.AGENT_EVENTS.value, limit=100)
    assert len(consumed) == 50
