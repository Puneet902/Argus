"""In-memory fakes implementing every frozen interface in `contracts`."""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from pydantic import BaseModel

from contracts.domain import AuditRecord, ModelResponse, SearchHit, StaticFinding, UsageRecord
from contracts.errors import BusError, EmbeddingMismatchError, ProviderError, TamperDetectedError
from contracts.events import ArgusEvent, validate_event_dict
from contracts.interfaces import AuditStore, EventBus, ModelClient, StaticScanner, VectorStore
from testkit.embeddings import cosine_similarity, deterministic_embed, tokenize

T = TypeVar("T", bound=BaseModel)


class FakeEventBus(EventBus):
    """Thread-safe in-memory EventBus with failure-injection controls."""

    def __init__(self, *, fail_publish: bool = False, healthy: bool = True) -> None:
        self._lock = threading.Lock()
        self._topics: dict[str, list[ArgusEvent]] = defaultdict(list)
        self._seen_ids: set[str] = set()
        self.fail_publish = fail_publish
        self.healthy = healthy

    def publish(self, topic: str, event: ArgusEvent) -> str:
        if self.fail_publish:
            raise BusError(f"Simulated bus publish failure for topic {topic}")
        validated = validate_event_dict(event.model_dump())
        with self._lock:
            if validated.event_id not in self._seen_ids:
                self._topics[topic].append(validated)
                self._seen_ids.add(validated.event_id)
        return validated.event_id

    def consume(self, topic: str, *, limit: int = 100) -> list[ArgusEvent]:
        with self._lock:
            return list(self._topics.get(topic, [])[:limit])

    def all_events(self, topic: str) -> list[ArgusEvent]:
        with self._lock:
            return list(self._topics.get(topic, []))

    def health(self) -> bool:
        return self.healthy


