"""Argus static scanners and unified diff parser package."""

from scanners.diff_parser import parse_unified_diff, quote_exists_in_diff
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
    "parse_unified_diff",
    "quote_exists_in_diff",
]
