<div align="center">

# 👁️ Argus

### Open-Source Security Trust Layer for AI Coding Agents

**One MCP server** that gives Cursor, Claude Code, Codex, Antigravity, and VS Code Copilot **curated security guidance**, **post-change verification**, **multi-agent coordination**, **shared lessons memory**, and a **tamper-evident SHA-256 audit trail**.

*100% open source · Bring your own API key · No hosted service required*

<p>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img alt="MCP FastMCP" src="https://img.shields.io/badge/MCP-FastMCP-0ea5e9?style=flat-square" />
  <img alt="Kafka" src="https://img.shields.io/badge/Event%20Bus-Kafka%20%7C%20Redpanda-231F20?style=flat-square&logo=apachekafka&logoColor=white" />
  <img alt="LangGraph" src="https://img.shields.io/badge/Workflows-LangGraph%20%2B%20LangChain-10b981?style=flat-square" />
  <img alt="Tests" src="https://img.shields.io/badge/tests-34%20passed%20%7C%2086%25%20cov-22c55e?style=flat-square" />
  <img alt="mypy strict" src="https://img.shields.io/badge/mypy-strict%20passing-6366f1?style=flat-square" />
  <img alt="Rules" src="https://img.shields.io/badge/OWASP%20%2F%20CWE%20rules-120%20curated-f59e0b?style=flat-square" />
</p>

