"""Milestone 28: the security check before launch is honest about what it found and didn't."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from argus import known, secure
from argus.cli import main
from argus.known import Package, look_up, old_secrets, packages
from argus.server import instructions
from argus.state import SharedState
from contracts.errors import ArgusError
from tests.conftest import GitRunner

KEY = "AKIA" + "Q3EGRIUF7SJ2KDNV"


def vuln(name: str, number: str, fixed: str | None, level: str = "HIGH", **more: Any) -> Any:
    events = [{"introduced": "0"}, *([{"fixed": fixed}] if fixed else [])]
    affected = [{"package": {"name": name}, "ranges": [{"type": "SEMVER", "events": events}]}]
    detail = {"id": number, "summary": f"Trouble in {name}", "affected": affected}
    return {**detail, "database_specific": {"severity": level}, **more}


def answers(*vulns: Any) -> known.Fetch:
    def ask(path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        if body is None:
            return next(v for v in vulns if path.endswith(v["id"]))  # type: ignore[no-any-return]
        names = [q["package"]["name"] for q in body["queries"]]
        hit = [
            [{"id": v["id"]} for v in vulns if v["affected"][0]["package"]["name"] == n]
            for n in names
        ]
        return {"results": [{"vulns": h} if h else {} for h in hit]}

    return ask


def offline(*_: object) -> dict[str, Any]:
    raise known.LookupFailedError("osv.dev could not be reached")


# --- Packages ---


def test_every_kind_of_lock_file_is_read(tmp_path: Path) -> None:
    lock = {
        "packages": {
            "": {"name": "x", "version": "1.0.0"},
            "node_modules/a": {"version": "1.2.3", "dev": True},
            "node_modules/b/node_modules/@s/c": {"version": "2.0.0"},
            "node_modules/mine": {"link": True},
        }
    }
    files = {
        "package-lock.json": json.dumps(lock),
        "old/package-lock.json": json.dumps({"dependencies": {"d": {"version": "3.0.0"}}}),
        "yarn.lock": '"@t/e@^1.0.0", "@t/e@^1.1.0":\n  version "1.1.5"\n  resolved "x"\n\n'
        "f@^2:\n  version: 2.2.0\n",
        "pnpm-lock.yaml": "packages:\n  '@u/g@4.0.1(react@18.0.0)':\n    x: 1\n  /h@5.0.0:\n    x: 1\n",
        "uv.lock": '[[package]]\nname = "i"\nversion = "6.0"\n[[package]]\nname = "me"\n'
        'version = "0.1"\nsource = { editable = "." }\n',
        "requirements.txt": "j[extra]==7.1  # why\nk>=8\n",
        "node_modules/z/yarn.lock": 'z@1:\n  version "1.0.0"\n',
        "broken/package-lock.json": "{",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    found, unread = packages(tmp_path, list(files))
    assert {f"{p.name}@{p.version}" for p in found} == {
        *("a@1.2.3", "@s/c@2.0.0", "d@3.0.0", "@t/e@1.1.5", "f@2.2.0"),
        *("@u/g@4.0.1", "h@5.0.0", "i@6.0", "j@7.1"),
    }
    assert [p.name for p in found if p.dev] == ["a"]
    assert unread == ["broken/package-lock.json"]


def test_the_fix_covers_every_hole_and_twins_count_once() -> None:
    a = Package("npm", "a", "1.9.0", "package-lock.json")
    vulns = [
        vuln("a", "GHSA-1", "1.10.0", "MODERATE"),
        vuln("a", "GHSA-2", "1.12.1", "CRITICAL", aliases=["CVE-9"]),
        vuln("a", "PYSEC-2", "1.12.1", "", aliases=["CVE-9"]),
        vuln("a", "GHSA-3", "9.0.0", withdrawn="2026-01-01T00:00:00Z"),
    ]
    (hole,) = look_up([a], ask=answers(*vulns)).found
    assert (hole.fixed_in, hole.count, hole.serious) == ("1.12.1", 2, True)
    (hole,) = look_up([a], ask=answers(*vulns, vuln("a", "GHSA-4", None))).found
    assert hole.fixed_in is None  # One of them has no fix, so no version can be promised.


def test_tools_matter_less_than_the_app_but_harmful_packages_always_matter() -> None:
    dev = Package("npm", "a", "1.0.0", "package-lock.json", dev=True)
    assert not look_up([dev], ask=answers(vuln("a", "GHSA-1", "2.0.0"))).found[0].serious
    bad = look_up([dev], ask=answers(vuln("a", "MAL-1", None))).found[0]
    assert bad.serious and bad.harmful


# --- Old commits ---


def test_a_deleted_key_is_still_found_but_never_shown(repo: Path, git: GitRunner) -> None:
    (repo / "config.py").write_text(f'AWS = "{KEY}"\n', encoding="utf-8")
    (repo / ".env").write_text("DB_PASSWORD=correct-horse-9\nCOLOUR=blue-and-grey\n", "utf-8")
    (repo / ".env.example").write_text("DB_PASSWORD=put-yours-here\n", encoding="utf-8")
    (repo / "test_config.py").write_text(f'AWS = "{KEY[:-1]}A"\n', encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "keys")
    assert old_secrets(repo) == []  # Still in the code, where `audit` reports them.
    (repo / "config.py").write_text("AWS = None\n", encoding="utf-8")
    for name in (".env", "test_config.py"):
        (repo / name).unlink()
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "clean")
    found = old_secrets(repo)
    assert {s.file for s in found} == {"config.py", ".env"}
    assert old_secrets(repo, skip=lambda name: name == "config.py")[0].file == ".env"

    out = secure.check(repo, "acme/shop", online=False)
    state = SharedState()
    secure.remember(state, out)
    stored = json.dumps([e.payload for e in state.events(secure.CHECKED)])
    state.close()
    for text in (secure.to_text(out), secure.to_html(out), stored):
        assert "old commits still show it" in text
        assert KEY not in text and "correct-horse-9" not in text


# --- The whole check ---


def run(repo: Path, ask: known.Fetch = offline, *, online: bool = True) -> secure.Result:
    out = secure.check(repo, "acme/shop", online=online, ask=ask)
    state = SharedState()
    secure.remember(state, out)
    state.close()
    return out


def test_fixed_means_checked_again_and_gone(repo: Path) -> None:
    bad = "def find(db, n):\n    return db.execute(f\"SELECT * FROM t WHERE n = '{n}'\")\n"
    (repo / "app.py").write_text(bad, encoding="utf-8")
    (repo / "requirements.txt").write_text("a==1.0\n", encoding="utf-8")
    hole = answers(vuln("a", "GHSA-1", "1.1"))
    first = run(repo, hole)
    assert {i.part for i in first.serious} >= {"code", "packages"} and not first.fixed

    (repo / "app.py").write_text("\n\n" + bad, encoding="utf-8")  # It only moved.
    second = run(repo, offline)
    assert not second.fixed  # Nobody could look at the packages, so that isn't fixed either.
    assert "packages" not in second.looked_at
    assert any("not checked" in n for n in second.not_checked)

    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("a==1.1\n", encoding="utf-8")
    third = run(repo, answers())
    assert {f.issue.part for f in third.fixed} == {"code", "packages"}
    (repo / "app.py").write_text(bad, encoding="utf-8")
    assert {f.issue.part for f in run(repo, answers()).fixed} == {"packages"}  # It came back.


def test_every_setup_gap_gets_its_own_advice(repo: Path) -> None:
    (repo / "Dockerfile").write_text("FROM python\n", encoding="utf-8")
    (repo / "package.json").write_text('{"dependencies": {"a": "1"}}', encoding="utf-8")
    (repo / "app.py").write_text("app = Flask(__name__)\ncheck_password(x)\n", encoding="utf-8")
    setup = [i for i in run(repo).issues if i.part == "setup"]
    assert len(setup) == 6 and len({i.fix for i in setup}) == 6 == len({i.risk for i in setup})


def test_new_wording_is_not_a_fix(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from argus.launch import Audit

    for text in ("There are no tests. Oh no.", "This project has no tests"):
        monkeypatch.setattr(secure, "audit", lambda _, text=text: Audit(gaps=[(True, text)]))
        out = run(repo)
        assert len(out.serious) == 1 and not out.fixed
    two = [(False, f"{d}/Dockerfile runs as root. Add a USER line.") for d in "ab"]
    monkeypatch.setattr(secure, "audit", lambda _: Audit(gaps=two))
    assert len(run(repo).minor) == 2


def test_the_page_is_safe_and_says_what_it_is_not(repo: Path) -> None:
    hole = vuln("a", "GHSA-1", "1.1", summary="<script>alert(1)</script>")
    (repo / "requirements.txt").write_text("a==1.0\n", encoding="utf-8")
    out = run(repo, answers(hole))
    page = secure.to_html(out)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "did not attack the running app" in page and "$" not in page.split("</style>")[1]
    assert "OWASP ZAP" in secure.to_text(out)


def test_the_command(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    page = tmp_path / "out" / "safe.html"
    assert main(["secure", "--offline", "--out", str(page)]) == 1  # It has no tests yet.
    assert "There are no tests" in capsys.readouterr().out and page.exists()
    (repo / "test_app.py").write_text("def test_it():\n    assert True\n", encoding="utf-8")
    assert main(["secure", "--offline", "--out", str(page)]) == 0
    out = capsys.readouterr().out
    assert "Nothing serious found" in out and "Fixed so far: 1" in out and "switched off" in out
    assert "All clear" in page.read_text(encoding="utf-8")


def test_lookups_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGUS_PACKAGES", raising=False)
    assert secure.lookups_allowed(lambda: False)
    assert not secure.lookups_allowed(lambda: True)  # A private package server.
    monkeypatch.setenv("ARGUS_PACKAGES", "off")
    assert not secure.lookups_allowed(lambda: False)


def test_agents_know_when_to_run_it() -> None:
    assert "secure --page" in instructions(local=True)
    assert "secure --page" not in instructions(local=False)
    assert len(instructions(local=True)) < 2_048  # Claude Code cuts off anything longer.
    assert issubclass(known.LookupFailedError, ArgusError)
