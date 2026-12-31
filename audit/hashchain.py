"""SHA-256 hash chain writer, tamper verifier, and per-change replay API."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Sequence

from contracts.domain import AuditRecord
from contracts.events import ArgusEvent
from contracts.interfaces import AuditStore

GENESIS_HASH = "0" * 64


def compute_record_hash(
    *,
    index: int,
    event_id: str,
    timestamp_iso: str,
    agent_id: str,
    repo: str,
    event_type: str,
    change_id: str | None,
    payload: dict[str, object],
    prev_hash: str,
) -> str:
    """Compute canonical SHA-256 digest binding a record to its predecessor."""
    canonical = json.dumps(
        {
            "index": index,
            "event_id": event_id,
            "timestamp": timestamp_iso,
            "agent_id": agent_id,
            "repo": repo,
            "event_type": event_type,
            "change_id": change_id,
            "payload": payload,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class AuditChainWriter:
    """Thread-safe hash chain writer converting ArgusEvents into AuditRecords."""

    def __init__(self, store: AuditStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        existing = store.read_all()
        self._next_index = len(existing)
        self._prev_hash = existing[-1].record_hash if existing else GENESIS_HASH

    def append_event(self, event: ArgusEvent) -> AuditRecord:
        with self._lock:
            ts_iso = event.timestamp.isoformat()
            rec_hash = compute_record_hash(
                index=self._next_index,
                event_id=event.event_id,
                timestamp_iso=ts_iso,
                agent_id=event.agent_id,
                repo=event.repo,
                event_type=event.event_type,
                change_id=event.change_id,
                payload=event.payload,
                prev_hash=self._prev_hash,
            )
            record = AuditRecord(
                index=self._next_index,
                event_id=event.event_id,
                timestamp=event.timestamp,
                agent_id=event.agent_id,
                repo=event.repo,
                event_type=event.event_type,
                change_id=event.change_id,
                payload=event.payload,
                prev_hash=self._prev_hash,
                record_hash=rec_hash,
            )
            self.store.append(record)
            self._next_index += 1
            self._prev_hash = rec_hash
            return record


def verify_chain(records: Sequence[AuditRecord]) -> tuple[bool, int | None, str | None]:
    """Verify integrity of an entire hash chain.

    Returns `(is_valid, broken_index, reason)`.
    """
    expected_prev = GENESIS_HASH
    for expected_idx, rec in enumerate(records):
        if rec.index != expected_idx:
            return False, expected_idx, f"Index mismatch: expected {expected_idx}, got {rec.index}"
        if rec.prev_hash != expected_prev:
            return False, expected_idx, f"Broken prev_hash link at index {expected_idx}"
        actual_hash = compute_record_hash(
            index=rec.index,
            event_id=rec.event_id,
            timestamp_iso=rec.timestamp.isoformat(),
            agent_id=rec.agent_id,
            repo=rec.repo,
            event_type=rec.event_type,
            change_id=rec.change_id,
            payload=rec.payload,
            prev_hash=rec.prev_hash,
        )
        if rec.record_hash != actual_hash:
            return False, expected_idx, f"Record hash tampered at index {expected_idx}"
        expected_prev = rec.record_hash
    return True, None, None


def replay_change(
    store: AuditStore, repo: str, change_id: str
) -> tuple[list[AuditRecord], bool, int | None]:
    """Return ordered audit records for a change plus full-chain verification status."""
    all_records = store.read_all()
    valid, broken_idx, _reason = verify_chain(all_records)
    matching = [r for r in all_records if r.repo == repo and r.change_id == change_id]
    return matching, valid, broken_idx
