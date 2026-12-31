# CLAUDE.md — Argus

When asked to set up or use this repo, read and follow [AGENTS.md](AGENTS.md) step by step:
1. Create `.venv` and install `-e ".[dev]"` with `uv`.
2. Copy `.env.example` to `.env` (never commit `.env`).
3. Run `pytest`, `ruff check .`, and `mypy`.
4. Start the MCP server with `python -m gateway`.

Always obey the module independence rule: sibling modules may import **only** from `contracts` and `testkit`.