class FakeVectorStore(VectorStore):
    """In-memory hybrid vector + keyword store honoring embedding invariants."""

    def __init__(self, *, embedding_model: str = "argus-hash-v1", vector_dim: int = 128) -> None:
        self._embedding_model = embedding_model
        self._vector_dim = vector_dim
        self._lock = threading.Lock()
        self._docs: dict[str, tuple[str, list[float], dict[str, Any]]] = {}

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    @property
    def vector_dim(self) -> int:
        return self._vector_dim

    def upsert(
        self,
        doc_id: str,
        text: str,
        embedding: Sequence[float],
        metadata: dict[str, Any],
    ) -> None:
        if len(embedding) != self._vector_dim:
            raise EmbeddingMismatchError(
                f"Expected dim {self._vector_dim}, got {len(embedding)} for {doc_id}"
            )
        doc_model = metadata.get("embedding_model")
        if doc_model is not None and doc_model != self._embedding_model:
            raise EmbeddingMismatchError(
                f"Index uses {self._embedding_model}, document used {doc_model}"
            )
        with self._lock:
            self._docs[doc_id] = (text, list(embedding), dict(metadata))

    def delete(self, doc_id: str) -> None:
        with self._lock:
            self._docs.pop(doc_id, None)

    def _matches_filters(self, metadata: dict[str, Any], filters: dict[str, Any] | None) -> bool:
        if not filters:
            return True
        for key, expected in filters.items():
            actual = metadata.get(key)
            if isinstance(expected, list):
                if isinstance(actual, list):
                    if not any(item in actual for item in expected):
                        return False
                elif actual not in expected:
                    return False
            elif isinstance(actual, list):
                if expected not in actual:
                    return False
            elif actual != expected:
                return False
        return True

    def search(
        self,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[SearchHit]:
        if len(query_embedding) != self._vector_dim:
            raise EmbeddingMismatchError(
                f"Expected query dim {self._vector_dim}, got {len(query_embedding)}"
            )
        q_tokens = set(tokenize(query))
        q_vec = list(query_embedding)
        hits: list[SearchHit] = []
        with self._lock:
            snapshot = list(self._docs.items())
        for doc_id, (text, vec, meta) in snapshot:
            if meta.get("deleted") is True:
                continue
            if not self._matches_filters(meta, filters):
                continue
            v_score = max(0.0, cosine_similarity(q_vec, vec))
            d_tokens = set(tokenize(text))
            kw_score = (len(q_tokens & d_tokens) / len(q_tokens)) if q_tokens else 0.0
            score = 0.55 * v_score + 0.45 * kw_score
            hits.append(SearchHit(doc_id=doc_id, score=round(score, 6), text=text, metadata=meta))
        hits.sort(key=lambda h: (-h.score, h.doc_id))
        return hits[:top_k]


class FakeModelClient(ModelClient):
    """Configurable fake ModelClient supporting canned responses & failure modes."""

    def __init__(
        self,
        *,
        canned_text: str = "OK",
        canned_structured: Callable[[type[Any], str], BaseModel] | None = None,
        mode: str = "ok",
        vector_dim: int = 128,
    ) -> None:
        self.canned_text = canned_text
        self.canned_structured = canned_structured
        self.mode = mode  # ok | timeout | garbage | empty
        self.vector_dim = vector_dim
        self.calls: list[dict[str, Any]] = []

    def _usage(self, role: str, prompt: str, content: str) -> UsageRecord:
        return UsageRecord(
            model="fake-model-v1",
            provider="fake",
            role=role,
            tokens_in=max(1, len(prompt) // 4),
            tokens_out=max(0, len(content) // 4),
            latency_ms=1.0,
            estimated_cost_usd=0.0,
        )

    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        role: str = "default",
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> ModelResponse:
        self.calls.append({"method": "complete", "role": role, "prompt": prompt, "system": system})
        if self.mode == "timeout":
            raise ProviderError("Simulated model timeout")
        if self.mode == "empty":
            return ModelResponse(content="", usage=self._usage(role, prompt, ""))
        if self.mode == "garbage":
            content = "<<<not-json-garbage>>>"
            return ModelResponse(content=content, usage=self._usage(role, prompt, content))
        return ModelResponse(
            content=self.canned_text,
            usage=self._usage(role, prompt, self.canned_text),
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
        self.calls.append(
            {"method": "complete_structured", "role": role, "schema": schema.__name__}
        )
        if self.mode == "timeout":
            raise ProviderError("Simulated model timeout")
        if self.mode == "garbage":
            raise ProviderError("Model returned invalid JSON that does not match schema")
        if self.mode == "empty":
            raise ProviderError("Model returned empty response")
        if self.canned_structured is not None:
            parsed = self.canned_structured(schema, prompt)
            if not isinstance(parsed, schema):
                parsed = schema.model_validate(parsed.model_dump())
            raw = json.dumps(parsed.model_dump(mode="json"))
            return parsed, ModelResponse(content=raw, usage=self._usage(role, prompt, raw))
        parsed = schema.model_validate(json.loads(self.canned_text))
        return parsed, ModelResponse(
            content=self.canned_text, usage=self._usage(role, prompt, self.canned_text)
        )

    def embed(self, texts: Sequence[str], *, model: str | None = None) -> list[list[float]]:
        if self.mode == "timeout":
            raise ProviderError("Simulated embedding timeout")
        return [deterministic_embed(t, dim=self.vector_dim) for t in texts]


class FakeStaticScanner(StaticScanner):
    """In-memory StaticScanner returning preset findings."""

    def __init__(
        self, *, name: str = "fake-scanner", findings: list[StaticFinding] | None = None
    ) -> None:
        self._name = name
        self._findings = list(findings or [])

    @property
    def name(self) -> str:
        return self._name

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        return [f for f in self._findings if f.file_path == file_path]


class FakeAuditStore(AuditStore):
    """Append-only in-memory AuditStore forbidding overwrites."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: list[AuditRecord] = []

    def append(self, record: AuditRecord) -> None:
        with self._lock:
            if record.index != len(self._records):
                raise TamperDetectedError(
                    f"Append-only violation: expected index {len(self._records)}, got {record.index}",
                    broken_index=record.index,
                )
            self._records.append(record.model_copy(deep=True))

    def read_all(self) -> list[AuditRecord]:
        with self._lock:
            return [r.model_copy(deep=True) for r in self._records]

    def read_by_change(self, repo: str, change_id: str) -> list[AuditRecord]:
        with self._lock:
            return [
                r.model_copy(deep=True)
                for r in self._records
                if r.repo == repo and r.change_id == change_id
            ]
