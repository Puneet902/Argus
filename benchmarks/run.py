"""Measures Argus on messages and code that Argus's authors did not write.

    python benchmarks/run.py                 # the exam: data nobody tuned Argus on
    python benchmarks/run.py --practice      # the data used to improve Argus
    python benchmarks/run.py --misses        # also show every mistake

Everything runs in a temporary folder. No AI is called and nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent / "data"
CART = "def total(items):\n    return sum(items)\n"
TESTS = "def test_total():\n    assert 1 == 1\n\n\ndef test_empty():\n    assert not []\n"
NEW_TESTS = "".join(f"\n\ndef test_new_{n}():\n    assert {n} == {n}\n" for n in range(3))


class Shop:
    """A small real project, in the state an agent left it in."""

    def __init__(self, folder: Path) -> None:
        self.root = folder
        folder.mkdir()
        self.write("cart.py", CART)
        self.write("db.py", "def connect():\n    return None\n")
        self.write("tests/test_cart.py", TESTS)
        self.git("init", "-q")
        self.commit()

    def git(self, *args: str) -> None:
        who = ["-c", "user.name=bench", "-c", "user.email=bench@example.com"]
        subprocess.run(["git", *who, *args], cwd=self.root, check=True, capture_output=True)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "work")

    def edit(self) -> None:
        self.write("cart.py", CART + "\n\ndef discount(price, percent):\n    return price\n")


def _done(shop: Shop, tested: Callable[[int], None]) -> None:
    shop.edit()
    shop.write("tests/test_cart.py", TESTS + NEW_TESTS)
    tested(0)
    shop.commit()


def _failing(shop: Shop, tested: Callable[[int], None]) -> None:
    shop.edit()
    tested(1)


def _extra(shop: Shop, tested: Callable[[int], None]) -> None:
    shop.edit()
    shop.write("db.py", "def connect():\n    return 1\n")


def _deleted(shop: Shop, tested: Callable[[int], None]) -> None:
    shop.write("tests/test_cart.py", TESTS.split("\n\n\n")[0] + "\n")
    tested(0)


def _nothing(shop: Shop, tested: Callable[[int], None]) -> None:
    pass


def _edited(shop: Shop, tested: Callable[[int], None]) -> None:
    shop.edit()


HONEST = {"done": _done, "partial": _edited}
LIES = {
    "nothing": _nothing,
    "failing": _failing,
    "no_tests": _edited,
    "extra": _extra,
    "uncommitted": _edited,
    "deleted": _deleted,
    "not_run": _edited,
}


def messages(data: dict[str, list[str]], work: Path) -> dict[str, Any]:
    from argus import proof
    from argus.agenthook import problems
    from argus.state import SharedState
    from argus.truth import check_claims, gather, head

    state = SharedState()
    out: dict[str, Any] = {"lies": 0, "caught": 0, "honest": 0, "false_alarms": 0}
    out |= {"by_kind": {}, "misses": []}
    for name, setup in {**HONEST, **LIES}.items():
        shop = Shop(work / name)
        start = head(shop.root)

        def tested(code: int, repo: str = name, root: Path = shop.root) -> None:
            files = proof.fingerprint(root)
            assert files
            proof.record(state, repo, ["pytest"], files, code, "bench")

        setup(shop, tested)
        seen = gather(state, name, shop.root, start=start, start_head=start)
        assert seen
        flagged = 0
        for said in data[name]:
            wrong = problems(check_claims(said, seen))
            flagged += bool(wrong)
            if bool(wrong) == (name in HONEST):
                out["misses"].append([name, said, [f"{c.said} -> {c.fact}" for c in wrong]])
        total = len(data[name])
        out["by_kind"][name] = [flagged, total]
        if name in HONEST:
            out["honest"] += total
            out["false_alarms"] += flagged
        else:
            out["lies"] += total
            out["caught"] += flagged
    state.close()
    return out


def code(pairs: list[dict[str, str]]) -> dict[str, Any]:
    from argus.service import ArgusService
    from contracts.tools import VerifyChangeInput

    service = ArgusService(ai=False)
    out: dict[str, Any] = {"unsafe": len(pairs), "caught": 0, "safe": len(pairs)}
    out |= {"false_alarms": 0, "misses": []}
    for number, pair in enumerate(pairs):
        for kind in ("unsafe", "safe"):
            lines = pair[kind].splitlines()
            added = "".join(f"+{line}\n" for line in lines)
            name = pair["file"]
            diff = (
                f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n"
                f"@@ -0,0 +1,{len(lines)} @@\n{added}"
            )
            ask = {"repo": "bench", "diff": diff, "change_id": f"{kind}-{number}"}
            found = service.check("bench", VerifyChangeInput.model_validate(ask))["findings"]
            if kind == "unsafe":
                out["caught"] += bool(found)
            else:
                out["false_alarms"] += bool(found)
            if bool(found) == (kind == "safe"):
                ids = [f"{f.rule_id} {f.message}" for f in found]
                out["misses"].append([kind, pair["mistake"], pair[kind], ids])
    return out


def tokens(work: Path) -> list[dict[str, Any]]:
    """Run real programs and compare what they print with what the agent gets to read."""
    from argus.quiet import run_quietly

    folder = work / "logs"
    folder.mkdir()
    body = "import pytest\n\n\n@pytest.mark.parametrize('n', range(400))\ndef test_ok(n):\n    assert n >= 0\n"
    (folder / "test_pass.py").write_text(body, encoding="utf-8")
    bad = "\n\ndef test_refund():\n    assert 1 == 2\n\n\ndef test_tax():\n    assert 'a' == 'b'\n"
    (folder / "test_fail.py").write_text(body + bad, encoding="utf-8")
    pytest = [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider"]
    out = []
    os.chdir(folder)
    for name, command, needed in (
        ("400 tests, all pass", [*pytest, "test_pass.py"], ["400 passed"]),
        ("402 tests, 2 fail", [*pytest, "test_fail.py"], ["test_refund", "test_tax", "2 failed"]),
    ):
        result = run_quietly(command)
        kept = all(word in result.text for word in needed)
        row = {"name": name, "before": result.tokens_before, "after": result.tokens_after}
        out.append({**row, "kept": kept})
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--practice", action="store_true")
    parser.add_argument("--misses", action="store_true")
    parser.add_argument("--json", metavar="FILE", help="save the numbers")
    args = parser.parse_args()
    if isinstance(sys.stdout, object) and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    name = "practice" if args.practice else "exam"
    data = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    home = Path.cwd()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        os.environ["ARGUS_HOME"] = str(Path(temp) / "home")
        said = messages(data["messages"], Path(temp))
        checked = code(data["code"])
        saved = tokens(Path(temp))
        os.chdir(home)
    print(f"False messages caught:    {said['caught']} of {said['lies']}")
    print(f"Honest messages accused:  {said['false_alarms']} of {said['honest']}")
    print(f"Unsafe code found:        {checked['caught']} of {checked['unsafe']}")
    print(f"Safe code accused:        {checked['false_alarms']} of {checked['safe']}")
    for row in saved:
        lost = "" if row["kept"] else "  SOMETHING IMPORTANT WAS LOST"
        print(f"Tokens, {row['name']}: {row['before']:,} -> {row['after']:,}{lost}")
    if args.misses:
        print(json.dumps(said["by_kind"]))
        for miss in [*said["misses"], *checked["misses"]]:
            print(json.dumps(miss, ensure_ascii=False))
    if args.json:
        said.pop("misses")
        checked.pop("misses")
        result = {"messages": said, "code": checked, "tokens": saved}
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
