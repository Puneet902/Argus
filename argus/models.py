"""Chooses the AI model, and keeps secrets out of what is sent to it."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel

from argus.state import SharedState, default_db_path
from contracts.domain import ModelResponse
from contracts.errors import BudgetExceededError, ContractValidationError, ProviderError
from contracts.interfaces import ModelClient
from gateway.redaction import redact_secrets
from llm import BudgetGuard, ModelRouter, default_llm_config

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")
_PAUSE_SECONDS = 60.0


class NoModel(ModelClient):
    """Used when AI is off. Every workflow then falls back to its built-in checks."""

    def __init__(self, reason: str = "AI review is off.") -> None:
        self.reason = reason

    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> ModelResponse:
        raise ProviderError(self.reason)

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
        raise ProviderError(self.reason)

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        raise ProviderError(self.reason)


class RedactingModel(ModelClient):
    """Removes known secrets from every prompt before it leaves this computer.

    After a failure it also stops trying for a minute, so a provider that is down costs one wait
    instead of one for every step.
    """

    def __init__(self, inner: ModelClient) -> None:
        self.inner = inner
        self._paused_until = 0.0
        self._last_error = ""

    def _try(self, call: Callable[[], R]) -> R:
        if time.monotonic() < self._paused_until:
            raise ProviderError(self._last_error)
        try:
            return call()
        except BudgetExceededError:
            raise
        except ProviderError as exc:
            self._last_error = redact_secrets(exc.message)
            self._paused_until = time.monotonic() + _PAUSE_SECONDS
            raise ProviderError(self._last_error) from exc

    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> ModelResponse:
        return self._try(
            lambda: self.inner.complete(
                redact_secrets(prompt),
                system=system,
                role=role,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        )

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
        return self._try(
            lambda: self.inner.complete_structured(
                redact_secrets(prompt),
                schema,
                system=system,
                role=role,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        )

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        return self.inner.embed([redact_secrets(t) for t in texts], model=model)


class SharedBudget(BudgetGuard):
    """A monthly limit that counts what every Argus process has spent, not only this one."""

    def __init__(self, monthly_budget_usd: float, state: SharedState) -> None:
        super().__init__(monthly_budget_usd)
        self._state = state

    def check(self) -> None:
        month = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if self.limit_usd > 0 and self._state.spent_since(month) >= self.limit_usd:
            raise BudgetExceededError(f"This month's AI limit of ${self.limit_usd:g} is used up.")


def _has_key(name: str) -> bool:
    value = os.environ.get(name, "").strip()
    return bool(value) and not value.startswith("your_")


def _monthly_limit(default: float) -> float:
    raw = os.environ.get("ARGUS_MONTHLY_BUDGET_USD", "").strip()
    if not raw:
        return default
    try:
        limit = float(raw)
    except ValueError:
        limit = -1.0
    if not 0 <= limit < float("inf"):
        raise ContractValidationError("ARGUS_MONTHLY_BUDGET_USD must be a number, such as 25.")
    return limit


def build_model(state: SharedState, *, ai: bool = True) -> ModelClient:
    load_dotenv(default_db_path().parent / ".env")
    if not ai or os.environ.get("ARGUS_AI", "on").strip().lower() in {"off", "0", "false", "no"}:
        return NoModel()
    if not (_has_key("GROQ_API_KEY") or _has_key("OPENAI_API_KEY")):
        return NoModel("AI review has no API key.")
    config = default_llm_config()
    for role in config.roles.values():
        role.max_retries = 1
        role.timeout_seconds = 15.0
    router = ModelRouter(config, bus=state)
    router.budget = SharedBudget(_monthly_limit(config.monthly_budget_usd), state)
    return RedactingModel(router)
