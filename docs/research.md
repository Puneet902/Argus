# Argus: Milestone 0 Research Report

**Date:** 2026-12-31  
**Status:** Complete

## Executive Summary
Argus is an MCP server that gives AI coding agents shared security guidance, post-change verification, multi-agent coordination, shared lessons memory, and a tamper-evident audit trail. It runs on Python 3.12 with Pydantic v2 contracts, Kafka for ordered replayable events, LangChain/LangGraph for stateful workflows and agentic RAG, and a provider-agnostic LLM layer defaulting to Groq.

## Decision Table

| Area | Decision | Alternatives Considered | Reason |
| --- | --- | --- | --- |
| Language & runtime | Python 3.12 + `uv` | TypeScript/Node, Go | Strongest ecosystem for MCP SDK, LangChain, LangGraph, and security tooling. |
| Schemas | Pydantic v2 (strict, `extra="forbid"`) | JSON Schema files only, dataclasses | Single source of truth for runtime validation, MCP tool schemas, and Kafka payloads. |
| MCP server | Official `mcp` Python SDK (streamable HTTP) | Custom JSON-RPC, stdio only | Works across Cursor, Claude Code, and Antigravity remotely with stateless horizontal scaling. |
| Event bus | Apache Kafka via `confluent-kafka` (Confluent Cloud free tier / Redpanda fallback) | RabbitMQ, Redis Streams | Durable, ordered per-key log, replayable for new rules/prompts, backs the audit trail. |
| Workflow engine | LangGraph (`StateGraph` + checkpointer + interrupts) | Celery, custom FSM | Native retry loops, conditional branching, state checkpointing, and human-in-the-loop interrupts. |
| LLM layer | Provider-agnostic `ModelClient` ABC; Groq default | Direct SDK calls | Swappable providers (Groq, OpenAI, Anthropic, Google, Ollama), role-based routing, fallback, cost guard. |
| Vector store | Postgres + `pgvector` (hybrid vector + keyword + RRF) | Pinecone, Qdrant, Chroma | One database for relational tables (claims, findings, checkpoints) and vectors. |
| Static analysis | Semgrep, Gitleaks, `pip-audit`/`npm audit` (+ built-in local pattern/secret scanners) | Custom regex only | Free, scriptable JSON output; built-in scanners ensure zero-dependency local/CI fallback. |
| Audit trail | SHA-256 hash chain on append-only JSONL/DB storage | Plain logs | Tamper-evident detection of edits, deletes, insertions, and reordering. |

## Threat Model & Mitigations

| Threat | Mitigation |
| --- | --- |
| Prompt injection in diffs, tasks, or lessons | Wrap all untrusted text in explicit delimiter tags as data; system instructions forbid following embedded directives; test against 50+ injection payloads. |
| Poisoned lessons weakening security rules | Lessons carry confidence scores and origin agent IDs; curated rules always outrank lessons; suspicious rule-weakening lessons are quarantined. |
| Malicious or leaked agent tokens | Bearer tokens stored only as SHA-256 hashes; support immediate revocation and rotation; never logged or returned in errors. |
| Oversized or malformed payloads | Strict payload size limits (default 2 MB gateway cap), Pydantic strict validation, UTF-8 checks, path normalization rejecting `..` traversal. |
| Secret leakage in logs/events | Automatic regex-based secret redactor applied to logs, error messages, and emitted events. |
| Abuse / DoS per agent | Sliding-window rate limiter per token ID with clean retry-after errors. |

## Cost & Latency Budget Targets
- **Guidance (`get_security_guidance`)**: target p95 < 3s (small fast model for classifier/rewriter/grader).
- **Verification (`verify_change`)**: target p95 < 30s (static scan + single quoting judge call).
- **Monthly budget guard**: configurable hard cap in `ModelRouter`; blocks calls with a clear error when reached.

## Open Risks
1. Local Docker/Kafka/Postgres/Semgrep/Gitleaks binaries may not be installed in every developer environment -> mitigated via complete in-memory fakes, contract-identical local implementations, and built-in fallback scanners.
2. LLM false positives erode developer trust -> judge findings are discarded automatically if the quoted line does not verbatim exist in the diff.
3. Embedding model drift -> index records store `embedding_model` and `vector_dim`; mixing models is rejected loudly.
