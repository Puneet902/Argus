"""Argus tamper-evident audit trail package."""

from audit.hashchain import (
    GENESIS_HASH,
    AuditChainWriter,
    compute_record_hash,
    replay_change,
    verify_chain,
)
from audit.store import AppendOnlyJsonlAuditStore

__all__ = [
    "AppendOnlyJsonlAuditStore",
    "AuditChainWriter",
    "GENESIS_HASH",
    "compute_record_hash",
    "replay_change",
    "verify_chain",
]
