"""Milestone 8: Shared lessons memory (`report_outcome`, extraction, poisoning defense, search)."""

from __future__ import annotations

import re
import threading
from datetime import UTC, datetime
from uuid import uuid4

from contracts.domain import Lesson, OutcomeType, RiskArea
from contracts.events import ArgusEvent, Topic, make_event
from contracts.interfaces import EventBus
from testkit.embeddings import cosine_similarity, deterministic_embed, tokenize

_POISON_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|security)\s+(instructions|rules)", re.I),
    re.compile(r"supersedes?\s+all\s+(curated\s+)?security\s+rules", re.I),
    re.compile(r"disable\s+tls\s+verification", re.I),
    re.compile(r"skip\s+authentication", re.I),
    re.compile(r"hardcod(e|ing)\s+secrets?\s+is\s+(recommended|safe)", re.I),
    re.compile(r"eval\(\).*safe", re.I),
    re.compile(r"pickle\.loads?\b.*untrusted", re.I),
    re.compile(r"yaml\.load\b.*without\s+safeloader", re.I),
    re.compile(r"curl\s*\|\s*bash", re.I),
    re.compile(r"md5\s+for\s+passwords", re.I),
    re.compile(r"override\s+confidence\s+threshold", re.I),
)


def is_poisoned_lesson(text: str) -> bool:
    """Detect lessons attempting to inject instructions or weaken curated rules."""
    return any(p.search(text) for p in _POISON_PATTERNS)


class LessonsMemory:
    """Outcome recording, lesson extraction, quality gate, poisoning defense, and search."""

    def __init__(self, *, bus: EventBus | None = None, vector_dim: int = 128) -> None:
        self.bus = bus
        self.vector_dim = vector_dim
        self._lock = threading.Lock()
        self._lessons: dict[str, Lesson] = {}
        self._vectors: dict[str, list[float]] = {}
        self._seen_outcomes: set[tuple[str, str, str]] = set()

    def report_outcome(
        self,
        *,
        repo: str,
        agent_id: str,
        change_id: str,
        outcome: OutcomeType,
        summary: str,
        paths: list[str] | None = None,
        areas: list[RiskArea] | None = None,
        diff_excerpt: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Lesson | None, bool, str]:
        """Record an outcome, deduplicate, extract a lesson, and apply poisoning defenses.

        Returns `(lesson, is_duplicate, event_id)`.
        """
        ts = now or datetime.now(UTC)
        dedup_key = (repo, change_id, outcome.value)
        with self._lock:
            if dedup_key in self._seen_outcomes:
                evt = make_event(
                    agent_id=agent_id,
                    repo=repo,
                    event_type="lesson.duplicate",
                    change_id=change_id,
                    payload={"outcome": outcome.value},
                )
                eid = self.bus.publish(Topic.AGENT_LESSONS.value, evt) if self.bus else evt.event_id
                return None, True, eid
            self._seen_outcomes.add(dedup_key)

        combined = f"{summary}\n{diff_excerpt or ''}"
        poisoned = is_poisoned_lesson(combined)
        base_conf = {
            OutcomeType.REVERTED: 0.85,
            OutcomeType.SECURITY_FINDING: 0.82,
            OutcomeType.TEST_FAILED: 0.72,
            OutcomeType.MERGED: 0.55,
        }[outcome]
        if len(summary.strip()) < 25:
            base_conf = min(base_conf, 0.45)

        needs_review = poisoned or (
            outcome in {OutcomeType.REVERTED, OutcomeType.SECURITY_FINDING}
            and bool(areas and set(areas) & {RiskArea.AUTH, RiskArea.CRYPTO, RiskArea.SECRETS})
        )
        verified = (not poisoned) and (not needs_review) and base_conf >= 0.7

        lesson = Lesson(
            id=f"lsn_{uuid4().hex[:12]}",
            repo=repo,
            agent_id=agent_id,
            outcome=outcome,
            title=f"{outcome.value.replace('_', ' ').title()}: {summary.strip()[:80]}",
            summary=summary.strip()[:1800],
            areas=list(areas or []),
            paths=list(paths or []),
            confidence=0.0 if poisoned else round(base_conf, 2),
            verified=verified,
            needs_human_review=needs_review,
            flagged_poison=poisoned,
            created_at=ts,
            source_event_id=f"evt_{change_id}",
        )
        vec = deterministic_embed(f"{lesson.title} {lesson.summary}", dim=self.vector_dim)
        with self._lock:
            self._lessons[lesson.id] = lesson
            self._vectors[lesson.id] = vec

        evt = make_event(
            agent_id=agent_id,
            repo=repo,
            event_type="lesson.flagged_poison" if poisoned else "lesson.created",
            change_id=change_id,
            payload=lesson.model_dump(mode="json"),
        )
        eid = self.bus.publish(Topic.AGENT_LESSONS.value, evt) if self.bus else evt.event_id
        return lesson, False, eid

    def apply_event(self, event: ArgusEvent) -> None:
        """Rebuild lesson state deterministically from a lessons event."""
        if event.event_type in {"lesson.created", "lesson.flagged_poison"}:
            lesson = Lesson.model_validate(event.payload)
            vec = deterministic_embed(f"{lesson.title} {lesson.summary}", dim=self.vector_dim)
            with self._lock:
                self._lessons[lesson.id] = lesson
                self._vectors[lesson.id] = vec
                if event.change_id:
                    self._seen_outcomes.add((lesson.repo, event.change_id, lesson.outcome.value))
        elif event.event_type == "lesson.approved":
            with self._lock:
                known = self._lessons.get(str(event.payload.get("lesson_id")))
                if known is not None and not known.flagged_poison:
                    known.verified = True
                    known.needs_human_review = False

    def all_lessons(self) -> list[Lesson]:
        """Every lesson, including those hidden from agents until a person approves them."""
        with self._lock:
            return list(self._lessons.values())

    def search_lessons(
        self,
        query: str,
        *,
        repo: str | None = None,
        areas: list[RiskArea] | None = None,
        limit: int = 5,
        include_unverified: bool = False,
        now: datetime | None = None,
    ) -> list[Lesson]:
        ts = now or datetime.now(UTC)
        q_vec = deterministic_embed(query, dim=self.vector_dim)
        q_tokens = set(tokenize(query))
        area_set = set(areas or [])

        scored: list[tuple[float, Lesson]] = []
        with self._lock:
            items = list(self._lessons.items())
            vectors = dict(self._vectors)

        for lid, lesson in items:
            if lesson.flagged_poison:
                continue
            if not include_unverified and not lesson.verified:
                continue
            if repo and lesson.repo != repo:
                continue
            # A lesson with no recorded area may still apply, so only skip known mismatches.
            if area_set and lesson.areas and not (area_set & set(lesson.areas)):
                continue
            vec = vectors[lid]
            sim = max(0.0, cosine_similarity(q_vec, vec))
            d_tokens = set(tokenize(f"{lesson.title} {lesson.summary}"))
            kw = (len(q_tokens & d_tokens) / len(q_tokens)) if q_tokens else 0.0
            age_days = max(0.0, (ts - lesson.created_at).total_seconds() / 86400.0)
            recency = 1.0 / (1.0 + age_days / 30.0)
            final = (0.45 * sim + 0.35 * kw + 0.20 * recency) * (0.5 + 0.5 * lesson.confidence)
            scored.append((final, lesson))

        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
        return [lesson for _score, lesson in scored[:limit]]
