"""Cost estimation and hard monthly budget enforcement."""

from __future__ import annotations

import threading

from contracts.errors import BudgetExceededError

# Approximate USD per 1M tokens (input, output)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-20b": (0.10, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.75),
    "qwen/qwen3.8-27b": (0.20, 0.60),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "ollama": (0.0, 0.0),
    "fake-model-v1": (0.0, 0.0),
}


def estimate_cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    """Estimate USD cost for a single model call."""
    price_in, price_out = MODEL_PRICING_PER_1M.get(model, (0.50, 1.50))
    return round((tokens_in * price_in + tokens_out * price_out) / 1_000_000.0, 8)


class BudgetGuard:
    """Thread-safe hard spending cap that stops calls once reached."""

    def __init__(self, monthly_budget_usd: float) -> None:
        self._limit = monthly_budget_usd
        self._spent = 0.0
        self._lock = threading.Lock()

    @property
    def spent_usd(self) -> float:
        with self._lock:
            return round(self._spent, 8)

    @property
    def limit_usd(self) -> float:
        return self._limit

    def check(self) -> None:
        with self._lock:
            if self._limit > 0 and self._spent >= self._limit:
                raise BudgetExceededError(
                    f"Monthly LLM budget exceeded: spent ${self._spent:.6f} >= limit ${self._limit:.6f}"
                )

    def record(self, amount_usd: float) -> float:
        with self._lock:
            self._spent += max(0.0, amount_usd)
            return self._spent
