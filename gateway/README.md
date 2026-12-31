# `gateway`

Stateless MCP gateway exposing all 7 Argus tools over the official `mcp` Python SDK (`FastMCP`), with SHA-256 hashed bearer tokens, rotation/revocation, sliding-window rate limiting, strict payload size/UTF-8 checks, secret redaction, and mandatory event emission per call.
