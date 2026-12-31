"""Milestone 15: the website's "sniff your own code" demo uses the real patterns."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_website_rules_match_the_scanner() -> None:
    spec = importlib.util.spec_from_file_location("site_rules", ROOT / "scripts" / "site_rules.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    written = (ROOT / "dashboard" / "rules.js").read_text(encoding="utf-8")
    assert written == module.render(), "Run `python scripts/site_rules.py`."
