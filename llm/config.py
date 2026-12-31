"""Configuration models for the provider-agnostic Argus LLM layer."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    base_url: str
    api_key_env: str
    kind: str = Field(
        default="openai_compatible", pattern=r"^(openai_compatible|anthropic|google)$"
    )
    timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)


class RoleConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_provider: str
    primary_model: str
    fallback_provider: str | None = None
    fallback_model: str | None = None
    max_tokens: int = Field(default=1024, ge=64, le=16384)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=2, ge=0, le=5)


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    providers: dict[str, ProviderConfig]
    roles: dict[str, RoleConfig]
    monthly_budget_usd: float = Field(default=25.0, ge=0.0)
    embedding_model: str = "argus-hash-v1"
    embedding_dim: int = Field(default=128, ge=16, le=4096)


def default_llm_config() -> LLMConfig:
    """Default configuration with Groq as the primary hosted provider."""
    return LLMConfig(
        providers={
            "groq": ProviderConfig(
                name="groq",
                base_url="https://api.groq.com/openai/v1",
                api_key_env="GROQ_API_KEY",
                kind="openai_compatible",
            ),
            "openai": ProviderConfig(
                name="openai",
                base_url="https://api.openai.com/v1",
                api_key_env="OPENAI_API_KEY",
                kind="openai_compatible",
            ),
            "ollama": ProviderConfig(
                name="ollama",
                base_url="http://localhost:11434/v1",
                api_key_env="OLLAMA_API_KEY",
                kind="openai_compatible",
            ),
            "anthropic": ProviderConfig(
                name="anthropic",
                base_url="https://api.anthropic.com/v1",
                api_key_env="ANTHROPIC_API_KEY",
                kind="anthropic",
            ),
            "google": ProviderConfig(
                name="google",
                base_url="https://generativelanguage.googleapis.com/v1beta",
                api_key_env="GOOGLE_API_KEY",
                kind="google",
            ),
        },
        roles={
            "classifier": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-20b",
                fallback_provider="groq",
                fallback_model="qwen/qwen3.8-27b",
                max_tokens=512,
            ),
            "rewriter": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-20b",
                fallback_provider="groq",
                fallback_model="qwen/qwen3.8-27b",
                max_tokens=512,
            ),
            "grader": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-20b",
                fallback_provider="groq",
                fallback_model="qwen/qwen3.8-27b",
                max_tokens=256,
            ),
            "judge": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-120b",
                fallback_provider="openai",
                fallback_model="gpt-4o-mini",
                max_tokens=1536,
            ),
            "lesson": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-120b",
                fallback_provider="groq",
                fallback_model="qwen/qwen3.8-27b",
                max_tokens=768,
            ),
            "default": RoleConfig(
                primary_provider="groq",
                primary_model="openai/gpt-oss-20b",
                fallback_provider="groq",
                fallback_model="qwen/qwen3.8-27b",
                max_tokens=1024,
            ),
        },
    )
