"""Argus static scanners and unified diff parser package."""

from scanners.attacks import AttackScanner
from scanners.diff_parser import parse_unified_diff, quote_exists_in_diff
from scanners.packages import find_doubtful_packages
from scanners.shortcuts import find_shortcuts, is_test_file, test_names
from scanners.static_scanners import (
    BuiltinPatternScanner,
    BuiltinSecretScanner,
    GitleaksAdapter,
    SemgrepAdapter,
    default_scanners,
)

__all__ = [
    "AttackScanner",
    "BuiltinPatternScanner",
    "BuiltinSecretScanner",
    "GitleaksAdapter",
    "SemgrepAdapter",
    "default_scanners",
    "find_doubtful_packages",
    "find_shortcuts",
    "is_test_file",
    "parse_unified_diff",
    "quote_exists_in_diff",
    "test_names",
]
