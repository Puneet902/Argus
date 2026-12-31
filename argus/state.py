"""One append-only SQLite history shared by every agent on this computer.

Claims and lessons are not stored separately: they are replayed from this history, so what the
tools answer and what the audit trail shows can never disagree.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from audit import GENESIS_HASH, compute_record_hash
from contracts.domain import AuditRecord
from contracts.errors import ArgusError, TamperDetectedError
from contracts.events import ArgusEvent
from contracts.interfaces import AuditStore, EventBus
from gateway.redaction import redact_obj

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    idx INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    event_type TEXT NOT NULL,
    change_id TEXT,
    payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    topic TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_by_type ON history (event_type, repo);
CREATE TABLE IF NOT EXISTS stream_position (
    target TEXT PRIMARY KEY,
    sent INTEGER NOT NULL,
    owner TEXT NOT NULL,
    lease REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS history_no_update BEFORE UPDATE ON history
    BEGIN SELECT RAISE(ABORT, 'history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS history_no_delete BEFORE DELETE ON history
    BEGIN SELECT RAISE(ABORT, 'history is append-only'); END;
"""
_COLUMNS = (
    "idx, event_id, timestamp, agent_id, repo, event_type, change_id, payload, "
    "prev_hash, record_hash"
)
_MAX_TEXT = 2000


class HistoryError(ArgusError):
    code = "HISTORY_ERROR"


def default_db_path() -> Path:
    home = os.environ.get("ARGUS_HOME")
    return (Path(home) if home else Path.home() / ".argus") / "argus.db"


def _shorten(value: Any) -> Any:
    """Keep a fingerprint of long text (such as whole diffs) instead of a copy of the code."""
    if isinstance(value, str) and len(value) > _MAX_TEXT:
        digest = sha256(value.encode("utf-8", errors="replace")).hexdigest()
        return f"[{len(value)} characters, sha256 {digest}]"
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v) for v in value]
    return value


