"""Connects Argus to a coding agent by writing the agent's own settings file.

Everything else in the file is kept. A file Argus can't read is left alone.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

from argus.gitrepo import GitError

AGENTS = ("claude-code", "codex", "antigravity", "cursor", "vscode")
_CODEX_BLOCK = re.compile(
    r"^\[mcp_servers\.argus(?:\.[^\]]*)?\][^\n]*\n(?:(?!\[)[^\n]*(?:\n|\Z))*", re.M
)


def entry(agent: str, url: str | None = None) -> dict[str, Any]:
    if url:
        variable = "${ARGUS_TOKEN}" if agent == "claude-code" else "${env:ARGUS_TOKEN}"
        return {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {variable}"}}
    return {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-P", "-m", "argus", "serve"],
        "env": {"ARGUS_AGENT_ID": agent},
    }


def codex_block(url: str | None = None) -> str:
    """Codex reads TOML. Its strings follow the same escaping rules as JSON."""
    if url:
        return (
            f"[mcp_servers.argus]\nurl = {json.dumps(url, ensure_ascii=False)}\n"
            'bearer_token_env_var = "ARGUS_TOKEN"'
        )
    return (
        f"[mcp_servers.argus]\ncommand = {json.dumps(sys.executable, ensure_ascii=False)}\n"
        'args = ["-P", "-m", "argus", "serve"]\nenv = { ARGUS_AGENT_ID = "codex" }'
    )


def settings_path(root: Path, agent: str) -> Path:
    if agent == "codex":
        return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if agent == "antigravity":
        gemini = Path.home() / ".gemini"
        # Newer versions moved their settings here from the antigravity folder.
        folder = "config" if (gemini / "config").is_dir() else "antigravity"
        return gemini / folder / "mcp_config.json"
    names = {"claude-code": ".mcp.json", "cursor": ".cursor/mcp.json", "vscode": ".vscode/mcp.json"}
    return root / names[agent]


def connect(root: Path, agent: str) -> Path:
    path = settings_path(root, agent)
    # Some editors add a hidden mark at the start (a BOM). Antigravity can't read a file with one.
    old = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    new = _codex(old, path) if agent == "codex" else _json(old, path, agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8", newline="\n")
    return path


def _json(old: str, path: Path, agent: str) -> str:
    key = "servers" if agent == "vscode" else "mcpServers"
    try:
        settings = json.loads(old) if old.strip() else {}
    except ValueError as exc:
        raise GitError(f"{path} isn't valid JSON, so Argus left it alone.") from exc
    servers = settings.get(key, {}) if isinstance(settings, dict) else None
    if not isinstance(servers, dict):
        raise GitError(f"{path} has settings that Argus can't read, so it left the file alone.")
    settings[key] = {**servers, "argus": entry(agent)}
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"


def _codex(old: str, path: Path) -> str:
    rest = _CODEX_BLOCK.sub("", old).rstrip()
    new = f"{rest}\n\n{codex_block()}\n" if rest else f"{codex_block()}\n"
    try:
        before, after = tomllib.loads(old), tomllib.loads(new)
    except tomllib.TOMLDecodeError as exc:
        raise GitError(f"Argus can't safely change {path}, so it left the file alone.") from exc
    for settings in (before, after):
        servers = settings.get("mcp_servers", {})
        servers.pop("argus", None)
        if not servers:
            settings.pop("mcp_servers", None)
    if before != after:
        raise GitError(f"Argus can't safely change {path}, so it left the file alone.")
    return new
