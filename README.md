<div align="center">

<a href="https://argus-dashboard-omega.vercel.app"><img src="docs/images/argus.gif" width="900" alt="Argus, an orange guard dog, eats a file with a password in it before a robot can hand it over"></a>

<h1>Argus</h1>

**Your AI agent says it's done. Argus checks.**

[![CI](https://github.com/Puneet902/Argus/actions/workflows/ci.yml/badge.svg)](https://github.com/Puneet902/Argus/actions/workflows/ci.yml) [![MIT license](https://img.shields.io/badge/license-MIT-f58b3a?style=flat-square&labelColor=241b2c)](LICENSE) ![Python 3.12](https://img.shields.io/badge/python-3.12-6c95ff?style=flat-square&labelColor=241b2c&logo=python&logoColor=white) ![Works with MCP](https://img.shields.io/badge/works_with-MCP-bba6ff?style=flat-square&labelColor=241b2c)

[Website](https://argus-dashboard-omega.vercel.app) &nbsp;|&nbsp; [Get started](#get-started) &nbsp;|&nbsp; [Commands](#commands) &nbsp;|&nbsp; [Contribute](#contribute) &nbsp;|&nbsp; [Limits](#what-it-cant-do-yet) &nbsp;|&nbsp; [Architecture](docs/architecture.md)

</div>

AI coding agents write code fast, but they don't know your security rules, they can't see what other agents are doing, and they forget yesterday's mistakes. Argus is one free program on your computer that they all ask first. It works with Claude Code, Codex, Cursor, VS Code and anything else that supports MCP.

## Watch him work

<table>
<tr>
<td width="42%">

### He catches bad code

Unsafe code, passwords and made-up packages are stopped before the commit, with the exact line and the reason.

</td>
<td><img src="docs/images/catch.png" alt="Argus blocks a commit in app/orders.py, line 14, because the SQL is built from a string, and shows a safe version"></td>
</tr>
<tr>
<td width="42%">

### He catches lies

"I updated pay.py, added 3 tests, and they all pass." Argus checks each part, and sends the agent back if it isn't true.

</td>
<td><img src="docs/images/prove.png" alt="An agent says it updated pay.py and added 3 passing tests. Argus finds that none of it is true, sends it back, and checks again"></td>
</tr>
<tr>
<td width="42%">

### He remembers

When you undo a change with `git revert`, Argus keeps the reason and warns the next agent that tries it again.

</td>
<td><img src="docs/images/remember.png" alt="An agent wants to retry failed payments. Argus warns that this was undone because some customers paid twice"></td>
</tr>
</table>

## Does it work?

Google's Gemini wrote the questions, and Argus saw them for the first time in the test:

| | |
| --- | --- |
| False "done" messages caught | **53 of 56** |
| Honest messages wrongly accused | **0 of 40** |
| Unsafe code found, without AI | **25 of 36** |
| Safe code wrongly accused | **1 of 36** |
| Tokens left from a log of 402 tests | **361 of 8,484** |

[See the questions, the misses and how to run it](benchmarks/README.md).

## Get started

You need [uv](https://docs.astral.sh/uv/) and Git. The built-in checks need no account or key.

**1. Install Argus**

```bash
uv tool install git+https://github.com/Puneet902/Argus
uv tool update-shell   # lets your terminal find `argus`
```

Then open a new terminal.

**2. Set it up in your project**

```bash
argus setup claude-code   # or codex, antigravity, cursor, vscode
```

That connects your agent, checks every commit and, for Claude Code, Codex and Antigravity, checks what the agent tells you. Your other settings are kept. Restart the agent afterwards.

You can also do it in parts: `argus hook` for commits, `argus hook claude-code` for what the agent says, and `argus connect claude-code` to print the settings and paste them in yourself.

> [!TIP]
> Or let your agent do it. Paste this into its chat, with your agent's name at the end of the second command:
>
> ```text
> Please set up Argus in this project. It's an open-source tool that checks the work of coding agents: https://github.com/Puneet902/Argus
>
> 1. Read the README there and tell me in a few lines what the setup will change.
> 2. When I say yes, run these commands in this project's folder:
>    uv tool install --upgrade git+https://github.com/Puneet902/Argus
>    uv tool update-shell
>    argus setup claude-code
> 3. Show me what they printed, and remind me to restart you.
>
> If uv is missing, help me install it from https://docs.astral.sh/uv first. If argus isn't found, it's in the folder that "uv tool dir --bin" prints.
> ```

## What he does all day

| Problem | What Argus does |
| --- | --- |
| You have an idea, but don't know what it needs | Gives your agent the security needs, tests and launch checks you didn't mention |
| An agent writes unsafe code or a password | Blocks the commit or pull request and points to the line |
| An agent says "done, tests added, all passing" | Checks each claim, and sends the agent back if it isn't true |
| You don't know which agent to trust | Keeps a truth score for each one |
| An agent deletes, skips or empties a failing test, or hides errors | Warns you, with the name of the test |
| An agent adds a package that doesn't exist | Looks the name up on PyPI or npm, and blocks it |
| A project is about to go live | Reads all of it once, and lists what to fix first |
| Two agents want the same file | The second one is told who has it and until when |
| An agent repeats a change you already undid | Reads your `git revert` history and warns the next agent |
| Agents burn tokens on long output and long replies | Shortens both, and keeps errors, code and warnings whole |
| Nobody knows which agent did what | Keeps a linked history that shows if an entry was changed |

The commit and pull request checks run by themselves, so they still work when an agent forgets to ask.

## More tricks

Click one to open it.

<details>
<summary><b>Check pull requests on GitHub</b></summary>
<br>

```yaml
# .github/workflows/argus.yml
name: Argus
on: pull_request
permissions:
  contents: read
jobs:
  argus:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Puneet902/Argus@main
```

</details>

<details>
<summary><b>Go from an idea to a finished project</b></summary>
<br>

Tell your agent what you want, in one sentence. Once Argus is connected, the agent asks it for a plan first:

> I want a website where my mom can sell her paintings.

Argus sees that this needs payments and accounts, even though you said neither. Your agent gets two or three questions for you, what to build safely, which tests to write, and what to check before launch. When it's finished, this reads the whole project once:

```bash
argus audit --idea "a website to sell paintings"
```

It looks for unsafe code, passwords in the code, a `.env` file in Git, missing tests, sign-in without a limit on tries, missing security headers and more. List files to skip in `.argusignore`.

It knows nine common areas, such as payments, uploads and AI. It finds common mistakes and doesn't replace a security review by a person.

</details>

<details>
<summary><b>Compare agents with your friends</b></summary>
<br>

```bash
argus score --share asha                                  # you, and each friend
argus score --combine score-asha.json score-ravi.json     # one of you
```

The file holds only numbers: no code, messages, file names or project names. Look at it before you send it.

</details>

<details>
<summary><b>Check if your agent tells the truth</b></summary>
<br>

`argus hook claude-code`, `codex` or `antigravity` checks every "I'm done" message. Argus notes how your files looked when the session started, then compares each claim with what really changed:

| The agent says | Argus looks at |
| --- | --- |
| "All tests pass" | Recorded test runs on exactly this code, and whether tests were removed or skipped |
| "I added 3 tests" | New tests in the change |
| "I updated `pay.py`", "I deleted it" | The files |
| "I only changed `pay.py`", "I didn't touch the tests" | Everything else that changed |
| "Committed", "Pushed" | Git |

If something is false, or a test result can't be confirmed, the agent gets the facts once and can put it right. After that, you get the warning. No AI is used, so a true answer costs no tokens.

```bash
argus score          # which agent tells the truth
argus score --html   # a report page you can share
argus truth --file message.txt --base main   # check any text yourself
```

On GitHub, the Argus action also compares the pull request description with the change. Those are warnings.

What it can't do: it reads English, and only claims like the ones above. "The bug is fixed" can't be checked this way. Files that you or another agent change during the session count too. For test results, the tests must run through `argus run`. The score counts first answers, and claims nobody could prove count against it.

</details>

<details>
<summary><b>Ask for proof that tests passed</b></summary>
<br>

When tests run through `argus run`, Argus saves the result together with a fingerprint of every file in the project. The next `argus check`, commit or `verify_change` compares that with the code in front of it:

```text
Proof: `pytest -q` passed on exactly this code.
No proof: the code changed after the last test run (shop.py). Run `argus run -- pytest -q` again.
`pytest -q` FAILED on exactly this code.
```

A failed run turns the result into a warning. It doesn't block, so you can still save unfinished work. Editing Markdown notes or pictures doesn't cancel the proof, but any other file does.

What it can't tell you: whether the tests are any good, or whether files that Git ignores were different. The command is always shown, so you can see if only some tests ran. Proof stays on the computer where the tests ran, so the GitHub check doesn't show it. An agent that can run any command on your computer could also fake a record on purpose. This catches agents that forget or guess.

</details>

<details>
<summary><b>Catch cheating and made-up packages</b></summary>
<br>

These run with every check, with nothing to set up.

- **Known attacks** get their own checks, in your code and in your package files. [See the list](#attacks-he-knows).
- **Shortcuts** are warnings, because sometimes they're right: tests removed, skipped or emptied, checks that can never fail, errors caught and thrown away, and linters switched off. A test that moved to another file isn't reported.
- **New packages** in `requirements*.txt`, `pyproject.toml` and `package.json` are looked up on PyPI or npm. A name that doesn't exist blocks the change. A package less than 30 days old is a warning. If you're offline, Argus says it couldn't look.

The lookup sends only the names of newly added packages, as installing them would. It's skipped when your project uses a private package server, and `ARGUS_PACKAGES=off` turns it off.

</details>

<details>
<summary><b>Check if your app is safe to launch</b></summary>
<br>

You don't have to know security to use this. Ask your agent "is my app safe to put online?", or run `argus secure --page`. It looks in four places:

- **Your code**, for the mistakes attackers use most.
- **The packages you use**, for known security holes, with the version that fixes them.
- **Old commits**, for passwords and keys that were deleted but can still be read.
- **How it's set up**, such as no limit on password tries, or no tests.

Each problem says what could happen and how to fix it. Your agent fixes them and runs the check again, and the report shows what was found and what is fixed.

To look up packages, their names and versions are sent to [osv.dev](https://osv.dev), a public database of security problems. Nothing else leaves your computer. `--offline` or `ARGUS_PACKAGES=off` turns it off, and it's skipped if your project uses a private package server.

This is not a penetration test: Argus doesn't attack the running app. Before you take payments or store private data, have that done too, by a security tester or with a tool such as [OWASP ZAP](https://www.zaproxy.org).

</details>

<details>
<summary><b>Spend fewer tokens</b></summary>
<br>

This works all day, in normal chats too, as soon as an agent is connected:

- **Every command.** In Claude Code and Antigravity, Argus shortens long logs, search results and lock files in a diff before the agent reads them. Nobody has to type anything. Files the agent asks to read always stay whole, and so does any command Argus isn't sure about. The full output is saved, and the agent is told where. `ARGUS_OUTPUT=full` turns it off.
- **Tests, builds and installs.** Agents are told to run tests, builds and installs through `argus run -- <command>`. It keeps the start, the end and the lines around each error, saves the full output to a file, and returns the same exit code. A run of 402 tests with 2 failures went from about 8,500 tokens to 361, with both failures intact.
- **Going in circles.** In Claude Code and Antigravity, when the same command fails the same way three times, the agent is told to stop and find the cause. If it runs it again without changing a file, that run is stopped once. The next try always goes through. `ARGUS_LOOPS=off` turns it off.
- **Replies.** Agents are asked to give the result first and skip the small talk, but never to shorten code, commands, errors or warnings. In Antigravity, four everyday questions got answers 72% shorter. With `gpt-oss-120b`, six coding questions got answers 74% shorter, and each still contained the expected fix. Those are small tests, and other models will differ. Set `ARGUS_REPLIES=normal` to turn it off.
- **Checks.** `verify_change` reads your changes from disk, so the agent doesn't type the whole diff out again.

Already using Argus? Run `argus setup <agent>` again to switch this on. `argus saved --page` opens a page with what you saved, day by day. Add `--all` for every project, or `--price 3` if you pay $3 per million tokens. In Claude Code you also see it after each answer. Argus's own instructions and tools cost an agent about 1,800 tokens per session.

</details>

<details>
<summary><b>Watch your agents live, with Kafka if you want it</b></summary>
<br>

`argus watch` prints what every agent on this computer does, as it happens:

```text
14:02:11  acme/shop  codex-4f1a02  reserved src/auth.py
14:03:40  acme/shop  command-line  BLOCKED tree-caaac0b5ae14  (src/auth.py:12 PY-SQLI)
```

`--blocked` shows only blocked changes, and `--json` prints full events for another program.

**With Kafka (optional)**, you see every computer in one place, and your own tools can listen: a chat alert when something is blocked, a dashboard, or long-term storage. Add the address to `~/.argus/.env` on each computer or on the team server:

```bash
ARGUS_KAFKA_BOOTSTRAP=your-kafka:9092
# Only if it needs a login, such as Confluent Cloud:
ARGUS_KAFKA_USERNAME=...
ARGUS_KAFKA_PASSWORD=...
```

- Events are sent in the background while an Argus server is running. If Kafka is down, agents carry on, and the events are sent later.
- Checks, test results, reservations and lessons are sent, with file names, test commands and the text of lessons. Your code, changes and tokens are not.
- After a crash an event can arrive twice. Use `event_id` to skip repeats.
- Kafka only carries events out. To share reservations and lessons between computers, use the team server above.

</details>

<details>
<summary><b>Share it with your team</b></summary>
<br>

By default Argus runs on one computer. To let everyone's agents share claims, lessons and history, run one server that they can all reach:

```bash
argus team --add asha-claude      # prints a token, once; give every agent its own
argus serve --team --host 0.0.0.0 --port 8300
```

Then each person prints their settings and sets `ARGUS_TOKEN` to their own token:

```bash
argus connect claude-code --url http://your-server:8300/mcp
```

Traffic isn't encrypted by itself, so use a private network or put HTTPS in front. `argus team --remove asha-claude` cuts someone off at once. On a team server, use the full `owner/name` for `repo`.

</details>

<details>
<summary><b>Add an AI reviewer</b></summary>
<br>

Fixed patterns miss problems such as "anyone can read any order". With your own [Groq](https://console.groq.com) key, an AI model also reads each change that an agent sends to `verify_change`. Put the key in `~/.argus/.env`:

```bash
GROQ_API_KEY=your_key
```

This sends the task text and the first 8,000 characters of the change to Groq. Known kinds of secret are removed first. Anything the AI reports is dropped unless it quotes a line that is really in the change. Commit checks never use it unless you run `argus check --ai`. Set `ARGUS_AI=off` to turn it off everywhere. Argus stops using AI for the month once its estimated cost reaches `ARGUS_MONTHLY_BUDGET_USD` (25 if you don't set it).

</details>

## Commands

| Command | What it does |
| --- | --- |
| `argus check` | Checks what you are about to commit. `--base main` checks a whole branch |
| `argus setup claude-code` | Connects your agent and switches on every check |
| `argus hook` | Checks every commit. `--remove` undoes it |
| `argus hook claude-code` | Checks what the agent says when it's done. Also for `codex` and `antigravity` |
| `argus audit` | Reads the whole project before launch |
| `argus secure` | The full security check before launch, in plain words. `--page` opens the report |
| `argus truth` | Checks if a message matches the change |
| `argus score` | Shows which agent tells the truth. `--html` saves a report, `--share` and `--combine` compare people |
| `argus learn` | Reads lessons from reverted commits now (agents trigger this when they search) |
| `argus lessons` | Lists lessons. `--approve ID` shows a sensitive one to agents |
| `argus claims` | Shows who has reserved which files. `--release ID` frees them after a crash |
| `argus log` | Shows the history and whether it was altered |
| `argus run -- pytest` | Runs any command, shortens its output, and remembers whether tests passed |
| `argus saved` | Shows about how many tokens Argus saved here. `--page` opens it in your browser |
| `argus watch` | Shows what agents do, live |
| `argus connect` | Prints MCP settings |
| `argus team` | Adds, removes or lists agents on a team server |
| `argus serve` | Starts the MCP server. `--team` serves a whole team |

If a check is wrong, add `argus: allow RULE-ID` in a comment on that line. It becomes a warning, so it stays visible.

<details>
<summary><b>The nine MCP tools your agent gets</b></summary>
<br>

| Tool | When | Result |
| --- | --- | --- |
| `plan_project` | You describe an idea | Questions, security needs, tests and launch checks |
| `get_security_guidance` | Before coding | The rules that apply, out of 120 |
| `search_lessons` | Before coding | Past reverts and failures in this repo |
| `check_conflicts` | Before editing | Who is working on these files |
| `claim_work` | Before editing | Reserves files, or says who has them |
| `verify_change` | Before committing | `pass`, `warn` or `block`, with the line and reason |
| `report_outcome` | After a merge, revert or failure | Saves a lesson |
| `get_audit_trail` | Any time | Every recorded step for a change |
| `optimize_context` | Any time | Shorter text, with code blocks unchanged |

</details>

## How a change gets checked

```mermaid
flowchart LR
    A[Your agent<br>writes code] --> B{Argus checks}
    B --> C[Unsafe code<br>and passwords]
    B --> D[New packages]
    B --> E[Weakened tests]
    B --> F[Proof that<br>tests passed]
    C & D & E & F --> G{Result}
    G -->|pass or warn| H[Commit]
    G -->|block| A
```

## Attacks he knows

Argus doesn't attack your app. He looks for the mistake in your code that makes the attack possible.

| Attack | What he looks for |
| --- | --- |
| HTTP/2 rapid reset | Old versions of Node, Go, Netty, Tomcat and Jetty, and nginx limits set too high |
| Login with a 52-character username | bcrypt used on more than the password |
| Forged SAML login | Unsigned logins accepted, SAML read by hand, old SAML packages |
| Someone else's Microsoft email | Users looked up by the email in a Microsoft login |
| Guessing 2FA codes with GraphQL aliases | GraphQL servers with no alias or cost limit |
| Using a 2FA code twice | Codes checked without remembering the last one |
| Freezing the server with a regex | Patterns that repeat a repeat, or that a visitor chooses |
| A login token signed with your public key | HS and RS algorithms mixed, no algorithm list, old JWT packages |
| Request smuggling | Loose HTTP parsing, two lengths on one message, old Gunicorn and h11 |
| Cache and reset-link poisoning | `X-Forwarded-Host` or `Host` trusted |
| Getting past a rate limit | `X-Forwarded-For` trusted from anyone |
| Reading past row level security | SQL views without `security_invoker` |
| Guessing `Math.random()` tokens | Guessable numbers in tokens, codes and passwords |
| Guessing a token by timing | Secrets compared with `==` |
| Padding oracle | CBC with nothing that notices changes, and ECB |
| Prototype pollution | Merging what a visitor sends into your objects |
| Code in templates | A visitor's text used as the template |
| Reading files with XXE | XML parsers that load outside files |
| WebSocket hijacking | WebSocket servers that never check the origin |
| Copying a username in Unicode | Names lower-cased without being normalized |

Code that is wrong by itself blocks the commit. When something seems to be *missing*, you get a warning, because it may be in another file. Some of these also depend on your proxy or hosting, which Argus can't see, so a clean result doesn't prove that an attack fails.

## What it can't do yet

- **A team server doesn't read Git.** Lessons from `git revert` are found only when Argus runs inside your project. On a team server, agents record them with `report_outcome`.
- **It won't find everything.** The built-in checks look for common mistakes, mostly in Python, JavaScript and TypeScript, plus string-built SQL in Go, Java and PHP. They read one statement at a time, so they can't see that a value checked in one place is unsafe in another, or that a page shows data to the wrong person. Keep reviewing your code.
- **Reservations are advice.** Argus tells an agent that a file is taken. It can't lock the file.
- **The hook can be skipped** with `git commit --no-verify`. Make the GitHub check required if that matters to you.
- **The history shows changed entries**, but someone who can edit the file could rebuild all of it.

The repository also has a Postgres schema. The program doesn't use it yet.

<details>
<summary><b>How it's built</b></summary>
<br>

Python 3.12, Pydantic, the MCP SDK, LangGraph and SQLite. Each module may import only `contracts` and `testkit`, which a test enforces. The `argus` package is the one place that joins them.

```text
argus/       the program: command line, server, shared history, Git
gateway/     MCP tools, tokens, rate limits, secret removal
graphs/      the guidance, checking, claims and lessons workflows
scanners/    built-in code and secret checks
knowledge/   the 120 rules and rule search
llm/         AI providers, retries and budget
audit/       the linked history
contracts/   shared data types
```

See [docs/architecture.md](docs/architecture.md) for more. To work on Argus itself, follow [AGENTS.md](AGENTS.md).

</details>

## Contribute

Argus is open source, and pull requests are welcome. Fork it, make your change and open a pull request. The maintainer reviews each one before it reaches `main`. [CONTRIBUTING.md](CONTRIBUTING.md) shows the steps.

Found a bug or have an idea? [Open an issue](https://github.com/Puneet902/Argus/issues).

## License

[MIT](LICENSE). Free to use, change and share.
