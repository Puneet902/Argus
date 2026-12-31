"""Milestone 19: mistakes AI agents make: cheating on tests and inventing packages."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from argus.service import ArgusService, uses_private_registry
from contracts import Decision
from contracts.domain import Severity
from contracts.tools import VerifyChangeInput
from scanners.packages import Found, find_doubtful_packages
from scanners.shortcuts import find_shortcuts
from tests.conftest import GitRunner


def change(path: str, *lines: str, new: str | None = None) -> str:
    target = f"b/{path}" if new is None else new
    body = "\n".join(lines)
    return f"--- a/{path}\n+++ {target}\n@@ -10,9 +10,9 @@\n{body}\n"


def rules(diff: str) -> list[str]:
    return [f.rule_id for f in find_shortcuts(diff)]


CHEATS = [
    ("TEST-REMOVED", change("tests/test_a.py", "-def test_total():", "-    assert total() == 5")),
    ("TEST-REMOVED", change("tests/test_a.py", "-def test_total():", new="/dev/null")),
    ("TEST-REMOVED", change("src/a.test.ts", "-  it('adds tax', () => {", "-  });")),
    ("TEST-REMOVED", change("pay_test.go", "-func TestPay(t *testing.T) {")),
    (
        "TEST-SKIPPED",
        change("tests/test_a.py", "+@pytest.mark.skip(reason='flaky')", " def test_a():"),
    ),
    ("TEST-SKIPPED", change("src/a.spec.ts", "-it('adds', () => {", "+it.skip('adds', () => {")),
    ("TEST-SKIPPED", change("src/a.spec.ts", "+describe.only('one', () => {")),
    ("TEST-EMPTY", change("tests/test_a.py", "-    assert total() == 5", "+    assert True")),
    ("TEST-EMPTY", change("src/a.test.js", "+  expect(true).toBe(true)")),
    (
        "TEST-WEAKER",
        change("tests/test_a.py", "-    assert a == 1", "-    assert b == 2", "+    run()"),
    ),
    ("ERROR-HIDDEN", change("app.py", "+    except Exception:", "+        pass")),
    ("ERROR-HIDDEN", change("app.py", "+except: pass  # ignore")),
    ("ERROR-HIDDEN", change("app.ts", "+  } catch (e) {}")),
    ("CHECKS-OFF", change("app.ts", "+// @ts-nocheck")),
    ("CHECKS-OFF", change(".github/workflows/ci.yml", "+        continue-on-error: true")),
]
HONEST = [
    change("tests/test_a.py", "-def test_total():", "+def test_total(cart):", " x"),
    change("tests/test_a.py", "-def test_x():") + change("tests/test_b.py", "+def test_x():"),
    change("tests/test_a.py", "-    assert a == 1", "+    assert a == 2"),
    change(
        "tests/test_a.py", "-@pytest.mark.skip(reason='x')", "+    @pytest.mark.skip(reason='x')"
    ),
    change("tests/test_a.py", "-@pytest.mark.skip(reason='x')"),
    change("app.py", "+except ImportError:", "+    pass"),
    change("app.py", "+except Exception:", "+    log.exception('failed')"),
    change("app.ts", "+} catch (e) {", "+  report(e)"),
    change("app.py", "-def test_connection():", "+def ping():"),
    change("docs/testing.md", "+Use `@pytest.mark.skip` and `it.only` with care."),
    change("app.js", "+const limit = list.only(3)", "+split(x)"),
    "",
    "not a diff at all",
]


@pytest.mark.parametrize(("rule", "diff"), CHEATS)
def test_shortcuts_are_reported(rule: str, diff: str) -> None:
    assert rule in rules(diff)


@pytest.mark.parametrize("diff", HONEST)
def test_honest_changes_are_left_alone(diff: str) -> None:
    assert rules(diff) == []


# --- Packages ---

ASKED: list[tuple[str, str]] = []


def registry(kind: str, name: str) -> Found | None:
    ASKED.append((kind, name))
    now = datetime.now(UTC)
    known = {
        "requests": Found(True, now - timedelta(days=4000)),
        "fresh-lib": Found(True, now - timedelta(days=3)),
        "react": Found(True),
    }
    return None if name == "offline" else known.get(name, Found(False))


def doubtful(diff: str) -> dict[str, Severity]:
    ASKED.clear()
    return {f.rule_id: f.severity for f in find_doubtful_packages(diff, lookup=registry)}


def test_made_up_and_brand_new_packages() -> None:
    assert doubtful(change("requirements.txt", "+requests==2.32", "+Made_Up.Lib>=1  # x")) == {
        "PACKAGE-MISSING": Severity.HIGH
    }
    assert ASKED == [("PyPI", "requests"), ("PyPI", "made-up-lib")]
    assert doubtful(change("requirements-dev.txt", "+fresh_lib")) == {
        "PACKAGE-NEW": Severity.MEDIUM
    }
    assert doubtful(change("package.json", '+    "left-padd": "^1.0.0",')) == {
        "PACKAGE-MISSING": Severity.HIGH
    }
    assert doubtful(change("package.json", '+    "@acme/ui": "^1.0.0",')) == {
        "PACKAGE-MISSING": Severity.MEDIUM
    }
    assert doubtful(change("pyproject.toml", '+    "made-up[x]>=1.0",')) == {
        "PACKAGE-MISSING": Severity.HIGH
    }
    assert doubtful(change("requirements.txt", "+offline")) == {"PACKAGE-UNCHECKED": Severity.LOW}


def test_lines_that_are_not_new_packages_ask_nothing() -> None:
    for diff in (
        change("requirements.txt", "-made-up==1", "+made-up==2"),
        change("requirements.txt", "+# made-up", "+-r other.txt", "+", "+x @ git+https://a/b"),
        change("package.json", '+  "version": "1.2.3",', '+  "node": ">=20",', '+  "test": "jest"'),
        change("package.json", '+    "ui": "workspace:*",', '+    "x": "file:../x",'),
        change("pyproject.toml", '+    "E501",', '+requires-python = ">=3.12"', '+name = "shop"'),
        change("app.py", '+    "made-up>=1.0",'),
    ):
        assert doubtful(diff) == {}
        assert ASKED == []


def test_private_registries_switch_the_lookup_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX", "UV_INDEX_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    npmrc = tmp_path / ".npmrc"
    npmrc.write_text("//registry.npmjs.org/:_authToken=x\nregistry=https://registry.npmjs.org/\n")
    assert not uses_private_registry(tmp_path)
    npmrc.write_text("@acme:registry=https://npm.acme.io/\n")
    assert uses_private_registry(tmp_path)


def test_both_checks_run_on_a_real_commit(
    repo: Path, git: GitRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGUS_PACKAGES", "off")  # Tests stay off the network.
    (repo / "test_app.py").write_text("def test_a():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "tests")
    git(repo, "rm", "-q", "test_app.py")
    out = subprocess.run(
        [sys.executable, "-P", "-m", "argus", "check"], cwd=repo, capture_output=True, text=True
    )
    assert out.returncode == 0
    assert "passed with warnings" in out.stdout
    assert "test_app.py:1  1 test(s) removed: test_a" in out.stdout


def test_a_made_up_package_blocks(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("argus.service.uses_private_registry", lambda _root: False)
    monkeypatch.setattr(
        "argus.service.find_doubtful_packages",
        lambda diff: find_doubtful_packages(diff, lookup=registry),
    )
    service = ArgusService(folder=repo)

    def decide(line: str) -> Decision:
        diff = change("requirements.txt", line)
        inp = {"repo": "shop", "change_id": "c", "diff": diff}
        result: Decision = service.check("a", VerifyChangeInput.model_validate(inp))["decision"]
        return result

    assert decide("+made-up-lib") == Decision.BLOCK
    assert decide("+made-up-lib  # argus: allow PACKAGE-MISSING") == Decision.WARN
    assert decide("+requests") == Decision.PASS
    service.state.close()