[One-Paste Setup](#-one-paste-setup-any-ai-agent) · [Architecture](#-6-layer-architecture) · [7 MCP Tools](#-the-7-mcp-tools) · [IDE Configs](#-connect-your-editor-mcpjson) · [Security Model](#-threat-model--security-invariants) · [Docs](#-documentation)

</div>

---

## ⚡ One-Paste Setup (Any AI Agent)

Argus is **self-bootstrapping**. You don't need to wait on our servers — clone and run it locally with **your own API key**.

Copy and paste this into **Claude Code, Codex, Cursor, Antigravity, or VS Code Copilot**:

```text
Set up https://github.com/Puneet902/Argus for me.
Read AGENTS.md and CLAUDE.md, install dependencies with uv, copy .env.example to .env,
ask me for my own GROQ_API_KEY (do not commit .env), run the test suite, and connect
the Argus MCP server (python -m gateway).
```

> **Why bring your own key?** Argus stays completely open source and private to you. Your code diffs, rules, audit trail, and LLM usage run directly under your own `GROQ_API_KEY` (or OpenAI / Anthropic / Google / local Ollama key) with zero shared hosting.

---

## 💡 What Is Argus, Really? (Plain-English Example)

Argus is **NOT just a security scanner**. It is the **shared brain, coordination layer, and ground-truth history** for every AI coding agent touching your repository.

Imagine **two developers working on the same repo at the same time**:
- **Developer A** is using **Codex / ChatGPT** on their laptop.
- **Developer B** is using **Claude Code** on their laptop.

Without Argus, their agents are **blind to each other and forgetful across sessions**:
1. Both agents edit `src/auth.py` and collide.
2. One agent ships a change that gets **reverted** because it broke login or introduced a bug.
3. Next week, the other agent (having no memory of that revert) proposes the **exact same broken change** again.
4. When something breaks, nobody has a single ordered record of *which agent did what, which rules it checked, and why it failed*.

**With Argus connected to both agents:**
1. **Before coding:** Both agents ask `get_security_guidance` (curated rules) and `search_lessons` (past reverts & failures so they **never repeat last week's mistake**).
2. **Before editing:** Both call `check_conflicts` and `claim_work`. Developer B's Claude Code immediately gets warned that Developer A's agent is already editing `src/auth.py`.
3. **After coding:** Both call `verify_change` — Argus checks the diff with static scanners + a quoting LLM judge and returns `pass`, `warn`, or `block` quoting the exact lines.
4. **After merge or revert:** `report_outcome` records what happened and extracts a **reusable lesson** (e.g., *"Don't remove token expiry check in `auth.py` — caused revert in PR #42"*).
5. **Anytime:** `get_audit_trail` replays the **complete, tamper-evident story** of the change across all agents.

> **Important note on sync:** Each developer runs Argus with their own `GROQ_API_KEY` (no forced hosting). For **cross-laptop sharing** of claims, lessons, and audit logs across a team, point every developer's `ARGUS_KAFKA_BOOTSTRAP` and `DATABASE_URL` at your team's shared Kafka (Redpanda / Confluent Cloud) and Postgres (`pgvector`) instance.

---

## 🎯 The Four Problems Argus Solves

AI coding agents write code fast — and introduce four recurring risks:

| Pain | Without Argus | With Argus |
| --- | --- | --- |
| **Insecure output** | SQLi, `shell=True`, weak hashes, hardcoded secrets | Agentic RAG serves **120 curated OWASP/CWE rules** before coding |
| **Blind collisions** | Two agents overwrite the same file silently | `claim_work` & `check_conflicts` warn on file & directory overlap |
| **Forgetfulness** | Reverted mistakes repeat next session | `report_outcome` turns reverts into searchable, poison-defended lessons |
| **No trust** | Humans manually re-check every line | Verifier **blocks with verbatim quoted lines** + SHA-256 hash-chained audit |

---

## 🏗 6-Layer Architecture

```mermaid
flowchart LR
    A["AI Coding Agents\n(Cursor · Claude Code · Codex · Antigravity)"] -->|MCP / stdio or HTTP| G["01 · MCP Gateway\nFastMCP · SHA-256 Auth · Rate Limit · Redaction"]
    G -->|Schema-validated events| K["02 · Kafka Event Backbone\n6 ordered topics · Retry · DLT · Replay"]
    K --> W["05 · LangGraph Workers\nGuidance RAG · Verifier · Conflicts · Lessons"]
    K --> AU["06 · Audit Service\nAppend-only SHA-256 Hash Chain"]
    W --> KB["04 · Knowledge & Scanners\n120 Rules · Hybrid BM25+Vector · Semgrep · Gitleaks"]
    W --> LLM["03 · Model Layer\nGroq default · Fallback · Budget Guard"]
    KB --> DB[("Postgres + pgvector\n(or local HybridRuleStore)")]
```

**Core design principles:**
- **Contracts first:** Every event envelope, MCP tool schema, and module interface lives frozen in [`contracts/`](contracts/) using strict Pydantic v2 (`extra="forbid"`).
- **Zero hidden cross-coupling:** Sibling modules (`llm`, `gateway`, `bus`, `knowledge`, `scanners`, `graphs`, `audit`) may import **only** from `contracts` and `testkit` — enforced automatically by [`tests/test_independence.py`](tests/test_independence.py).
- **Works with or without Docker:** Ships with a full `docker-compose.yml` for **Redpanda (Kafka) + Postgres (`pgvector`)** *and* contract-identical local engines (`LocalOrderedEventBus`, `HybridRuleStore`, built-in pattern & secret scanners) so everything runs cleanly out of the box.

---

## 🛠 The 7 MCP Tools

| Tool | When called | What it does | Safety invariant |
| --- | --- | --- | --- |
| `get_security_guidance` | **Before coding** | Agentic RAG LangGraph (`classify → rewrite → retrieve → grade → retry`) | Hard retry cap of **2**; cites rule version & OWASP URL |
| `check_conflicts` | **Before editing** | Checks active file & directory claims from other agents | Blocks `..` traversal, null bytes & absolute paths |
| `claim_work` | **Task start** | Registers intent on paths with TTL expiry | Event-sourced to Kafka with deterministic replay |
| `search_lessons` | **Before coding** | Recency & confidence-weighted search of past reverts | Quarantines poisoned or unverified lessons |
| `verify_change` | **After coding** | Runs static scanners + quoting LLM judge on unified diff | **Drops any LLM finding whose quote isn't verbatim in the diff** |
| `report_outcome` | **After merge/revert** | Deduplicates outcome & extracts a reusable lesson | Flags high-impact auth/crypto/secrets lessons for review |
| `get_audit_trail` | **Anytime** | Replays the ordered event history for a change | Verifies full SHA-256 chain before returning |

---

## 🔌 Connect Your Editor (`mcp.json`)

After setting `GROQ_API_KEY` in `.env`, add Argus to your editor's MCP config:

<details>
<summary><b>Cursor</b> — <code>.cursor/mcp.json</code></summary>

```json
{
  "mcpServers": {
    "argus": {
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "${env:GROQ_API_KEY}",
        "ARGUS_KAFKA_BOOTSTRAP": "localhost:9092"
      }
    }
  }
}
```
</details>

<details>
<summary><b>Claude Code</b> — <code>~/.claude/settings.json</code></summary>

```json
{
  "mcpServers": {
    "argus": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "${GROQ_API_KEY}"
      }
    }
  }
}
```
</details>

<details>
<summary><b>Antigravity</b> — <code>~/.gemini/antigravity/mcp_config.json</code></summary>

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
</details>

<details>
<summary><b>VS Code</b> — <code>.vscode/mcp.json</code></summary>

```json
{
  "servers": {
    "argus": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "gateway"],
      "env": {
        "GROQ_API_KEY": "${env:GROQ_API_KEY}"
      }
    }
  }
}
```
</details>

---

## 🚀 Manual Quick Start

### 1. Clone & install
```bash
git clone https://github.com/Puneet902/Argus.git
cd Argus
uv venv .venv

# Windows
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"

# macOS / Linux
uv pip install --python .venv/bin/python -e ".[dev]"
```

### 2. Add your own API key
```bash
cp .env.example .env
```
Edit `.env` and paste your own `GROQ_API_KEY`. (`.env` is gitignored and never committed.)

**Optional:** swap or add backup providers anytime — `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, or local `Ollama`.

### 3. (Optional) Start Kafka + Postgres (`pgvector`)
```bash
docker compose -f ops/docker-compose.yml up -d
```
- **Redpanda (Kafka-compatible):** `localhost:9092`
- **Postgres + `pgvector`:** `localhost:5432` (auto-applies [`contracts/migrations/001_initial.sql`](contracts/migrations/001_initial.sql))

### 4. Verify & run
```bash
# Run all tests (unit, contract, security, concurrency, stress, eval)
.venv/Scripts/python.exe -m pytest --cov=contracts --cov=testkit --cov=llm --cov=gateway --cov=bus --cov=knowledge --cov=scanners --cov=graphs --cov=audit

# Lint & strict type-check
.venv/Scripts/ruff.exe check .
.venv/Scripts/mypy.exe contracts testkit llm gateway bus knowledge scanners graphs audit

# Start Argus MCP server (stdio)
.venv/Scripts/python.exe -m gateway
```

---

## 🧠 Why Argus Uses Your Groq Key (Even With Claude Code / Codex)

Your external coding agent (Claude Code, Codex, Cursor) **calls** the Argus tools. Argus runs its **own independent LangGraph backend** with fast, low-cost role routing:

| Role | Default model (`groq`) | Fallback | Purpose |
| --- | --- | --- | --- |
| `classifier`, `rewriter`, `grader`, `default` | `openai/gpt-oss-20b` | `qwen/qwen3.8-27b` | Fast task classification, query rewrites & chunk grading |
| `judge`, `lesson` | `openai/gpt-oss-120b` | `gpt-4o-mini` / `qwen/qwen3.8-27b` | High-accuracy quoting diff review & lesson extraction |

Includes exponential backoff retries, automatic structured-JSON schema repair, usage telemetry events (`llm.usage`), and a hard monthly USD `BudgetGuard` (`ARGUS_MONTHLY_BUDGET_USD=25.0`).

---

## 🛡 Threat Model & Security Invariants

| Threat | Defense in Argus |
| --- | --- |
| **Prompt injection in diffs/tasks/lessons** | All untrusted text is wrapped in `<untrusted_data>` tags with closing-tag neutralization + data-only system invariant. Tested against **52 injection payloads**. |
| **LLM hallucinated findings** | Verifier judge automatically **discards** any finding whose `quoted_line` is not verbatim in the added diff lines. |
| **Poisoned lessons** | Rule-weakening & injection patterns trigger `flagged_poison=True`; quarantined lessons are excluded from `search_lessons`. |
| **Leaked credentials** | `gateway/redaction.py` strips AWS keys, GitHub tokens, OpenAI/Groq keys, PEM blocks & bearer tokens from events and error messages. |
| **Stolen / compromised tokens** | `TokenStore` keeps only **SHA-256 hashes** verified with `hmac.compare_digest`, supporting expiry, immediate revocation & rotation. |
| **Path traversal** | `normalize_repo_path()` rejects `..`, null bytes & absolute paths before any claim/conflict check. |
| **Tampered audit logs** | Every event is SHA-256 hash-chained (`prev_hash → record_hash`) in append-only storage; edits, deletes & reorders pinpoint the exact broken index. |
| **Cost runaway / DoS** | Per-token sliding-window rate limiter, 2 MB gateway payload cap, hard retry caps & monthly USD `BudgetGuard`. |

---

## 📁 Repository Layout

```text
Argus/
├── AGENTS.md           # Auto-setup guide for Codex, Cursor, Antigravity & VS Code
├── CLAUDE.md           # Auto-setup pointer for Claude Code
├── contracts/          # Frozen Pydantic v2 schemas, 7 MCP tools, ABCs & SQL migrations
├── testkit/            # In-memory fakes, seeded vuln/safe pairs & 52 injection vectors
├── llm/                # Provider-agnostic ModelRouter, adapters, prompt safety & BudgetGuard
├── gateway/            # FastMCP server (python -m gateway), auth, rate limits & redaction
├── bus/                # KafkaEventBus, LocalOrderedEventBus, DLT consumer & replay tool
├── knowledge/          # 120 curated OWASP/CWE rules + HybridRuleStore (vector + BM25 + RRF)
├── scanners/           # Unified diff parser, built-in analyzers, Semgrep & Gitleaks adapters
├── graphs/             # LangGraph workflows (guidance, verifier, conflicts, lessons)
├── audit/              # SHA-256 hash chain writer, tamper verifier & append-only JSONL store
├── ops/                # Docker Compose (Redpanda + Postgres/pgvector)
├── docs/               # Research report, architecture, decisions log & progress tracker
└── tests/              # Independence, contract, eval, security, concurrency & stress suites
```

---

## ✅ Verified Quality Gates

- **`pytest`:** **34 passed in 3.32s** (**86% total coverage**)
- **`ruff check .`:** All checks passed
- **`mypy --strict`:** Success — zero issues across 41 source files
- **Module independence (`tests/test_independence.py`):** Passing
- **Hybrid search eval:** Top-3 recall **≥ 90%** across 40 labelled questions
- **Verifier eval:** Recall **≥ 85%**, Precision **≥ 80%** on seeded vulnerable vs. safe pairs
- **Audit stress test:** **10,000-record** SHA-256 chain verified + tamper tests passing
- **Live Groq smoke test:** Verified on `openai/gpt-oss-20b` (`~735 ms`, `~$0.000027/call`)

---

## 📚 Documentation

- [AGENTS.md](AGENTS.md) — One-paste setup instructions for AI coding agents
- [docs/research.md](docs/research.md) — Milestone 0 research report & decision matrix
- [docs/architecture.md](docs/architecture.md) — 6-layer system design & independence rule
- [docs/decisions.md](docs/decisions.md) — Architecture Decision Records (ADRs)
- [docs/progress.md](docs/progress.md) — Live milestone tracker (M0–M10 complete)
- [CHANGELOG.md](CHANGELOG.md) — Release history

---

<div align="center">
<sub>Built with Python 3.12 · Pydantic v2 · FastMCP · Apache Kafka · LangChain · LangGraph · Groq</sub>
</div>
