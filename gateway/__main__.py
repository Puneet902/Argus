"""Runnable stdio entrypoint for the Argus MCP server (`python -m gateway`)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from gateway.auth import TokenStore
from gateway.server import ArgusGateway, build_mcp_server
from testkit.fakes import FakeEventBus


def main() -> None:
    load_dotenv()
    bus = FakeEventBus()
    tokens = TokenStore()
    raw_token = os.environ.get("ARGUS_BEARER_TOKEN", "")
    if raw_token:
        tokens.register_raw("argus-local-agent", raw_token)
        auth_header = f"Bearer {raw_token}"
    else:
        issued = tokens.issue("argus-local-agent")
        auth_header = f"Bearer {issued}"
    gw = ArgusGateway(bus=bus, token_store=tokens)
    mcp = build_mcp_server(gw, default_auth_header=auth_header)
    mcp.run()


if __name__ == "__main__":
    main()
