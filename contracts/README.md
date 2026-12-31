# `contracts`

Frozen Pydantic v2 schemas, Kafka event envelopes, all 7 MCP tool schemas, abstract interfaces (`EventBus`, `VectorStore`, `ModelClient`, `StaticScanner`, `AuditStore`), domain errors, and SQL migrations.

Every other Argus module imports from `contracts` and never redefines these schemas.
