"""Argus static scanners and unified diff parser package."""

from scanners.diff_parser import parse_unified_diff, quote_exists_in_diff
from scanners.packages import find_doubtful_packages
from scanners.shortcuts import find_shortcuts
from scanners.static_scanners import (
    BuiltinPatternScanner,
    BuiltinSecretScanner,
    GitleaksAdapter,
    SemgrepAdapter,
    default_scanners,
)

__all__ = [
    "BuiltinPatternScanner",
    "BuiltinSecretScanner",
    "GitleaksAdapter",
    "SemgrepAdapter",
    "default_scanners",
    "find_doubtful_packages",
    "find_shortcuts",
    "parse_unified_diff",
    "quote_exists_in_diff",
]
