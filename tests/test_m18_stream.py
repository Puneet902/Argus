"""Milestone 18: the Kafka stream. Uses the test broker inside Kafka's own client library."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from confluent_kafka import Consumer, Producer

from argus.state import SharedState
from argus.stream import (
    HistoryStream,
    StreamError,
    describe,
    follow_history,
    follow_kafka,
    kafka_settings,
    outgoing,
)
from bus import KafkaEventBus
from contracts.errors import BusError
from contracts.events import ALL_TOPICS, Topic, make_event

DEAD = {"bootstrap.servers": "127.0.0.1:1", "log_level": 0}


@pytest.fixture
def kafka() -> Iterator[dict[str, Any]]:
    host = Producer({"bootstrap.servers": "x", "test.mock.num.brokers": 1, "log_level": 0})
    broker = next(iter(host.list_topics(timeout=10).brokers.values()))
    for topic in ALL_TOPICS:
        host.list_topics(topic, timeout=10)  # The test broker creates a topic when asked about it.
    yield {"bootstrap.servers": f"{broker.host}:{broker.port}", "log_level": 0}
    del host


@pytest.fixture
def state(tmp_path: Path) -> Iterator[SharedState]:
    shared = SharedState(tmp_path / "argus.db")
    yield shared
    shared.close()


def add(state: SharedState, n: int, start: int = 0) -> None:
    for i in range(start, start + n):
        state.publish(
            Topic.AGENT_CLAIMS.value,
            make_event(
                agent_id="codex",
                repo="acme/shop",
                event_type="claim.created",
                payload={"paths": [f"f{i}.py"]},
            ),
        )


def read(settings: dict[str, Any], topic: str, n: int) -> list[dict[str, Any]]:
    consumer = Consumer(
        {**settings, "group.id": f"t{time.time_ns()}", "auto.offset.reset": "earliest"}
    )
    consumer.subscribe([topic])
    out: list[dict[str, Any]] = []
    deadline = time.monotonic() + 20
    while len(out) < n and time.monotonic() < deadline:
        message = consumer.poll(0.5)
        if message is not None and not message.error():
            out.append(json.loads(message.value() or b"{}"))
    consumer.close()
    return out


def test_every_entry_arrives_once_and_in_order(state: SharedState, kafka: dict[str, Any]) -> None:
    add(state, 450)
    stream = HistoryStream(kafka, state)
    assert [stream.send_batch() for _ in range(4)] == [200, 200, 50, 0]
    got = read(kafka, Topic.AGENT_CLAIMS.value, 450)
    assert [e["payload"]["paths"][0] for e in got] == [f"f{i}.py" for i in range(450)]


def test_nothing_is_lost_while_kafka_is_down(
    state: SharedState, kafka: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("argus.stream._CONFIRM_SECONDS", 6.0)
    add(state, 3)
    stream = HistoryStream({**DEAD}, state)
    stream.target = "same place"
    monkeypatch.setattr(stream, "_connect", lambda: Producer({**DEAD, "message.timeout.ms": 1000}))
    with pytest.raises(StreamError):
        stream.send_batch()
    monkeypatch.undo()
    stream.settings = kafka  # Kafka is back.
    assert stream.send_batch() == 3
    assert len(read(kafka, Topic.AGENT_CLAIMS.value, 3)) == 3


def test_only_one_server_sends_and_another_takes_over(state: SharedState) -> None:
    assert state.claim_stream("k", "one", 60) == -1
    assert state.claim_stream("k", "two", 60) is None
    state.advance_stream("k", "one", 7)
    state.advance_stream("k", "two", 99)  # Not the sender, so this is ignored.
    state.release_stream("k", "one")
    assert state.claim_stream("k", "two", 0) == 7
    assert state.claim_stream("k", "three", 60) == 7  # The lease of a crashed sender ran out.


def test_a_missing_kafka_never_slows_an_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path))
    state = SharedState()
    add(state, 1)
    stream = HistoryStream({**DEAD})
    stream.start()
    started = time.perf_counter()
    add(state, 50, start=1)
    assert time.perf_counter() - started < 5
    assert state.last_index() == 50
    state.close()
    stream._stop.set()


def test_code_and_login_data_stay_home() -> None:
    def sent(kind: str, payload: dict[str, Any]) -> Any:
        return outgoing(make_event(agent_id="a", repo="r", event_type=kind, payload=payload))

    call = sent("tool.verify_change", {"tool": "verify_change", "status": "ok", "input": "CODE"})
    assert call.payload == {"tool": "verify_change", "status": "ok"}
    assert "diff_excerpt" not in sent("lesson.created", {"diff_excerpt": "CODE"}).payload
    assert sent("team.joined", {"name": "asha", "sha256": "x"}) is None


def test_watch_sees_other_computers_and_ignores_strangers(
    state: SharedState, kafka: dict[str, Any]
) -> None:
    add(state, 2)
    HistoryStream(kafka, state).send_batch()
    producer = Producer(kafka)
    producer.produce(Topic.AGENT_CLAIMS.value, b"not json")
    producer.flush(5)
    feed = follow_kafka(kafka, from_start=True)
    lines = [describe(next(feed)) for _ in range(2)]
    feed.close()  # type: ignore[attr-defined]
    assert lines[0] is not None and "codex  reserved f0.py" in lines[0]


def test_watch_without_kafka_follows_this_computer(state: SharedState) -> None:
    add(state, 1)
    feed = follow_history(state, from_start=False)
    timer = threading.Timer(0.3, add, (state, 1, 1))
    timer.start()
    assert next(feed).payload["paths"] == ["f1.py"]
    timer.join()


def test_kafka_is_off_unless_it_is_set_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path))
    for name in ("BOOTSTRAP", "USERNAME", "PASSWORD"):
        monkeypatch.delenv(f"ARGUS_KAFKA_{name}", raising=False)
    assert kafka_settings() is None
    monkeypatch.setenv("ARGUS_KAFKA_BOOTSTRAP", "k:9092")
    monkeypatch.setenv("ARGUS_KAFKA_USERNAME", "u")
    settings = kafka_settings()
    assert settings is not None and settings["security.protocol"] == "SASL_SSL"


def test_bus_no_longer_claims_success_without_delivery(kafka: dict[str, Any]) -> None:
    event = make_event(agent_id="a", repo="r", event_type="x.y", payload={})
    assert KafkaEventBus(kafka["bootstrap.servers"]).publish("t", event) == event.event_id

    class Silent:
        def produce(self, **_: Any) -> None: ...
        def flush(self, timeout: float) -> int:
            return 1

    with pytest.raises(BusError, match="no confirmation"):
        KafkaEventBus("x", producer=Silent(), max_retries=0).publish("t", event)


@pytest.mark.integration
def test_a_blocked_commit_reaches_kafka_through_a_real_server(
    repo: Path, kafka: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGUS_KAFKA_BOOTSTRAP", kafka["bootstrap.servers"])
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1,1 +1,1 @@\n+eval(data)\n"
    argus = [sys.executable, "-P", "-m", "argus"]
    check = subprocess.run(
        [*argus, "check", "--file", "-"], cwd=repo, input=diff, text=True, capture_output=True
    )
    assert check.returncode == 1  # A short-lived command only writes to the history.
    server = subprocess.Popen(
        [*argus, "serve"],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        (event,) = read(kafka, Topic.AGENT_FINDINGS.value, 1)
    finally:
        server.kill()
        server.wait()
    assert event["repo"] == "acme/shop"
    assert event["payload"]["decision"] == "block"
    assert "eval(data)" not in json.dumps(event)
