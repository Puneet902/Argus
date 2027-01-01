# Changelog

All notable changes to **Argus** will be documented in this file.

## [Unreleased]
### Added
- A new website, with one command that sets up Argus for your agent.
- `argus setup <agent>` does the whole setup in one go: it writes the agent's settings, checks every commit, and checks what the agent says. Everything else in your settings files is kept.
- The `argus` package and command: `check`, `hook`, `learn`, `lessons`, `claims`, `log`, `connect` and `serve`.
- All eight MCP tools now do real work. Agents on one computer share claims, lessons and history in SQLite.
- Commit check, GitHub pull request check (`action.yml`), and lessons read from `git revert`.
- More checks: written-in passwords, disabled token checks, string-built SQL, `os.system`, Stripe, Slack and Google keys.
- Team server (`argus serve --team`) with a token for each agent, and `argus team` to manage them.
- Token saving: `argus run` shortens command output, agents are asked for shorter replies, and `argus saved` counts it.
- `verify_change` can read uncommitted changes itself, so agents no longer type out the diff.
- `argus claims --release` to free files after an agent crashes.
- Proof that tests passed: `argus run` records test results with a fingerprint of the code, and every check says whether they passed on exactly this code.
- Warns when a change removes, skips or empties tests, hides errors or switches off checks.
- Looks up newly added packages on PyPI and npm. Made-up names are blocked and brand-new packages get a warning.
- `argus watch` follows every agent live. With `ARGUS_KAFKA_BOOTSTRAP` set, events also stream to Kafka, so you can watch every computer and connect your own tools.
- 17 more checks: string-built SQL in any variable and in JavaScript, Go, Java and PHP, web input used as a path, address, command or template, guessable tokens, open CORS, switched-off server checks, database passwords in addresses, and more.
- `argus hook claude-code` and `argus hook codex` check every claim in an agent's "done" message against the code, Git and recorded test runs. `argus truth` does it for any text, and the GitHub action for pull request descriptions.
- The same check for Antigravity, with `argus hook antigravity`.
- `plan_project`: from an idea in one sentence to questions, security needs, tests and launch checks.
- `argus audit` reads a whole project before launch.
- Checks for the mistakes behind 20 well-known attacks, from forged SAML logins and mixed JWT keys to request smuggling and WebSocket hijacking, in code and in package files.
- `argus score --share` and `--combine` compare agents across people, with numbers only.
- A benchmark with questions written by another AI, in `benchmarks/`.
- Checks for login cookies that scripts can read, guessable codes, secrets as a fallback, and request values that travel through a variable.
- Everyday token saving: in Claude Code and Antigravity, long logs, search results and lock files in a diff are shortened by themselves, and replies are shorter in normal chats too. Files an agent reads stay whole. `ARGUS_OUTPUT=full` turns it off.
- A loop detector for Claude Code and Antigravity: an agent that keeps running the same failing command is told to stop and think, and a repeat run with no file changed is stopped once.
- `argus saved --page` shows what you saved, day by day and by project. Claude Code also shows it after each answer.
- `argus secure` checks if an app is safe to put online: code, known holes in packages (from osv.dev), keys left in old commits, and setup. It explains each problem in plain words, remembers what was fixed, and makes a report. Connected agents run it before launch.
- The installers let your terminal find the `argus` command.
- Savings no longer count output that the agent would have cut down by itself. Older entries are corrected too.
- `argus score` shows how often each agent tells the truth, and `--html` saves a report.
### Fixed
- `argus run` treated passing tests with "fail" or "error" in their name as problems, and kept thousands of tokens.
- `get_security_guidance` often returned rules that had nothing to do with the task. It now understands everyday wording, and returns nothing when no rule fits.
- The Kafka client reported success for events that were never delivered.
- Unsafe code split over several lines was missed.
- Stripe and Slack keys, login tokens and database passwords were not removed before text went to the AI reviewer.
- Code examples in Markdown and text files blocked commits.
- `argus connect codex` printed JSON, which Codex can't read. It now prints TOML.
- `.gitattributes` could hide code from the commit check.
- One very long line could freeze a check for 20 seconds.
- The monthly AI limit ignored its setting and started again in every session.
- A damaged history file caused a crash. It now says what to do.
- A dead AI provider was retried at every step, and the reason was hidden.
- A long-running server kept every guidance request in memory.
- `python -m gateway` served canned answers, so every change passed.
- A crashed scanner, a diff without headers, or an odd line break could look like a pass.
- `claim_work` accepted another agent's claim id. Claiming a folder did not cover the files in it.
- False alarms on `model.eval()`, long names containing `sk-`, and hashes marked as not for security.
### Changed
- MCP answers leave out empty and internal fields. The audit trail is still complete.
- Secrets are removed from prompts before they are sent to an AI provider.

## [0.1.0] - 2026-12-31
### Added
- Milestone 0: Research report, architecture spec, decisions log, and progress tracker.
- Milestone 1: Frozen contracts (event schemas, 7 MCP tool schemas, ABC interfaces, SQL migrations), in-memory testkit fakes, fixtures, and seeded vulnerability set.
- Milestone 2: MCP gateway with hashed bearer token auth, rate limiting, event emission, and provider-agnostic LLM layer with routing, fallback, retries, and budget guard.
- Milestone 3: Kafka event backbone (topic setup, idempotent validating producer, consumer base with retry & DLT, replay tool).
- Milestone 4: Curated security knowledge base (120+ rules for Python & TypeScript), validator, ingestion, and hybrid search (vector + BM25 + RRF).
- Milestone 5: Agentic RAG `get_security_guidance` LangGraph workflow (classifier, rewriter, retriever, grader, retry loop, answer builder).
- Milestone 6: Change verifier LangGraph workflow (unified diff parser, static scanners, quoting LLM judge, decision node, human interrupt).
- Milestone 7: Multi-agent coordination (`claim_work`, `check_conflicts`, claim state builder).
- Milestone 8: Shared lessons memory (`report_outcome`, lesson extraction, quality gate, poisoning defense, `search_lessons`).
- Milestone 9: Tamper-evident SHA-256 hash-chained audit trail, verifier, replay API, and append-only store.
- Milestone 10: Prompt injection defense library (50+ vectors), secret redaction, token rotation/revocation, rate limits.
