"""Verify the module independence rule (Section 19d): modules import only contracts & testkit."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISOLATED_MODULES = {"llm", "gateway", "bus", "knowledge", "scanners", "graphs", "audit"}


def test_modules_only_import_contracts_and_testkit() -> None:
    violations: list[str] = []
    for mod in sorted(ISOLATED_MODULES):
        mod_dir = ROOT / mod
        assert mod_dir.exists(), f"Missing module directory: {mod}"
        for py_file in mod_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                imported: list[str] = []
                if isinstance(node, ast.Import):
                    imported = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported = [node.module.split(".")[0]]
                for top in imported:
                    if top in ISOLATED_MODULES and top != mod:
                        violations.append(
                            f"{py_file.relative_to(ROOT)} imports forbidden sibling '{top}'"
                        )
    assert not violations, "Independence violations:\n" + "\n".join(violations)