class SharedState(EventBus, AuditStore):
    """Event bus and audit store backed by a single file, safe across processes."""

    def _set_up(self) -> None:
        """Two agents may start at the same moment. SQLite's own wait skips the switch to WAL."""
        give_up = time.monotonic() + 20
        while True:
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.executescript(_SCHEMA)
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() > give_up:
                    raise
                time.sleep(0.05)

    def __init__(
        self, path: str | Path | None = None, *, repo_namer: Callable[[str], str] | None = None
    ) -> None:
        self.path = Path(path) if path is not None else default_db_path()
        self._repo_namer = repo_namer or (lambda name: name)
        self._lock = threading.RLock()
        self._depth = 0
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(
                self.path, timeout=20, isolation_level=None, check_same_thread=False
            )
            self._set_up()
        except (OSError, sqlite3.Error) as exc:
            raise HistoryError(
                f"Cannot use the history file {self.path} ({exc}). If it is damaged, move it "
                "somewhere safe and Argus will start a new one."
            ) from exc

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Hold the write lock, so 'check then reserve' is one step across all processes."""
        with self._lock:
            if self._depth == 0:
                self._db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self._db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self._db.execute("COMMIT")

    # --- EventBus ---

    def publish(self, topic: str, event: ArgusEvent) -> str:
        payload = json.loads(json.dumps(_shorten(redact_obj(event.payload)), default=str))
        repo = self._repo_namer(event.repo)
        with self.transaction():
            last = self._db.execute(
                "SELECT idx, record_hash FROM history ORDER BY idx DESC LIMIT 1"
            ).fetchone()
            index, prev_hash = (last[0] + 1, last[1]) if last else (0, GENESIS_HASH)
            timestamp = event.timestamp.isoformat()
            record_hash = compute_record_hash(
                index=index,
                event_id=event.event_id,
                timestamp_iso=timestamp,
                agent_id=event.agent_id,
                repo=repo,
                event_type=event.event_type,
                change_id=event.change_id,
                payload=payload,
                prev_hash=prev_hash,
            )
            self._insert(
                (
                    index,
                    event.event_id,
                    timestamp,
                    event.agent_id,
                    repo,
                    event.event_type,
                    event.change_id,
                    json.dumps(payload, sort_keys=True),
                    prev_hash,
                    record_hash,
                    topic,
                )
            )
        return event.event_id

    def _insert(self, row: tuple[Any, ...]) -> None:
        marks = ", ".join("?" * len(row))
        # Only our own column names and question marks go in here, never a value.
        sql = f"INSERT INTO history ({_COLUMNS}, topic) VALUES ({marks})"  # argus: allow SQL-BUILT
        self._db.execute(sql, row)

    def consume(self, topic: str, *, limit: int = 100) -> list[ArgusEvent]:
        rows = self._select("WHERE topic = ? ORDER BY idx LIMIT ?", (topic, limit))
        return [_to_event(r) for r in rows]

    def health(self) -> bool:
        try:
            self._select("LIMIT 1", ())
        except sqlite3.Error:
            return False
        return True

    # --- AuditStore ---

    def append(self, record: AuditRecord) -> None:
        with self.transaction():
            count = self._db.execute("SELECT COUNT(*) FROM history").fetchone()[0]
            if record.index != count:
                raise TamperDetectedError(
                    f"Append-only violation: expected index {count}, got {record.index}",
                    broken_index=record.index,
                )
            self._insert(
                (
                    record.index,
                    record.event_id,
                    record.timestamp.isoformat(),
                    record.agent_id,
                    record.repo,
                    record.event_type,
                    record.change_id,
                    json.dumps(record.payload, sort_keys=True),
                    record.prev_hash,
                    record.record_hash,
                    "imported",
                )
            )

    def read_all(self) -> list[AuditRecord]:
        return self._select("ORDER BY idx", ())

    def read_by_change(self, repo: str, change_id: str) -> list[AuditRecord]:
        return self._select(
            "WHERE repo = ? AND change_id = ? ORDER BY idx", (self._repo_namer(repo), change_id)
        )

    # --- Replay helpers ---

    def events(
        self, prefix: str, *, repo: str | None = None, since: datetime | None = None
    ) -> list[ArgusEvent]:
        """Events whose type starts with `prefix`, oldest first."""
        where = "WHERE event_type >= ? AND event_type < ?"
        args: list[Any] = [prefix, prefix + "\uffff"]
        if repo is not None:
            where += " AND repo = ?"
            args.append(repo)
        if since is not None:
            where += " AND timestamp >= ?"
            args.append(since.isoformat())
        return [_to_event(r) for r in self._select(f"{where} ORDER BY idx", tuple(args))]

    def recent(self, repo: str, limit: int) -> list[AuditRecord]:
        rows = self._select("WHERE repo = ? ORDER BY idx DESC LIMIT ?", (repo, limit))
        return rows[::-1]

    # --- Stream position (see argus/stream.py) ---

    def after(self, index: int, limit: int) -> list[tuple[int, str, ArgusEvent]]:
        """Entries after `index`, with the topic each was published on."""
        with self._lock:
            rows = self._select("WHERE idx > ? ORDER BY idx LIMIT ?", (index, limit))
            topics = dict(
                self._db.execute(
                    "SELECT idx, topic FROM history WHERE idx > ? ORDER BY idx LIMIT ?",
                    (index, limit),
                ).fetchall()
            )
        return [(r.index, topics[r.index], _to_event(r)) for r in rows]

    def last_index(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT MAX(idx) FROM history").fetchone()
        return -1 if row[0] is None else int(row[0])

    def claim_stream(self, target: str, owner: str, seconds: float) -> int | None:
        """Become the one sender for `target`. Returns the last sent entry, or None if taken."""
        now = time.time()
        with self.transaction():
            row = self._db.execute(
                "SELECT sent, owner, lease FROM stream_position WHERE target = ?", (target,)
            ).fetchone()
            if row and row[1] != owner and row[2] > now:
                return None
            sent = int(row[0]) if row else -1
            self._db.execute(
                "INSERT OR REPLACE INTO stream_position VALUES (?, ?, ?, ?)",
                (target, sent, owner, now + seconds),
            )
        return sent

    def advance_stream(self, target: str, owner: str, index: int) -> None:
        with self.transaction():
            self._db.execute(
                "UPDATE stream_position SET sent = ? WHERE target = ? AND owner = ?",
                (index, target, owner),
            )

    def release_stream(self, target: str, owner: str) -> None:
        with self.transaction():
            self._db.execute(
                "UPDATE stream_position SET lease = 0 WHERE target = ? AND owner = ?",
                (target, owner),
            )

    def known_repos(self, short: str) -> list[str]:
        """Full names (`owner/name`) already in the history that end in `/short`."""
        with self._lock:
            rows = self._db.execute(
                "SELECT DISTINCT repo FROM history WHERE substr(repo, -?) = ?",
                (len(short) + 1, f"/{short}"),
            ).fetchall()
        return [r[0] for r in rows]

    def spent_since(self, start: datetime) -> float:
        """Estimated AI cost in USD recorded by every Argus process since `start`."""
        with self._lock:
            row = self._db.execute(
                "SELECT TOTAL(json_extract(payload, '$.estimated_cost_usd')) FROM history "
                "WHERE event_type = 'llm.usage' AND timestamp >= ?",
                (start.isoformat(),),
            ).fetchone()
        return float(row[0])

    def _select(self, clause: str, args: tuple[Any, ...]) -> list[AuditRecord]:
        with self._lock:
            # `clause` is always written in this file, never by a caller outside it.
            query = f"SELECT {_COLUMNS} FROM history {clause}"
            rows = self._db.execute(query, args).fetchall()
        return [
            AuditRecord(
                index=r[0],
                event_id=r[1],
                timestamp=datetime.fromisoformat(r[2]),
                agent_id=r[3],
                repo=r[4],
                event_type=r[5],
                change_id=r[6],
                payload=json.loads(r[7]),
                prev_hash=r[8],
                record_hash=r[9],
            )
            for r in rows
        ]


def _to_event(record: AuditRecord) -> ArgusEvent:
    return ArgusEvent(
        event_id=record.event_id,
        timestamp=record.timestamp,
        agent_id=record.agent_id,
        repo=record.repo,
        event_type=record.event_type,
        change_id=record.change_id,
        payload=record.payload,
    )
