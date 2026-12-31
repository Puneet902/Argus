"""Milestone 7: Multi-agent coordination (`claim_work`, `check_conflicts`, state builder)."""

from __future__ import annotations

import posixpath
import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from contracts.domain import Claim, ConflictWarning
from contracts.errors import PathTraversalError
from contracts.events import ArgusEvent, Topic, make_event
from contracts.interfaces import EventBus


def normalize_repo_path(raw_path: str) -> str:
    """Normalize a repository-relative path and reject traversal tricks."""
    if "\x00" in raw_path:
        raise PathTraversalError("Path contains null byte.")
    unified = raw_path.strip().replace("\\", "/")
    if not unified:
        raise PathTraversalError("Path cannot be empty.")
    if unified.startswith("/") or (len(unified) >= 2 and unified[1] == ":"):
        raise PathTraversalError(f"Absolute path not allowed: {raw_path}")
    cleaned = posixpath.normpath(unified).lower().strip("/")
    if cleaned == ".." or cleaned.startswith("../") or "/../" in cleaned or cleaned == ".":
        raise PathTraversalError(f"Path traversal not allowed: {raw_path}")
    return cleaned


def _parent_dir(path: str) -> str:
    return posixpath.dirname(path)


class ClaimManager:
    """Thread-safe claim registry with conflict detection and Kafka replay state builder."""

    def __init__(self, *, bus: EventBus | None = None) -> None:
        self.bus = bus
        self._lock = threading.Lock()
        self._claims: dict[str, Claim] = {}

    def _active_claims_unlocked(self, repo: str, now: datetime) -> list[Claim]:
        return [
            c
            for c in self._claims.values()
            if c.repo == repo and not c.released and c.expires_at > now
        ]

    def check_conflicts(
        self,
        *,
        repo: str,
        paths: list[str],
        exclude_agent_id: str | None = None,
        now: datetime | None = None,
    ) -> list[ConflictWarning]:
        ts = now or datetime.now(UTC)
        norm_paths = [normalize_repo_path(p) for p in paths]
        warnings: list[ConflictWarning] = []
        with self._lock:
            active = self._active_claims_unlocked(repo, ts)
        for req_path in norm_paths:
            req_dir = _parent_dir(req_path)
            for claim in active:
                if exclude_agent_id and claim.agent_id == exclude_agent_id:
                    continue
                for claimed in claim.paths:
                    if (
                        req_path == claimed
                        or req_path.startswith(f"{claimed}/")
                        or claimed.startswith(f"{req_path}/")
                    ):
                        warnings.append(
                            ConflictWarning(
                                path=req_path,
                                conflicting_agent_id=claim.agent_id,
                                conflicting_claim_id=claim.claim_id,
                                level="file",
                                reason=claim.reason,
                                expires_at=claim.expires_at,
                            )
                        )
                    elif req_dir and req_dir == _parent_dir(claimed):
                        warnings.append(
                            ConflictWarning(
                                path=req_path,
                                conflicting_agent_id=claim.agent_id,
                                conflicting_claim_id=claim.claim_id,
                                level="directory",
                                reason=claim.reason,
                                expires_at=claim.expires_at,
                            )
                        )
        return warnings

    def claim_work(
        self,
        *,
        agent_id: str,
        repo: str,
        paths: list[str],
        reason: str,
        ttl_seconds: int = 1800,
        release: bool = False,
        claim_id: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Claim, list[ConflictWarning]]:
        ts = now or datetime.now(UTC)
        norm_paths = [normalize_repo_path(p) for p in paths]
        cid = claim_id or f"clm_{uuid4().hex[:12]}"
        exp = ts + timedelta(seconds=ttl_seconds)

        warnings = (
            []
            if release
            else self.check_conflicts(
                repo=repo, paths=norm_paths, exclude_agent_id=agent_id, now=ts
            )
        )

        claim = Claim(
            claim_id=cid,
            agent_id=agent_id,
            repo=repo,
            paths=norm_paths,
            reason=reason,
            created_at=ts,
            expires_at=exp,
            released=release,
        )
        with self._lock:
            self._claims[cid] = claim

        if self.bus is not None:
            evt = make_event(
                agent_id=agent_id,
                repo=repo,
                event_type="claim.released" if release else "claim.created",
                file_path=norm_paths[0],
                payload=claim.model_dump(mode="json"),
            )
            self.bus.publish(Topic.AGENT_CLAIMS.value, evt)

        return claim, warnings

    def apply_event(self, event: ArgusEvent) -> None:
        """Rebuild claim state deterministically from a Kafka claims event."""
        if event.event_type not in {"claim.created", "claim.released"}:
            return
        claim = Claim.model_validate(event.payload)
        with self._lock:
            self._claims[claim.claim_id] = claim

    @classmethod
    def rebuild_from_events(cls, events: list[ArgusEvent]) -> ClaimManager:
        mgr = cls()
        for evt in events:
            mgr.apply_event(evt)
        return mgr
