# Contributing to Argus

Thank you for contributing to **Argus**!

## Ground Rules
1. **Contracts first:** Never redefine schemas outside `contracts/`. Any contract change requires a `docs/decisions.md` entry and updated tests.
2. **Module independence:** Sibling modules (`llm`, `gateway`, `bus`, `knowledge`, `scanners`, `graphs`, `audit`) may import **only** from `contracts` and `testkit`. Checked automatically by `tests/test_independence.py`.
3. **Never commit secrets:** Never commit `.env`, API keys, bearer tokens, or credentials. Always use environment variables and `.env.example`.
4. **Tests travel with code:** Add unit, best-case, worst-case, and security tests for every behavioral change.

## Before Opening a PR
```bash
.venv/Scripts/python.exe -m pytest --cov=contracts --cov=testkit --cov=llm --cov=gateway --cov=bus --cov=knowledge --cov=scanners --cov=graphs --cov=audit
.venv/Scripts/ruff.exe check .
.venv/Scripts/mypy.exe contracts testkit llm gateway bus knowledge scanners graphs audit
```

See [AGENTS.md](AGENTS.md) and [docs/architecture.md](docs/architecture.md) for full details.
