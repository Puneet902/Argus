# Argus Architecture

## Six Layers
1. **MCP Gateway (`gateway/`)** — Stateless MCP server exposing 7 tools over streamable HTTP with hashed bearer token auth, per-token rate limiting, secret redaction, and mandatory event emission per call.
2. **Event Backbone (`bus/`)** — Kafka topics (`argus.agent.events`, `argus.agent.claims`, `argus.agent.findings`, `argus.agent.lessons`, `argus.audit.log`) with schema validation, idempotent delivery, retries, dead-letter topic, and replay.
3. **Model Layer (`llm/`)** — Provider-agnostic LLM adapters (Groq default, OpenAI-compatible, Anthropic, Google, Ollama) with role-based routing, retries, fallback, structured JSON repair, cost tracking, and hard budget cap.
4. **Knowledge & Static Scanners (`knowledge/`, `scanners/`)** — Curated versioned rule base (120+ Python/TypeScript rules), rule search (task topics + BM25, with vectors to settle near-ties), unified diff parser, and static scanners (Semgrep, Gitleaks, dependency audit, plus built-in local engines).
5. **LangGraph Workers (`graphs/`)** — Stateful workflows:
   - `guidance_graph`: classify -> rewrite -> retrieve -> grade -> retry (max 2) -> build cited answer
   - `verifier_graph`: parse diff -> static scan -> retrieve rules -> quoting judge -> decision -> optional human interrupt -> emit finding
   - `lesson_graph`: extract lesson -> quality gate & poisoning defense -> store
   - `conflict`: claim lifecycle & file/directory overlap engine
6. **Audit Service (`audit/`)** — Append-only SHA-256 hash-chained log, tamper verifier reporting exact broken index/record, and ordered per-change replay API.

## Independence Rule
Every module may import **only** from `contracts` and `testkit` (plus standard library and third-party dependencies). Cross-module imports between `gateway`, `llm`, `bus`, `knowledge`, `scanners`, `graphs`, and `audit` are forbidden and verified automatically by `tests/test_independence.py`.

## How it runs today

The `argus` package joins the modules. Every agent starts its own server process, and all of them share one append-only SQLite history in `~/.argus` that fills the event bus and audit store roles. When a Kafka address is set, a background thread (`argus/stream.py`) also copies new entries to Kafka. Postgres is not used by the running program yet.

A team server (`argus serve --team`) runs the same program over HTTP. Every request needs an agent token. Tokens are stored as hashes in the same history.
