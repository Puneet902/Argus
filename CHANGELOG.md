# Changelog

All notable changes to **Argus** will be documented in this file.

## [0.1.0] - 2026-12-31
### Added
- Milestone 0: Research report, architecture spec, decisions log, and progress tracker.
- Milestone 1: Frozen contracts (event schemas, 7 MCP tool schemas, ABC interfaces, SQL migrations), in-memory testkit fakes, fixtures, and seeded vulnerability set.
- Milestone 2: MCP gateway with hashed bearer token auth, rate limiting, event emission, and provider-agnostic LLM layer with routing, fallback, retries, and budget guard.
- Milestone 3: Kafka event backbone (topic setup, idempotent validating producer, consumer base with retry & DLT, replay tool).
- Milestone 4: Curated security knowledge base (120+ rules for Python & TypeScript), validator, ingestion, and hybrid search (vector + BM25 + RRF).
- Milestone 5: Agentic RAG `get_security_guidance` LangGraph workflow (classifier, rewriter, retriever, grader, retry loop, answer builder).
- Milestone 6: Change verifier LangGraph workflow (unified diff parser, static scanners, quoting LLM judge, decision node, human interrupt).
- Milestone 7: Multi-agent coordination (`claim_work`, `check_conflicts`, claim state builder).
- Milestone 8: Shared lessons memory (`report_outcome`, lesson extraction, quality gate, poisoning defense, `search_lessons`).
- Milestone 9: Tamper-evident SHA-256 hash-chained audit trail, verifier, replay API, and append-only store.
- Milestone 10: Prompt injection defense library (50+ vectors), secret redaction, token rotation/revocation, rate limits.
