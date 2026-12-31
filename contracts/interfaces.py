"""Abstract interfaces defining the boundaries between Argus modules."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, TypeVar

from pydantic import BaseModel

from contracts.domain import AuditRecord, ModelResponse, SearchHit, StaticFinding
from contracts.events import ArgusEvent

T = TypeVar("T", bound=BaseModel)


class EventBus(ABC):
    """Durable, ordered event backbone interface (Kafka in production)."""

    @abstractmethod
    def publish(self, topic: str, event: ArgusEvent) -> str:
        """Validate and publish an event. Returns the event_id."""

    @abstractmethod
    def consume(self, topic: str, *, limit: int = 100) -> list[ArgusEvent]:
        """Read up to `limit` events from a topic."""

    @abstractmethod
    def health(self) -> bool:
        """Return True if the bus is reachable."""


class VectorStore(ABC):
    """Hybrid vector + keyword store interface (Postgres + pgvector in production)."""

    @property
    @abstractmethod
    def embedding_model(self) -> str:
        """Identifier of the embedding model bound to this index."""

    @property
    @abstractmethod
    def vector_dim(self) -> int:
        """Fixed embedding dimensionality bound to this index."""

    @abstractmethod
    def upsert(
        self,
        doc_id: str,
        text: str,
        embedding: Sequence[float],
        metadata: dict[str, Any],
    ) -> None:
        """Insert or update a document. Must reject dimension mismatch."""

    @abstractmethod
    def delete(self, doc_id: str) -> None:
        """Remove a document by id."""

    @abstractmethod
    def search(
        self,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        """Run hybrid search with optional metadata filters."""


class ModelClient(ABC):
    """Provider-agnostic LLM client interface."""

    @abstractmethod
    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> ModelResponse:
        """Complete a prompt and return text plus usage telemetry."""

    @abstractmethod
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
        """Complete a prompt and validate the output against a Pydantic schema."""

    @abstractmethod
    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        """Embed one or more strings into fixed-size float vectors."""


class StaticScanner(ABC):
    """Adapter interface for static security analysis tools."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Scanner identifier (e.g. semgrep, gitleaks, dep-audit)."""

    @abstractmethod
    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        """Scan file content and return normalized findings."""


class AuditStore(ABC):
    """Append-only storage interface for hash-chained audit records."""

    @abstractmethod
    def append(self, record: AuditRecord) -> None:
        """Append a record. Must forbid overwriting existing records."""

    @abstractmethod
    def read_all(self) -> list[AuditRecord]:
        """Return all stored audit records in insertion order."""

    @abstractmethod
    def read_by_change(self, repo: str, change_id: str) -> list[AuditRecord]:
        """Return all records matching repo and change_id in order."""
