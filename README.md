# Argus

> **One-paste setup for any AI coding agent (Claude Code, Codex, Cursor, Antigravity, VS Code):**  
> Paste `https://github.com/Puneet902/Argus` into your agent and say **"Set up Argus"**.  
> The agent automatically reads [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md), installs dependencies, runs the tests, and connects the MCP server (`python -m gateway`).

An MCP server that gives AI coding agents shared security guidance, post-change verification, multi-agent coordination, shared lessons memory, and a tamper-evident audit trail. Built with **Python 3.12**, **Pydantic v2**, **MCP SDK (`FastMCP`)**, **Kafka (`confluent-kafka`)**, **LangChain**, **LangGraph**, and **agentic RAG**.

## Modules

| Module | Purpose |
| --- | --- |
| `contracts/` | Frozen event schemas, 7 MCP tool schemas, ABC interfaces, domain errors, and Postgres/pgvector SQL migrations |
| `testkit/` | In-memory fakes for every interface, deterministic embeddings, seeded vulnerable code snippets, 52 prompt-injection payloads |
| `llm/` | Provider-agnostic LLM layer (Groq default: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` fallback) with routing, retries, JSON repair, prompt framing, and budget guard |
| `gateway/` | Stateless MCP gateway (`python -m gateway`), SHA-256 hashed bearer tokens (rotate/revoke/expiry), rate limiter, secret redaction, mandatory event emission |
| `bus/` | Kafka event backbone (topic setup, idempotent validating producer, consumer base with retry & DLT, replay tool, local ordered bus) |
| `knowledge/` | 120 curated, versioned OWASP/CWE rules for Python & TypeScript, validator, hybrid vector + BM25 + RRF search |
| `scanners/` | Unified diff parser, verbatim quote verifier, built-in pattern & secret scanners, Semgrep & Gitleaks CLI adapters |
| `graphs/` | LangGraph workflows: `GuidanceGraph` (agentic RAG), `VerifierGraph` (static scan + quoting judge), `ClaimManager` (coordination), `LessonsMemory` (poisoning defense) |
| `audit/` | SHA-256 hash-chained audit writer, tamper verifier (edits/deletes/reorders), replay API, append-only JSONL store |
| `ops/` | Local `docker-compose.yml` for Redpanda (Kafka) and Postgres (`pgvector`) |
| `docs/` | Milestone 0 research report, architecture spec, decisions log, and progress tracker |

## Manual Quick Start

```bash
cp .env.example .env    # add GROQ_API_KEY
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/python.exe -m pytest
.venv/Scripts/python.exe -m gateway
```

See [AGENTS.md](AGENTS.md) for full auto-setup instructions and [docs/progress.md](docs/progress.md) for milestone status.
