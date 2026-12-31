"""Tests for the `optimize_context` token-saver feature (8th MCP tool)."""

from __future__ import annotations

import pytest

from gateway import ArgusGateway, TokenStore, compress_context
from testkit import FakeEventBus


def test_token_saver_reduces_tokens_and_preserves_code_verbatim() -> None:
    verbose = (
        "Sure, I can help! Please note that in order to prevent SQL injection, "
        "it is important to remember that you should really always use parameterized queries.\n"
        "It is important to note that you should never format untrusted user input directly.\n"
        "It is important to note that you should never format untrusted user input directly.\n\n\n"
        "```python\n"
        'cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))\n'
        "```\n\n"
        "Feel free to let me know if you have any questions. I hope this helps!"
    )
    res_concise = compress_context(verbose, mode="concise", preserve_code=True)
    res_caveman = compress_context(verbose, mode="caveman", preserve_code=True)

    assert res_concise.saved_tokens > 0
    assert res_caveman.saved_tokens >= res_concise.saved_tokens
    assert (
        'cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))'
        in res_concise.compressed_text
    )
    assert (
        'cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))'
        in res_caveman.compressed_text
    )
    assert "CAVEMAN MODE" in res_caveman.system_directive


def test_token_saver_empty_and_invalid_mode() -> None:
    empty = compress_context("")
    assert empty.original_tokens == 0 and empty.savings_pct == 0.0
    with pytest.raises(ValueError):
        compress_context("hello", mode="unknown")


def test_gateway_exposes_optimize_context_tool() -> None:
    bus = FakeEventBus()
    tokens = TokenStore()
    tok = tokens.issue("agent-token-saver")
    gw = ArgusGateway(bus=bus, token_store=tokens)
    out = gw.call_tool(
        "optimize_context",
        {
            "repo": "org/app",
            "mode": "caveman",
            "text": (
                "Please note that in order to fix the bug, kindly really check the logs very carefully.\n"
                "```python\nprint(x)\n```"
            ),
        },
        auth_header=f"Bearer {tok}",
    )
    assert out["mode"] == "caveman"
    assert out["saved_tokens"] > 0
    assert "print(x)" in out["compressed_text"]
