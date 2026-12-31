# AGENTS.md: set up Argus

If someone gave you `https://github.com/Puneet902/Argus`, follow these steps to install Argus and connect it to yourself.

## 1. Install

```bash
git clone https://github.com/Puneet902/Argus.git
cd Argus
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"   # Windows
# macOS/Linux: uv pip install --python .venv/bin/python -e ".[dev]"
```

## 2. Environment (never commit `.env`)

```bash
cp .env.example .env
```

Argus works without a key. For the AI reviewer, ask the user to put their own `GROQ_API_KEY` in `.env` themselves. Tell them that changes sent to `verify_change` then go to Groq.

## 3. Verify

```bash
.venv/Scripts/python.exe -m pytest        # macOS/Linux: .venv/bin/python -m pytest
.venv/Scripts/ruff.exe check .
.venv/Scripts/mypy.exe contracts testkit llm gateway bus knowledge scanners graphs audit argus
```

## 4. Connect

Print the settings, using your own name (`claude-code`, `codex`, `cursor`, `vscode`, `antigravity`):

```bash
.venv/Scripts/argus.exe connect claude-code   # macOS/Linux: .venv/bin/argus connect claude-code
```

Add them to your MCP file **in the user's project** (`.mcp.json` for Claude Code, `.cursor/mcp.json`, `.vscode/mcp.json`). For Codex it is `~/.codex/config.toml`. Keep any servers already there. Save the file as UTF-8 without a byte order mark: in Windows PowerShell 5.1, `>` and `Out-File` add one, and Antigravity then loads no tools at all. The settings start `python -m argus serve`; `python -m gateway` starts the same server.

The server must start in the user's project folder, because that is how it knows which repository it is in.

## 5. Turn on the commit check

In the user's project, run `argus hook` with the full path to the program from step 1. If the project already has a pre-commit hook, Argus leaves it alone and prints the line to add.

If you are Claude Code, Codex or Antigravity, also run `argus hook claude-code`, `argus hook codex` or `argus hook antigravity` there. When you say you're done, Argus then compares your message with the code, Git and recorded test runs. It writes to `.claude/settings.local.json`, `.codex/hooks.json` or `.agents/hooks.json`, which must stay out of Git. Ask the user first, because it changes their agent's settings.

## 6. Use the tools

When the user describes an idea or a big feature, call `plan_project` first. Before a project goes live, run `argus audit`.

1. Before writing code: `get_security_guidance` and `search_lessons`.
2. Before editing files: `claim_work`. If `released` is true, somebody else has the file. Do something else or ask the user.
3. Before committing: `verify_change`. Leave `diff` empty and Argus reads your uncommitted changes itself. On a team server, pass the output of `git diff`. Fix what it blocks and call it again.
   Never delete, skip or weaken a test to make a check pass. If a test really has to go, tell the user why.
4. When done: `claim_work` with `release=true`.
5. After a merge, revert, failed test or security problem: `report_outcome`, and say why.
6. `check_conflicts`, `get_audit_trail` and `optimize_context` are there when you need them.

Run tests, builds and installs as `argus run -- <command>`. You get the start, the end and every error it recognises, plus a path to the full output. The exit code is unchanged. Test runs are also recorded as proof, so run them after your last edit.

Use the same `repo` name every time: `owner/name` from the Git remote.

## Architecture rule

Sibling modules (`llm`, `gateway`, `bus`, `knowledge`, `scanners`, `graphs`, `audit`) may import **only** from `contracts` and `testkit`. `tests/test_independence.py` enforces it. Code that joins modules belongs in `argus/`.
