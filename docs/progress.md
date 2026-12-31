# Argus Progress Log

| # | Milestone | Status | Notes |
| --- | --- | --- | --- |
| 0 | Research & planning | Done | `docs/research.md`, `docs/architecture.md`, `docs/decisions.md` |
| 1 | Contracts, skeleton & test kit | Done | Frozen Pydantic v2 schemas, 7 tool schemas, ABC interfaces, SQL migrations, in-memory fakes, 52 injection vectors |
| 2 | MCP gateway & model layer | Done | `FastMCP` server, SHA-256 hashed tokens + rotate/revoke, rate limiter, redaction, `ModelRouter` (Groq default + fallback + budget guard) |
| 3 | Kafka event backbone | Done | `KafkaEventBus`, `LocalOrderedEventBus`, topic setup, retry + DLT consumer base, idempotent replay tool |
| 4 | Security knowledge base | Done | 120 curated OWASP/CWE rules (Python & TypeScript), validator, hybrid search (vector + BM25 + RRF), top-3 recall ≥ 90% on 40 questions |
| 5 | Agentic RAG guidance graph | Done | LangGraph `GuidanceGraph` with `MemorySaver` checkpointing, classifier, rewriter, retriever, grader, max-2 retry loop |
| 6 | Change verifier & static scanners | Done | Unified diff parser, built-in + Semgrep/Gitleaks adapters, LangGraph `VerifierGraph` with strict quoting judge & human approval flag |
| 7 | Coordination (`claim_work`, `check_conflicts`) | Done | Path normalization rejecting traversal, file/dir warnings, TTL/release, Kafka replay state builder |
| 8 | Lessons memory (`report_outcome`, `search_lessons`) | Done | Deduplication, confidence/quality gate, poisoning defense, recency-weighted search |
| 9 | Audit trail (hash chain, verifier, replay API) | Done | SHA-256 chain writer, tamper detector (edit/delete/reorder), append-only JSONL store, 10,000-record verified |
| 10 | Hardening | Done | 52-payload prompt injection library, secret redaction across events, token rotation/revocation, rate limits, CI workflow |
| 11 | Evaluation & demo | In progress | AI evals included in `pytest` (`-m eval`); full live-LLM benchmark ready when API keys are supplied |
| 12 | Website | Done | Static site in `dashboard/` |
| 13 | Assembled program | Done | `argus` package: real handlers for all 9 tools, shared SQLite history, commit hook, GitHub check, lessons from reverts |
| 14 | Robustness and teams | Done | Hostile input, damaged files, dead providers, shared AI budget, team server over HTTP |

## Verification

CI runs `ruff`, `mypy --strict` and `pytest` with at least 80% coverage. `tests/test_m13_argus_app.py` starts real servers, connects a real MCP client and makes real Git commits.
