"""Role-based ModelRouter with retry, fallback, structured JSON repair, and budget guard."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from contracts.domain import ModelResponse
from contracts.errors import ProviderError
from contracts.events import Topic, make_event
from contracts.interfaces import EventBus, ModelClient
from llm.adapters import ProviderAdapter
from llm.config import LLMConfig, RoleConfig
from llm.cost import BudgetGuard
from llm.prompt_safety import DATA_ONLY_SYSTEM_SUFFIX
from testkit.embeddings import deterministic_embed

T = TypeVar("T", bound=BaseModel)


def _extract_json(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            stripped = "\n".join(lines[1:-1]).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


class ModelRouter(ModelClient):
    """Unified provider-agnostic ModelClient with routing, fallback, and cost tracking."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        bus: EventBus | None = None,
        http_client: httpx.Client | None = None,
        adapters: dict[str, ProviderAdapter] | None = None,
        backoff_base_seconds: float = 0.05,
    ) -> None:
        self.config = config
        self.bus = bus
        self.budget = BudgetGuard(config.monthly_budget_usd)
        self.backoff_base_seconds = backoff_base_seconds
        self.adapters: dict[str, ProviderAdapter] = adapters or {
            name: ProviderAdapter(pcfg, http_client=http_client)
            for name, pcfg in config.providers.items()
        }

    def _role_cfg(self, role: str) -> RoleConfig:
        return self.config.roles.get(role) or self.config.roles["default"]

    def _emit_usage(self, resp: ModelResponse) -> None:
        if self.bus is None:
            return
        try:
            evt = make_event(
                agent_id="argus-llm",
                repo="argus",
                event_type="llm.usage",
                payload=resp.usage.model_dump(mode="json"),
            )
            self.bus.publish(Topic.AGENT_EVENTS.value, evt)
        except Exception:
            # Telemetry must not hide model responses; budget is already recorded locally.
            pass

    def _call_with_retry(
        self,
        provider_name: str,
        model: str,
        prompt: str,
        system: str,
        role: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
        max_retries: int,
    ) -> ModelResponse:
        adapter = self.adapters.get(provider_name)
        if adapter is None:
            raise ProviderError(f"Unknown provider: {provider_name}")
        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                return adapter.complete(
                    model=model,
                    prompt=prompt,
                    system=system,
                    role=role,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                )
            except ProviderError as exc:
                last_err = exc
                if attempt < max_retries and self.backoff_base_seconds > 0:
                    time.sleep(self.backoff_base_seconds * (2**attempt))
        raise ProviderError(f"Provider {provider_name}/{model} failed: {last_err}")

    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> ModelResponse:
        self.budget.check()
        cfg = self._role_cfg(role)
        safe_system = f"{system}{DATA_ONLY_SYSTEM_SUFFIX}"
        temp = temperature if temperature != 0.0 else cfg.temperature
        tokens = min(max_tokens, cfg.max_tokens) if max_tokens else cfg.max_tokens

        try:
            resp = self._call_with_retry(
                cfg.primary_provider,
                cfg.primary_model,
                prompt,
                safe_system,
                role,
                temp,
                tokens,
                cfg.timeout_seconds,
                cfg.max_retries,
            )
        except ProviderError as primary_exc:
            if not cfg.fallback_provider or not cfg.fallback_model:
                raise
            resp = self._call_with_retry(
                cfg.fallback_provider,
                cfg.fallback_model,
                prompt,
                safe_system,
                role,
                temp,
                tokens,
                cfg.timeout_seconds,
                max_retries=1,
            )
            resp.usage.fallback_used = True
            _ = primary_exc

        self.budget.record(resp.usage.estimated_cost_usd)
        self._emit_usage(resp)
        return resp

    def complete_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> tuple[T, ModelResponse]:
        schema_json = json.dumps(schema.model_json_schema())
        enriched = (
            f"{prompt}\n\nRespond with ONLY valid JSON matching this schema:\n{schema_json}"
        )
        resp = self.complete(
            enriched, system=system, role=role, temperature=temperature, max_tokens=max_tokens
        )
        for attempt in range(2):
            candidate = _extract_json(resp.content)
            try:
                parsed = schema.model_validate(json.loads(candidate))
                return parsed, resp
            except (ValueError, ValidationError) as exc:
                if attempt == 1:
                    raise ProviderError(
                        f"Structured output failed schema {schema.__name__}: {exc}"
                    ) from exc
                repair_prompt = (
                    f"Fix this invalid JSON to match schema {schema.__name__}:\n"
                    f"Schema: {schema_json}\nInvalid output: {resp.content}\nError: {exc}"
                )
                resp = self.complete(
                    repair_prompt,
                    system="Return strictly valid JSON only.",
                    role=role,
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
        raise ProviderError("Unreachable structured output state")

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        _ = model
        return [deterministic_embed(t, dim=self.config.embedding_dim) for t in texts]
