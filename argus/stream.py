"""Optional live stream of the history to Kafka, and `argus watch` to follow it.

SQLite stays the source of truth. A background thread copies new entries to Kafka, so a slow or
missing broker never holds up an agent. The position is saved only after Kafka confirms, so
nothing is lost. After a crash an event can arrive twice: `event_id` tells you when.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

from argus.state import SharedState, default_db_path
from bus import ensure_topics
from contracts.errors import ArgusError
from contracts.events import ALL_TOPICS, ArgusEvent, Topic, validate_event_dict

_BATCH = 200
_LEASE_SECONDS = 60.0
_CONFIRM_SECONDS = 15.0
_MAX_EVENT_BYTES = 900_000
_POLL_SECONDS, _MAX_WAIT = 1.0, 60.0


class StreamError(ArgusError):
    code = "STREAM_ERROR"


def kafka_settings() -> dict[str, Any] | None:
    """Connection settings, or None when no Kafka address is set."""
    load_dotenv(default_db_path().parent / ".env")
    servers = os.environ.get("ARGUS_KAFKA_BOOTSTRAP", "").strip()
    if not servers:
        return None
    settings: dict[str, Any] = {"bootstrap.servers": servers, "log_level": 0}
    user = os.environ.get("ARGUS_KAFKA_USERNAME", "").strip()
    if user:
        settings |= {
            "security.protocol": "SASL_SSL",
            "sasl.mechanisms": "PLAIN",
            "sasl.username": user,
            "sasl.password": os.environ.get("ARGUS_KAFKA_PASSWORD", "").strip(),
        }
    return settings


def outgoing(event: ArgusEvent) -> ArgusEvent | None:
    """What may leave this computer: no code and no login data."""
    if event.event_type.startswith("team."):
        return None
    payload = event.payload
    if event.event_type.startswith("tool."):
        payload = {k: payload[k] for k in ("tool", "status", "error_code") if k in payload}
    else:
        payload = {k: v for k, v in payload.items() if k != "diff_excerpt"}
        if event.event_type == "truth.checked":  # The verdicts may leave, the agent's words not.
            claims = payload.get("claims", [])
            payload["claims"] = [{k: v for k, v in c.items() if k != "said"} for c in claims]
    # One key per repo, so everything about a repo arrives in order.
    return event.model_copy(update={"payload": payload, "key": event.repo})


def _encode(event: ArgusEvent) -> bytes:
    data = event.model_dump(mode="json")
    raw = json.dumps(data).encode("utf-8")
    if len(raw) > _MAX_EVENT_BYTES:
        data["payload"] = {"note": f"left out, it was {len(raw)} bytes"}
        raw = json.dumps(data).encode("utf-8")
    return raw


class HistoryStream:
    """Copies the history to Kafka from a background thread."""

    def __init__(self, settings: dict[str, Any], state: SharedState | None = None) -> None:
        self.settings = settings
        self.target = str(settings["bootstrap.servers"])
        self.state = state or SharedState()
        self.owner = uuid4().hex
        self._producer: Any = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="argus-stream", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        if not self._thread.is_alive():
            self.state.release_stream(self.target, self.owner)
            self.state.close()

    def _run(self) -> None:
        wait, complained = _POLL_SECONDS, False
        while not self._stop.is_set():
            try:
                sent = self.send_batch()
                wait, complained = (0.0 if sent == _BATCH else _POLL_SECONDS), False
            except Exception as exc:  # The stream is an extra. It must never stop the server.
                if not complained:
                    print(f"Argus: Kafka stream is waiting ({exc}).", file=sys.stderr)
                complained = True
                wait = min(_MAX_WAIT, max(1.0, wait) * 2)
            self._stop.wait(wait)

    def _connect(self) -> Any:
        if self._producer is None:
            from confluent_kafka import Producer
            from confluent_kafka.admin import AdminClient

            admin = AdminClient(self.settings)
            admin.list_topics(timeout=10)  # Fails here if Kafka is not reachable.
            # This login may not be allowed to create topics. If they exist, that is fine.
            with contextlib.suppress(Exception):
                ensure_topics(admin, timeout=5)
            self._producer = Producer(
                {
                    **self.settings,
                    "enable.idempotence": True,
                    "acks": "all",
                    "message.timeout.ms": int(_CONFIRM_SECONDS * 1000) - 5000,
                }
            )
        return self._producer

    def send_batch(self) -> int:
        """Send the next entries. Returns how many were handled, and raises if Kafka refuses."""
        # Several Argus servers can run on one computer. Only one of them sends at a time.
        position = self.state.claim_stream(self.target, self.owner, _LEASE_SECONDS)
        if position is None:
            return 0
        rows = self.state.after(position, _BATCH)
        if not rows:
            return 0
        producer = self._connect()
        problems: list[str] = []
        confirmed = 0

        def on_delivery(error: Any, _message: Any) -> None:
            nonlocal confirmed
            if error is None:
                confirmed += 1
            else:
                problems.append(str(error))

        queued = 0
        for _, topic, event in rows:
            message = outgoing(event)
            if message is None:
                continue
            producer.produce(
                topic if topic in ALL_TOPICS else Topic.AGENT_EVENTS.value,
                key=message.partition_key().encode("utf-8"),
                value=_encode(message),
                on_delivery=on_delivery,
            )
            queued += 1
        producer.flush(_CONFIRM_SECONDS)
        if confirmed < queued:
            producer.purge()
            producer.flush(1)
            self._producer = None
            raise StreamError(problems[0] if problems else "Kafka did not confirm in time")
        self.state.advance_stream(self.target, self.owner, rows[-1][0])
        return len(rows)


def start_stream() -> HistoryStream | None:
    """Start streaming if Kafka is set up. Problems are reported, never raised."""
    settings = kafka_settings()
    if settings is None:
        return None
    try:
        stream = HistoryStream(settings)
        stream.start()
    except Exception as exc:
        print(f"Argus: Kafka stream did not start ({exc}).", file=sys.stderr)
        return None
    return stream


# --- Following along ---


def follow_kafka(settings: dict[str, Any], *, from_start: bool) -> Iterator[ArgusEvent]:
    from confluent_kafka import Consumer

    consumer = Consumer(
        {
            **settings,
            "group.id": f"argus-watch-{uuid4().hex}",
            "auto.offset.reset": "earliest" if from_start else "latest",
            "enable.auto.commit": False,
        }
    )
    seen: dict[str, None] = {}
    try:
        if not consumer.list_topics(timeout=10).brokers:
            raise StreamError("Kafka has no brokers.")
        consumer.subscribe([t for t in ALL_TOPICS if t != Topic.DEAD_LETTER.value])
        while True:
            message = consumer.poll(0.5)
            if message is None or message.error():
                continue
            try:
                event = validate_event_dict(json.loads(message.value() or b""))
            except ValueError:
                continue  # Somebody else's message on our topic.
            if event.event_id in seen:
                continue
            seen[event.event_id] = None
            if len(seen) > 10_000:
                del seen[next(iter(seen))]
            yield event
    finally:
        consumer.close()


def follow_history(state: SharedState, *, from_start: bool) -> Iterator[ArgusEvent]:
    position = -1 if from_start else state.last_index()
    while True:
        rows = state.after(position, _BATCH)
        for index, _, event in rows:
            position = index
            if not event.event_type.startswith("team."):
                yield event
        if not rows:
            time.sleep(0.5)


def describe(event: ArgusEvent) -> str | None:
    """One plain line for a person, or None when there is nothing worth showing."""
    data = event.payload
    match event.event_type:
        case "verifier.finding":
            decision = str(data.get("decision", ""))
            word = {"block": "BLOCKED", "warn": "warned about", "pass": "passed"}
            text = f"{word.get(decision, decision)} {event.change_id or 'a change'}"
            places = [
                f"{f.get('file')}:{f.get('line')} {f.get('rule_id')}"
                for f in data.get("findings", [])[:3]
            ]
            text += f"  ({', '.join(places)})" if places else ""
        case "proof.tests":
            outcome = "passed" if data.get("exit_code") == 0 else "FAILED"
            text = f"tests {outcome}: {data.get('command')}"
        case "truth.checked":
            wrong = [c for c in data.get("claims", []) if c.get("verdict") == "false"]
            text = f"said {len(data.get('claims', []))} things, {len(wrong)} of them false"
            text += f": {wrong[0].get('fact')}" if wrong else ""
        case "claim.created":
            text = f"reserved {', '.join(data.get('paths', []))}"
        case "claim.released":
            text = f"freed {', '.join(data.get('paths', []))}"
        case "lesson.created":
            text = f"learned: {data.get('summary', '')}"
        case _:
            return None
    when = event.timestamp.astimezone().strftime("%H:%M:%S")
    return f"{when}  {event.repo}  {event.agent_id}  {text}"
