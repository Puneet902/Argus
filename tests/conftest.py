"""Shared fixtures for tests that run the assembled program."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

GitRunner = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture(autouse=True)
def own_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may write to the real history of the person who runs it."""
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))


@pytest.fixture
def git() -> GitRunner:
    def run(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    return run


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git: GitRunner) -> Path:
    """An empty-ish project called acme/shop, with its own Argus history and AI switched off."""
    monkeypatch.setenv("ARGUS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ARGUS_AI", "off")
    folder = tmp_path / "my shop"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    git(folder, "remote", "add", "origin", "https://github.com/Acme/Shop.git")
    (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "start")
    return folder
