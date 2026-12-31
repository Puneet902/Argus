# AGENTS.md — Argus Auto-Setup Instructions

If a user pasted this repository URL (`https://github.com/Puneet902/Argus`) into you (Claude Code, Codex, Cursor, Antigravity, or VS Code Copilot), follow these exact steps to install, verify, and connect Argus automatically.

## 1. Clone & Install

```bash
git clone https://github.com/Puneet902/Argus.git
cd Argus
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"   # Windows
# macOS/Linux: uv pip install --python .venv/bin/python -e ".[dev]"
```

## 2. Configure Environment (Never commit `.env`)

Copy `.env.example` to `.env` and set at least `GROQ_API_KEY`:

```bash
cp .env.example .env
```

Default live Groq models configured in `llm/config.py`:
- Fast roles (`classifier`, `rewriter`, `grader`, `default`): `openai/gpt-oss-20b`
- Reasoning roles (`judge`, `lesson`): `openai/gpt-oss-120b`
- Fallback model: `qwen/qwen3.8-27b`

## 3. Optional: Start Local Kafka (Redpanda) + Postgres (`pgvector`)

```bash
docker compose -f ops/docker-compose.yml up -d
```

Without Docker, Argus runs cleanly using its built-in `LocalOrderedEventBus` and `HybridRuleStore`.

## 4. Verify Installation

```bash
.venv/Scripts/python.exe -m pytest        # Windows
# macOS/Linux: .venv/bin/python -m pytest
.venv/Scripts/ruff.exe check .
.venv/Scripts/mypy.exe contracts testkit llm gateway bus knowledge scanners graphs audit
```

## 5. Run the Argus MCP Server

```bash
.venv/Scripts/python.exe -m gateway       # Windows (stdio MCP server)
# macOS/Linux: .venv/bin/python -m gateway
```

Connect your IDE/agent via MCP config (`mcp.json`):

```json
{
  "mcpServers": {
    "argus": {
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "${GROQ_API_KEY}",
        "ARGUS_KAFKA_BOOTSTRAP": "localhost:9092"
      }
    }
  }
}
```

## 6. How to Use the 7 Argus MCP Tools

1. Call `get_security_guidance` **before** writing code.
2. Call `check_conflicts` and `claim_work` **before** editing shared files.
3. Call `search_lessons` **before** starting risky changes.
4. Call `verify_change` **after** writing code (returns `pass`, `warn`, or `block` with quoted evidence).
5. Call `report_outcome` **after** merge, revert, or finding.
6. Call `get_audit_trail` **anytime** to verify the SHA-256 hash chain and replay a change.
7. Call `optimize_context` (`standard` | `concise` | `caveman`) **before** large LLM calls to cut tokens while keeping code blocks verbatim.

## Architecture Rule

Modules (`llm`, `gateway`, `bus`, `knowledge`, `scanners`, `graphs`, `audit`) may import **only** from `contracts` and `testkit`. Enforced by `tests/test_independence.py`.
