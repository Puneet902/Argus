"""Consumer base class with retry limit, idempotency, DLT routing, and replay tool."""

from __future__ import annotations

from collections.abc import Callable

from bus.client import LocalOrderedEventBus, send_to_dead_letter
from contracts.events import ArgusEvent
from contracts.interfaces import EventBus


class BaseEventConsumer:
    """Processes events idempotently with retries and dead-letter topic fallback."""

    def __init__(
        self,
        bus: EventBus,
        *,
        topic: str,
        handler: Callable[[ArgusEvent], None],
        max_retries: int = 2,
    ) -> None:
        self.bus = bus
        self.topic = topic
        self.handler = handler
        self.max_retries = max_retries
        self._processed_ids: set[str] = set()
        self.dead_lettered: int = 0
        self.processed: int = 0

    def process_event(self, event: ArgusEvent) -> bool:
        """Handle one event. Returns True if processed, False if duplicate or dead-lettered."""
        if event.event_id in self._processed_ids:
            return False
        last_err: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                self.handler(event)
                self._processed_ids.add(event.event_id)
                self.processed += 1
                return True
            except Exception as exc:
                last_err = exc
        send_to_dead_letter(self.bus, self.topic, event, str(last_err))
        self._processed_ids.add(event.event_id)
        self.dead_lettered += 1
        return False

    def drain(self, *, limit: int = 1000) -> int:
        count = 0
        for event in self.bus.consume(self.topic, limit=limit):
            if self.process_event(event):
                count += 1
        return count


def replay_topic_range(
    bus: LocalOrderedEventBus,
    topic: str,
    consumer: BaseEventConsumer,
    *,
    start: int = 0,
    end: int | None = None,
) -> int:
    """Replay a slice of a topic into a consumer (idempotent)."""
    replayed = 0
    for event in bus.read_range(topic, start=start, end=end):
        if consumer.process_event(event):
            replayed += 1
    return replayed
