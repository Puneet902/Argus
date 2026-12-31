# Argus Decisions Log

| ID | Date | Decision | Options Considered | Reason |
| --- | --- | --- | --- | --- |
| D-001 | 2026-12-31 | Use `uv` with Python 3.12 and `pyproject.toml` monorepo | Poetry, pip-tools, multi-repo | Fast dependency resolution, single lock/config, clean CI. |
| D-002 | 2026-12-31 | Freeze all event & tool schemas in `contracts/` with Pydantic v2 (`extra="forbid"`) | Marshmallow, dataclasses, raw JSON Schema | Strict validation + automatic JSON Schema export for MCP tools. |
| D-003 | 2026-12-31 | Include built-in local secret/pattern scanners alongside Semgrep/Gitleaks CLI adapters | CLI adapters only | Allows deterministic, zero-binary security testing in CI/local dev while preserving real CLI integration. |
| D-004 | 2026-12-31 | Use deterministic hash-bag embedding fallback in tests/local hybrid search | Requiring GPU/API for tests | Enables fast, reproducible, offline retrieval testing while keeping the frozen `VectorStore` interface compatible with `pgvector`. |
| D-005 | 2026-12-31 | Enforce strict quoting rule in verifier judge | Free-text LLM opinions | Any LLM finding whose `quoted_line` is not verbatim in the diff is automatically discarded, cutting hallucinations and false positives. |
| D-006 | 2026-12-31 | Enforce module independence via AST import test (`tests/test_independence.py`) | Manual review | Guarantees no module imports another sibling module; only `contracts` and `testkit` are shared. |
| D-007 | 2026-12-31 | Normalize all file paths before claim/conflict checks and reject `..` traversal | Raw string equality | Prevents path-trick bypasses across Windows/POSIX and mixed-case paths. |
| D-008 | 2026-12-31 | Join the modules in one `argus` package, found by the gateway through an entry point | Imports inside `gateway`, a merged package | Keeps the independence rule intact and never falls back to canned answers. |
| D-009 | 2026-12-31 | Keep one append-only SQLite history and replay claims and lessons from it | Kafka by default, separate tables | Works with no extra services, is safe across processes, and the answers always match the history. |
| D-010 | 2026-12-31 | Enforce with a Git hook and GitHub check, not only MCP tools | MCP tools only | Agents forget to call tools; commits and pull requests always happen. |
| D-011 | 2026-12-31 | Stream the SQLite history to Kafka from a background thread, with a saved position and one sender per computer | Writing to Kafka during each tool call, Kafka as the main store | Agents never wait for Kafka, nothing is lost while it is down, and Argus still works without it |
| D-012 | 2026-12-31 | Tie test results to a Git tree id of all files, and warn instead of block | Trusting the agent's word, running the tests on every commit | Exact, quick, and never stops someone from saving unfinished work |
| D-013 | 2026-12-31 | Check an agent's claims with fixed patterns against a fingerprint from the session's start | Asking an AI model to judge, reading the agent's transcript | No token cost, same answer every time, and works for Claude Code, Codex and pull requests alike |
| D-014 | 2026-12-31 | Map everyday wording to rule topics, and let shared words outrank hashed vectors | Tuning the vector weights, requiring an AI key | Hashed vectors are mostly chance for short questions, and this works offline |
| D-015 | 2026-12-31 | Benchmark with questions from another AI, and run the final set once | Questions written by us | We also wrote the checks, so our own questions would be too easy |
| D-016 | 2026-12-31 | Plan from a fixed list of nine areas, and let the agent do the design | An AI planner of our own | The agent already designs well. What it leaves out is security and tests |
