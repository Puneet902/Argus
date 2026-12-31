"""Append-only AuditStore implementations."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from contracts.domain import AuditRecord
from contracts.errors import TamperDetectedError
from contracts.interfaces import AuditStore


class AppendOnlyJsonlAuditStore(AuditStore):
    """Durable append-only JSONL audit store that forbids overwrites and gaps."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._count = len(self._load_unlocked())

    def _load_unlocked(self) -> list[AuditRecord]:
        if not self.path.exists():
            return []
        records: list[AuditRecord] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            records.append(AuditRecord.model_validate(json.loads(line)))
        return records

    def append(self, record: AuditRecord) -> None:
        with self._lock:
            if record.index != self._count:
                raise TamperDetectedError(
                    f"Append-only violation: expected index {self._count}, got {record.index}",
                    broken_index=record.index,
                )
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record.model_dump(mode="json"), sort_keys=True) + "\n")
                fh.flush()
            self._count += 1

    def read_all(self) -> list[AuditRecord]:
        with self._lock:
            return self._load_unlocked()

    def read_by_change(self, repo: str, change_id: str) -> list[AuditRecord]:
        with self._lock:
            return [
                r
                for r in self._load_unlocked()
                if r.repo == repo and r.change_id == change_id
            ]
