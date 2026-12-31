"""Hashed bearer token store with expiry, revocation, and rotation."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from contracts.errors import AuthError


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclass
class TokenRecord:
    agent_id: str
    token_hash: str
    created_at: datetime
    expires_at: datetime | None
    revoked: bool = False


class TokenStore:
    """Thread-safe store keeping only SHA-256 hashes of agent bearer tokens."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[str, TokenRecord] = {}

    def issue(self, agent_id: str, *, ttl_seconds: int | None = None) -> str:
        """Issue a new bearer token and store only its hash."""
        raw = f"argus_{secrets.token_urlsafe(32)}"
        digest = hash_token(raw)
        now = datetime.now(UTC)
        exp = (now + timedelta(seconds=ttl_seconds)) if ttl_seconds is not None else None
        with self._lock:
            self._tokens[digest] = TokenRecord(
                agent_id=agent_id,
                token_hash=digest,
                created_at=now,
                expires_at=exp,
            )
        return raw

    def register_raw(
        self, agent_id: str, raw_token: str, *, ttl_seconds: int | None = None
    ) -> None:
        """Register an externally supplied token by storing only its SHA-256 hash."""
        digest = hash_token(raw_token)
        now = datetime.now(UTC)
        exp = (now + timedelta(seconds=ttl_seconds)) if ttl_seconds is not None else None
        with self._lock:
            self._tokens[digest] = TokenRecord(
                agent_id=agent_id,
                token_hash=digest,
                created_at=now,
                expires_at=exp,
            )

    def revoke(self, raw_token: str) -> bool:
        digest = hash_token(raw_token)
        with self._lock:
            rec = self._tokens.get(digest)
            if rec is None:
                return False
            rec.revoked = True
            return True

    def rotate(self, old_raw_token: str, *, ttl_seconds: int | None = None) -> str:
        """Revoke old token immediately and issue a new one for the same agent."""
        agent_id = self.verify_raw(old_raw_token)
        self.revoke(old_raw_token)
        return self.issue(agent_id, ttl_seconds=ttl_seconds)

    def verify_header(self, auth_header: str | None) -> str:
        """Validate an `Authorization: Bearer <token>` header and return agent_id."""
        if not auth_header or not auth_header.strip():
            raise AuthError("Missing Authorization header.")
        parts = auth_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise AuthError("Malformed Authorization header. Expected Bearer <token>.")
        return self.verify_raw(parts[1].strip())

    def records(self) -> dict[str, TokenRecord]:
        """Known tokens by hash. Stores that keep tokens elsewhere override this."""
        with self._lock:
            return dict(self._tokens)

    def verify_raw(self, raw_token: str) -> str:
        if not raw_token or len(raw_token) > 512:
            raise AuthError("Invalid token.")
        candidate = hash_token(raw_token)
        now = datetime.now(UTC)
        matched: TokenRecord | None = None
        for stored_hash, rec in self.records().items():
            if hmac.compare_digest(candidate, stored_hash):
                matched = rec
                break
        if matched is None:
            raise AuthError("Invalid token.")
        if matched.revoked:
            raise AuthError("Token has been revoked.")
        if matched.expires_at is not None and now >= matched.expires_at:
            raise AuthError("Token has expired.")
        return matched.agent_id
