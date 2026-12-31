# Contributing to Argus

Argus is open source, and help is welcome: bug reports, new checks, better docs or a typo fix.

Nobody pushes to `main` directly. Every change from a contributor comes in as a pull request, and the maintainer reviews it before it's merged.

## Send a change

1. For anything big, [open an issue](https://github.com/Puneet902/Argus/issues) first, so you don't spend time on something that won't fit.
2. Fork the repository and make a branch in your fork.

   ```bash
   git clone https://github.com/YOUR-NAME/Argus
   cd Argus
   git switch -c my-change
   uv sync --extra dev
   ```

3. Make your change, with a test that fails without it.
4. Run the same checks that GitHub runs:

   ```bash
   uv run ruff check .
   uv run ruff format --check .
   uv run mypy contracts testkit llm gateway bus knowledge scanners graphs audit argus
   uv run pytest
   ```

5. Push to your fork and open a pull request to `main`.

## What happens next

- The maintainer starts the checks on your pull request. They don't run by themselves for outside contributors.
- It can be merged when the checks pass, every review comment is resolved and the maintainer approves it.
- If you push again after an approval, it needs a new one.

## Rules for the code

- **Modules stay apart.** `llm`, `gateway`, `bus`, `knowledge`, `scanners`, `graphs` and `audit` may import only from `contracts` and `testkit`. Only `argus` joins them. A test checks this.
- **Shared types live in `contracts/`.** If you change one, update its tests and add a note to `docs/decisions.md`.
- **No secrets.** Never commit `.env`, keys, tokens or passwords.

[docs/architecture.md](docs/architecture.md) explains how the parts fit together.
