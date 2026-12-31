# Argus

An MCP server that gives AI coding agents shared security guidance, post-change verification, multi-agent coordination, shared lessons memory, and a tamper-evident audit trail. Built with **Python 3.12**, **Pydantic v2**, **MCP SDK (`FastMCP`)**, **Kafka (`confluent-kafka`)**, **LangChain**, **LangGraph**, and **agentic RAG**.

## Modules

| Module | Purpose |
| --- | --- |
| `contracts/` | Frozen event schemas, 7 MCP tool schemas, ABC interfaces, domain errors, and Postgres/pgvector SQL migrations |
| `testkit/` | In-memory fakes for every interface, deterministic embeddings, seeded vulnerable code snippets, 52 prompt-injection payloads |
| `llm/` | Provider-agnostic LLM layer (Groq default, OpenAI-compatible, Anthropic, Google, Ollama) with routing, fallback, JSON repair, prompt framing, and budget guard |
| `gateway/` | Stateless MCP gateway (`FastMCP`), SHA-256 hashed bearer tokens (rotate/revoke/expiry), sliding-window rate limiter, secret redaction, mandatory event emission |
| `bus/` | Kafka event backbone (topic setup, idempotent validating producer, consumer base with retry & DLT, replay tool, local ordered bus) |
| `knowledge/` | 120 curated, versioned OWASP/CWE security rules for Python & TypeScript, validator, hybrid vector + BM25 + RRF search |
| `scanners/` | Unified diff parser, verbatim quote verifier, built-in pattern & secret scanners, Semgrep & Gitleaks CLI adapters |
| `graphs/` | LangGraph workflows: `GuidanceGraph` (agentic RAG), `VerifierGraph` (static scan + quoting judge), `ClaimManager` (coordination), `LessonsMemory` (poisoning defense) |
| `audit/` | SHA-256 hash-chained audit writer, tamper verifier (edits/deletes/reorders), replay API, append-only JSONL store |
| `ops/` | Local `docker-compose.yml` for Redpanda (Kafka) and Postgres (`pgvector`) |
| `docs/` | Milestone 0 research report, architecture spec, decisions log, and progress tracker |

## Quick Start

```bash
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/python.exe -m pytest --cov=contracts --cov=testkit --cov=llm --cov=gateway --cov=bus --cov=knowledge --cov=scanners --cov=graphs --cov=audit
```

## Quality Gates

```bash
.venv/Scripts/ruff.exe check .
.venv/Scripts/mypy.exe contracts testkit llm gateway bus knowledge scanners graphs audit
```

See [docs/progress.md](docs/progress.md) for current milestone status and [docs/architecture.md](docs/architecture.md) for the six-layer design and independence rule.
