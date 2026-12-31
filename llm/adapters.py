"""HTTP provider adapters for Groq/OpenAI-compatible, Anthropic, and Google Gemini."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from dotenv import load_dotenv

from contracts.domain import ModelResponse, UsageRecord
from contracts.errors import ProviderError
from llm.config import ProviderConfig
from llm.cost import estimate_cost_usd

load_dotenv()


class ProviderAdapter:
    """Base HTTP adapter converting Argus requests to a provider API."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._client = http_client

    def _get_api_key(self) -> str:
        key = os.environ.get(self.config.api_key_env, "")
        if not key and self.config.name != "ollama":
            raise ProviderError(
                f"Missing API key env var {self.config.api_key_env} for provider {self.config.name}"
            )
        return key or "ollama-local"

    def _post(
        self, url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
    ) -> dict[str, Any]:
        try:
            if self._client is not None:
                resp = self._client.post(url, headers=headers, json=payload, timeout=timeout)
            else:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Timeout calling {self.config.name}: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error calling {self.config.name}: {exc}") from exc

        if resp.status_code == 429:
            raise ProviderError(f"Rate limit (429) from {self.config.name}")
        if resp.status_code >= 400:
            raise ProviderError(f"Provider {self.config.name} returned HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError(f"Invalid JSON from {self.config.name}") from exc
        if not isinstance(data, dict):
            raise ProviderError(f"Unexpected payload type from {self.config.name}")
        return data

    def complete(
        self,
        *,
        model: str,
        prompt: str,
        system: str,
        role: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> ModelResponse:
        start = time.perf_counter()
        if self.config.kind == "anthropic":
            content, tin, tout, raw = self._call_anthropic(
                model, prompt, system, temperature, max_tokens, timeout
            )
        elif self.config.kind == "google":
            content, tin, tout, raw = self._call_google(
                model, prompt, system, temperature, max_tokens, timeout
            )
        else:
            content, tin, tout, raw = self._call_openai_compat(
                model, prompt, system, temperature, max_tokens, timeout
            )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        usage = UsageRecord(
            model=model,
            provider=self.config.name,
            role=role,
            tokens_in=tin,
            tokens_out=tout,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(model, tin, tout),
        )
        return ModelResponse(content=content, usage=usage, raw=raw)

    def _call_openai_compat(
        self,
        model: str,
        prompt: str,
        system: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> tuple[str, int, int, dict[str, Any]]:
        api_key = self._get_api_key()
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        data = self._post(
            f"{self.config.base_url.rstrip('/')}/chat/completions",
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout,
        )
        try:
            content = str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                f"Malformed OpenAI-compatible response from {self.config.name}"
            ) from exc
        usage = data.get("usage") or {}
        return (
            content,
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            data,
        )

    def _call_anthropic(
        self,
        model: str,
        prompt: str,
        system: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> tuple[str, int, int, dict[str, Any]]:
        api_key = self._get_api_key()
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        data = self._post(
            f"{self.config.base_url.rstrip('/')}/messages",
            {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            payload,
            timeout,
        )
        try:
            content = str(data["content"][0]["text"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Malformed Anthropic response") from exc
        usage = data.get("usage") or {}
        return content, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)), data

    def _call_google(
        self,
        model: str,
        prompt: str,
        system: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> tuple[str, int, int, dict[str, Any]]:
        api_key = self._get_api_key()
        payload: dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"{self.config.base_url.rstrip('/')}/models/{model}:generateContent?key={api_key}"
        data = self._post(url, {"Content-Type": "application/json"}, payload, timeout)
        try:
            content = str(data["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Malformed Google Gemini response") from exc
        usage = data.get("usageMetadata") or {}
        return (
            content,
            int(usage.get("promptTokenCount", 0)),
            int(usage.get("candidatesTokenCount", 0)),
            data,
        )
