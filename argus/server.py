"""Starts the MCP server that coding agents connect to."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from argus.service import ArgusService
from argus.state import SharedState
from argus.stream import start_stream
from contracts.errors import AuthError, ContractValidationError
from contracts.events import make_event
from gateway.auth import TokenRecord, TokenStore, hash_token
from gateway.server import INSTRUCTIONS, ArgusGateway, build_mcp_server

SHORT_REPLIES = """
Save the user's tokens. In chat, give the result first and stop when it is said: no greeting, no
repeating the request, no list of what you are about to do, no summary of a diff the user can see.
Never shorten code, commands, error messages, numbers, warnings about risk or data loss, or anything
the user asked you to explain. Think as carefully as before; only say less."""


def instructions(*, local: bool) -> str:
    """What every connected agent is told. `ARGUS_REPLIES=normal` leaves its replies alone."""
    text = INSTRUCTIONS
    if local:
        text += (
            "\nRun tests, builds and installs like this to read less: "
            f'"{sys.executable}" -P -m argus run -- <command>'
            "\nRun the tests this way after your last edit: it is the proof that they passed."
        )
    if os.environ.get("ARGUS_REPLIES", "short").strip().lower() != "normal":
        text += SHORT_REPLIES
    return text


def session_agent_id() -> str:
    """Each session gets its own id, so two windows of the same agent still see each other."""
    name = os.environ.get("ARGUS_AGENT_ID", "").strip()[:100] or "agent"
    return f"{name}-{uuid4().hex[:6]}"


def serve() -> None:
    """Serve one agent on this computer over stdio."""
    service = ArgusService()
    service.reads_folder = True
    agent_id = session_agent_id()
    tokens = TokenStore()
    token = tokens.issue(agent_id)
    gateway = ArgusGateway(bus=service.state, token_store=tokens, handlers=service.handlers())
    stream = start_stream()
    try:
        build_mcp_server(
            gateway,
            default_auth_header=f"Bearer {token}",
            instructions=instructions(local=True),
        ).run()
    finally:
        service.release_all(agent_id)
        if stream:
            stream.close()
        service.state.close()


class TeamTokens(TokenStore):
    """Agent tokens kept in the shared history, so revoking one works at once."""

    def __init__(self, state: SharedState) -> None:
        super().__init__()
        self._state = state

    def records(self) -> dict[str, TokenRecord]:
        found: dict[str, TokenRecord] = {}
        for event in self._state.events("team."):
            name = str(event.payload["name"])
            if event.event_type == "team.joined":
                digest = str(event.payload["sha256"])
                found[digest] = TokenRecord(name, digest, event.timestamp, None)
            elif event.event_type == "team.left":
                found = {k: v for k, v in found.items() if v.agent_id != name}
        return found

    def members(self) -> list[tuple[str, datetime]]:
        return sorted((r.agent_id, r.created_at) for r in self.records().values())

    def add(self, name: str) -> str:
        """Create a token for one agent. Only its hash is stored."""
        clean = name.strip()
        if not clean or len(clean) > 100 or not clean.isprintable():
            raise ContractValidationError("Give the agent a short name, such as asha-claude.")
        with self._state.transaction():
            if any(member == clean for member, _ in self.members()):
                raise ContractValidationError(f"{clean} already has a token. Remove it first.")
            token = self.issue(clean)
            self._record("team.joined", {"name": clean, "sha256": hash_token(token)})
        return token

    def remove(self, name: str) -> bool:
        with self._state.transaction():
            if not any(member == name for member, _ in self.members()):
                return False
            self._record("team.left", {"name": name})
        return True

    def _record(self, event_type: str, payload: dict[str, str]) -> None:
        event = make_event(
            agent_id="command-line", repo="argus-team", event_type=event_type, payload=payload
        )
        self._state.publish("argus.team", event)


class RequireToken:
    """Turns away every HTTP request without a valid token before it reaches the MCP server."""

    def __init__(self, app: ASGIApp, tokens: TokenStore) -> None:
        self.app = app
        self.tokens = tokens

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            try:
                self.tokens.verify_header(headers.get(b"authorization", b"").decode("latin-1"))
            except AuthError as exc:
                response = JSONResponse(
                    {"error": exc.message}, 401, headers={"WWW-Authenticate": "Bearer"}
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def team_app(service: ArgusService, *, host: str = "127.0.0.1", port: int = 8300) -> ASGIApp:
    tokens = TeamTokens(service.state)
    gateway = ArgusGateway(bus=service.state, token_store=tokens, handlers=service.handlers())
    mcp = build_mcp_server(gateway, instructions=instructions(local=False), host=host, port=port)
    return RequireToken(mcp.streamable_http_app(), tokens)


def serve_team(host: str, port: int) -> None:
    """Serve a whole team over HTTP. Everyone shares claims, lessons and history."""
    import uvicorn

    service = ArgusService()
    stream = start_stream()
    try:
        uvicorn.run(team_app(service, host=host, port=port), host=host, port=port)
    finally:
        if stream:
            stream.close()
        service.state.close()
