"""One command connects an agent, and never damages the settings that were there."""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from argus import cli, setup
from argus.gitrepo import GitError


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "argus"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    root = tmp_path / "shop"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.chdir(root)
    return root


@pytest.mark.parametrize("agent", setup.AGENTS)
def test_one_command_does_everything(project: Path, agent: str) -> None:
    assert cli.main(["setup", agent]) == 0
    first = setup.settings_path(project, agent).read_text(encoding="utf-8")
    assert "argus" in first
    assert (project / ".git" / "hooks" / "pre-commit").exists()
    assert cli.main(["setup", agent]) == 0  # Running it twice changes nothing.
    assert setup.settings_path(project, agent).read_text(encoding="utf-8") == first


def test_other_json_settings_stay_and_a_hidden_mark_goes(project: Path) -> None:
    (Path.home() / ".gemini" / "config").mkdir(parents=True)
    path = setup.settings_path(project, "antigravity")
    assert path.parent.name == "config"
    path.write_text('{"mcpServers": {"mine": {"command": "x"}}, "a": 1}', encoding="utf-8-sig")
    setup.connect(project, "antigravity")
    settings = json.loads(path.read_text(encoding="utf-8"))
    assert settings["a"] == 1
    assert set(settings["mcpServers"]) == {"mine", "argus"}


def test_other_codex_settings_stay(project: Path) -> None:
    path = setup.settings_path(project, "codex")
    path.parent.mkdir(parents=True)
    path.write_text(
        '# my note\nmodel = "m"\n[mcp_servers.argus]\ncommand = "old"\nargs = [\n  "a",\n]\n'
        '[mcp_servers.argus.env]\nX = "1"\n\n[mcp_servers.mine]\ncommand = "x"\n',
        encoding="utf-8",
    )
    setup.connect(project, "codex")
    text = path.read_text(encoding="utf-8")
    settings = tomllib.loads(text)
    assert "# my note" in text
    assert settings["model"] == "m"
    assert settings["mcp_servers"]["mine"] == {"command": "x"}
    assert settings["mcp_servers"]["argus"]["env"] == {"ARGUS_AGENT_ID": "codex"}


@pytest.mark.parametrize(
    ("agent", "text"),
    [
        ("vscode", '{\n  // a comment\n  "servers": {}\n}'),
        ("cursor", '{"mcpServers": []}'),
        ("codex", "not = = toml"),
        ("codex", 'mcp_servers = { argus = { command = "x" } }\n'),
    ],
)
def test_a_file_it_cannot_read_is_left_alone(project: Path, agent: str, text: str) -> None:
    path = setup.settings_path(project, agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(GitError):
        setup.connect(project, agent)
    assert path.read_text(encoding="utf-8") == text


def test_an_existing_commit_hook_is_kept(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    hook = project / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    assert cli.main(["setup", "cursor"]) == 0
    assert "echo mine" in hook.read_text(encoding="utf-8")
    assert "Commits are not checked yet" in capsys.readouterr().out


SITE = Path(__file__).parent.parent / "dashboard"


@pytest.mark.parametrize("agent", setup.AGENTS)
def test_the_website_has_an_installer_for_every_agent(agent: str) -> None:
    for kind in ("ps1", "sh"):
        text = (SITE / f"{agent}.{kind}").read_bytes().decode("ascii")
        assert "\r" not in text
        assert f"setup {agent}" in text
        assert "git+https://github.com/Puneet902/Argus" in text
        assert "tool update-shell" in text  # Without it, a new terminal can't find `argus`.
