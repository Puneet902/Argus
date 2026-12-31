"""Argus MCP gateway: auth, rate limit, validation, event emission, and tool dispatch."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from contracts.domain import Decision, RiskArea
from contracts.errors import (
    ArgusError,
    ContractValidationError,
    PayloadTooLargeError,
)
from contracts.events import Topic, make_event
from contracts.interfaces import EventBus
from contracts.tools import (
    TOOL_SCHEMAS,
    CheckConflictsInput,
    CheckConflictsOutput,
    ClaimWorkInput,
    ClaimWorkOutput,
    GetAuditTrailInput,
    GetAuditTrailOutput,
    GetSecurityGuidanceInput,
    GetSecurityGuidanceOutput,
    OptimizeContextInput,
    OptimizeContextOutput,
    ReportOutcomeInput,
    ReportOutcomeOutput,
    SearchLessonsInput,
    SearchLessonsOutput,
    VerifyChangeInput,
    VerifyChangeOutput,
    export_tool_json_schemas,
)
from gateway.auth import TokenStore
from gateway.ratelimit import SlidingWindowRateLimiter
from gateway.redaction import redact_obj, redact_secrets
from gateway.token_saver import compress_context

ToolHandler = Callable[[str, Any, str], dict[str, Any]]


def default_handlers() -> dict[str, ToolHandler]:
    """Schema-valid canned handlers for Milestone 2 standalone gateway runs."""

    def _guidance(agent_id: str, inp: GetSecurityGuidanceInput, event_id: str) -> dict[str, Any]:
        _ = agent_id
        return GetSecurityGuidanceOutput(
            language=inp.language or "python",
            framework=inp.framework or "generic",
            risk_areas=[RiskArea.INPUT],
            rules=[],
            retries_used=0,
            summary="Stub guidance ready. Wire guidance graph for curated RAG rules.",
            event_id=event_id,
        ).model_dump(mode="json")

    def _conflicts(agent_id: str, inp: CheckConflictsInput, event_id: str) -> dict[str, Any]:
        _ = (agent_id, inp)
        return CheckConflictsOutput(
            has_conflicts=False, warnings=[], event_id=event_id
        ).model_dump(mode="json")

    def _claim(agent_id: str, inp: ClaimWorkInput, event_id: str) -> dict[str, Any]:
        _ = agent_id
        return ClaimWorkOutput(
            claim_id=inp.claim_id or f"clm_{uuid4().hex[:12]}",
            repo=inp.repo,
            paths=inp.paths,
            expires_at=datetime.now(UTC) + timedelta(seconds=inp.ttl_seconds),
            released=inp.release,
            warnings=[],
            event_id=event_id,
        ).model_dump(mode="json")

    def _lessons(agent_id: str, inp: SearchLessonsInput, event_id: str) -> dict[str, Any]:
        _ = (agent_id, inp)
        return SearchLessonsOutput(lessons=[], event_id=event_id).model_dump(mode="json")

    def _verify(agent_id: str, inp: VerifyChangeInput, event_id: str) -> dict[str, Any]:
        _ = agent_id
        return VerifyChangeOutput(
            change_id=inp.change_id,
            decision=Decision.PASS,
            findings=[],
            rules_checked=[],
            summary="Stub verifier pass. Wire verifier graph for static + judge scanning.",
            event_id=event_id,
        ).model_dump(mode="json")

    def _outcome(agent_id: str, inp: ReportOutcomeInput, event_id: str) -> dict[str, Any]:
        _ = (agent_id, inp)
        return ReportOutcomeOutput(
            recorded=True, duplicate=False, event_id=event_id
        ).model_dump(mode="json")

    def _audit(agent_id: str, inp: GetAuditTrailInput, event_id: str) -> dict[str, Any]:
        _ = agent_id
        return GetAuditTrailOutput(
            repo=inp.repo,
            change_id=inp.change_id,
            records=[],
            chain_valid=True,
            event_id=event_id,
        ).model_dump(mode="json")

    def _optimize(agent_id: str, inp: OptimizeContextInput, event_id: str) -> dict[str, Any]:
        _ = agent_id
        res = compress_context(inp.text, mode=inp.mode, preserve_code=inp.preserve_code)
        return OptimizeContextOutput(
            mode=res.mode,
            compressed_text=res.compressed_text,
            system_directive=res.system_directive,
            original_tokens=res.original_tokens,
            compressed_tokens=res.compressed_tokens,
            saved_tokens=res.saved_tokens,
            savings_pct=res.savings_pct,
            event_id=event_id,
        ).model_dump(mode="json")

    return {
        "get_security_guidance": _guidance,
        "check_conflicts": _conflicts,
        "claim_work": _claim,
        "search_lessons": _lessons,
        "verify_change": _verify,
        "report_outcome": _outcome,
        "get_audit_trail": _audit,
        "optimize_context": _optimize,
    }


class ArgusGateway:
    """Stateless MCP gateway enforcing auth, rate limit, schema validation, and event emission."""

    def __init__(
        self,
        *,
        bus: EventBus,
        token_store: TokenStore,
        handlers: dict[str, ToolHandler] | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        max_payload_bytes: int = 2_000_000,
    ) -> None:
        self.bus = bus
        self.token_store = token_store
        self.handlers = handlers or default_handlers()
        self.rate_limiter = rate_limiter or SlidingWindowRateLimiter()
        self.max_payload_bytes = max_payload_bytes

    def list_tools(self) -> dict[str, dict[str, Any]]:
        return export_tool_json_schemas()

    def call_tool(
        self,
        tool_name: str,
        raw_input: dict[str, Any] | bytes | str,
        *,
        auth_header: str | None,
    ) -> dict[str, Any]:
        # 1. Authenticate caller
        agent_id = self.token_store.verify_header(auth_header)

        # 2. Rate limit per agent
        self.rate_limiter.check(agent_id)

        # 3. Decode & enforce payload size + valid UTF-8
        payload_dict = self._decode_payload(raw_input)
        repo = str(payload_dict.get("repo", "unknown"))
        change_id = payload_dict.get("change_id")
        change_id_str = str(change_id) if change_id is not None else None

        status = "ok"
        error_code: str | None = None
        event = make_event(
            agent_id=agent_id,
            repo=repo,
            event_type=f"tool.{tool_name}",
            change_id=change_id_str,
            payload={"tool": tool_name, "input": redact_obj(payload_dict)},
        )

        try:
            if tool_name not in TOOL_SCHEMAS or tool_name not in self.handlers:
                raise ContractValidationError(f"Unknown tool: {tool_name}")

            inp_cls, out_cls = TOOL_SCHEMAS[tool_name]
            try:
                validated_inp = inp_cls.model_validate(payload_dict)
            except ValidationError as exc:
                raise ContractValidationError(f"Invalid input for {tool_name}: {exc}") from exc

            raw_out = self.handlers[tool_name](agent_id, validated_inp, event.event_id)
            validated_out = out_cls.model_validate(raw_out)
            return validated_out.model_dump(mode="json")
        except ArgusError as exc:
            status = "error"
            error_code = exc.code
            raise
        except Exception as exc:
            status = "error"
            error_code = "INTERNAL_ERROR"
            raise ArgusError(redact_secrets(f"Tool execution failed: {exc}"), code=error_code) from exc
        finally:
            event.payload["status"] = status
            if error_code is not None:
                event.payload["error_code"] = error_code
            # Always publish one event per call, even on tool errors.
            self.bus.publish(Topic.AGENT_EVENTS.value, event)

    def _decode_payload(self, raw_input: dict[str, Any] | bytes | str) -> dict[str, Any]:
        if isinstance(raw_input, bytes):
            if len(raw_input) > self.max_payload_bytes:
                raise PayloadTooLargeError(
                    f"Payload exceeds limit of {self.max_payload_bytes} bytes."
                )
            try:
                text = raw_input.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ContractValidationError("Payload is not valid UTF-8.") from exc
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                raise ContractValidationError("Payload is not valid JSON.") from exc
        elif isinstance(raw_input, str):
            encoded = raw_input.encode("utf-8", errors="surrogatepass")
            if len(encoded) > self.max_payload_bytes:
                raise PayloadTooLargeError(
                    f"Payload exceeds limit of {self.max_payload_bytes} bytes."
                )
            try:
                parsed = json.loads(raw_input)
            except ValueError as exc:
                raise ContractValidationError("Payload is not valid JSON.") from exc
        else:
            serialized = json.dumps(raw_input, default=str).encode("utf-8")
            if len(serialized) > self.max_payload_bytes:
                raise PayloadTooLargeError(
                    f"Payload exceeds limit of {self.max_payload_bytes} bytes."
                )
            parsed = raw_input

        if not isinstance(parsed, dict):
            raise ContractValidationError("Tool input must be a JSON object.")
        return parsed


def build_mcp_server(gateway: ArgusGateway, default_auth_header: str | None = None) -> FastMCP:
    """Create an official MCP SDK FastMCP server exposing all seven Argus tools."""
    mcp = FastMCP("argus")

    @mcp.tool()
    def get_security_guidance(
        task: str,
        repo: str,
        language: str | None = None,
        framework: str | None = None,
        max_rules: int = 6,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "get_security_guidance",
            {
                "task": task,
                "repo": repo,
                "language": language,
                "framework": framework,
                "max_rules": max_rules,
            },
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def check_conflicts(
        repo: str,
        paths: list[str],
        exclude_agent_id: str | None = None,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "check_conflicts",
            {"repo": repo, "paths": paths, "exclude_agent_id": exclude_agent_id},
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def claim_work(
        repo: str,
        paths: list[str],
        reason: str,
        ttl_seconds: int = 1800,
        release: bool = False,
        claim_id: str | None = None,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "claim_work",
            {
                "repo": repo,
                "paths": paths,
                "reason": reason,
                "ttl_seconds": ttl_seconds,
                "release": release,
                "claim_id": claim_id,
            },
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def search_lessons(
        query: str,
        repo: str | None = None,
        areas: list[str] | None = None,
        limit: int = 5,
        include_unverified: bool = False,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "search_lessons",
            {
                "query": query,
                "repo": repo,
                "areas": areas or [],
                "limit": limit,
                "include_unverified": include_unverified,
            },
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def verify_change(
        repo: str,
        diff: str,
        change_id: str,
        context: str | None = None,
        require_approval_on_block: bool = False,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "verify_change",
            {
                "repo": repo,
                "diff": diff,
                "change_id": change_id,
                "context": context,
                "require_approval_on_block": require_approval_on_block,
            },
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def report_outcome(
        repo: str,
        change_id: str,
        outcome: str,
        summary: str,
        paths: list[str] | None = None,
        areas: list[str] | None = None,
        diff_excerpt: str | None = None,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "report_outcome",
            {
                "repo": repo,
                "change_id": change_id,
                "outcome": outcome,
                "summary": summary,
                "paths": paths or [],
                "areas": areas or [],
                "diff_excerpt": diff_excerpt,
            },
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def get_audit_trail(
        repo: str,
        change_id: str,
        verify_chain: bool = True,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "get_audit_trail",
            {"repo": repo, "change_id": change_id, "verify_chain": verify_chain},
            auth_header=default_auth_header,
        )

    @mcp.tool()
    def optimize_context(
        text: str,
        repo: str = "local",
        mode: str = "concise",
        preserve_code: bool = True,
    ) -> dict[str, Any]:
        return gateway.call_tool(
            "optimize_context",
            {
                "repo": repo,
                "text": text,
                "mode": mode,
                "preserve_code": preserve_code,
            },
            auth_header=default_auth_header,
        )

    return mcp
