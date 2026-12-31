"""Argus MCP gateway package."""

from typing import TYPE_CHECKING, Any

from gateway.auth import TokenRecord, TokenStore, hash_token
from gateway.ratelimit import SlidingWindowRateLimiter
from gateway.redaction import REDACTED, contains_secret, redact_obj, redact_secrets
from gateway.token_saver import (
    MODE_DIRECTIVES,
    CompressionResult,
    compress_context,
    estimate_tokens,
)

if TYPE_CHECKING:
    from gateway.server import ArgusGateway, build_mcp_server, default_handlers

__all__ = [
    "ArgusGateway",
    "CompressionResult",
    "MODE_DIRECTIVES",
    "REDACTED",
    "SlidingWindowRateLimiter",
    "TokenRecord",
    "TokenStore",
    "build_mcp_server",
    "compress_context",
    "contains_secret",
    "default_handlers",
    "estimate_tokens",
    "hash_token",
    "redact_obj",
    "redact_secrets",
]


def __getattr__(name: str) -> Any:
    """Load the server on first use: the MCP library is slow to import and commits do not need it."""
    if name in {"ArgusGateway", "build_mcp_server", "default_handlers"}:
        from gateway import server

        return getattr(server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
