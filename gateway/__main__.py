"""Stdio entrypoint for the Argus MCP server (`python -m gateway`).

The gateway may not import its sibling modules, so the real server is looked up through the
`argus.server` entry point that the `argus` package registers when it is installed.
"""

from __future__ import annotations

import sys
from importlib.metadata import entry_points


def main() -> int:
    found = list(entry_points(group="argus.server", name="stdio"))
    if not found:
        # Never fall back to canned answers: a security tool that always says "pass" is worse
        # than one that will not start.
        print(
            "Argus is not installed in this environment. Run: uv pip install -e .", file=sys.stderr
        )
        return 1
    found[0].load()()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
