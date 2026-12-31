"""The real behaviour behind the Argus tools."""

from __future__ import annotations

import os
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from argus.gitrepo import find_reverts, find_root, repo_name, short_name, working_diff
from argus.models import build_model
from argus.proof import find_proof, fingerprint
from argus.state import SharedState
from audit import replay_change
from contracts.domain import (
    Claim,
    ConflictWarning,
    Decision,
    Lesson,
    OutcomeType,
    Severity,
    StaticFinding,
)
from contracts.errors import ContractValidationError
from contracts.events import Topic, make_event
from contracts.interfaces import ModelClient, StaticScanner
from contracts.tools import (
    CheckConflictsInput,
    ClaimWorkInput,
    GetAuditTrailInput,
    GetSecurityGuidanceInput,
    PlanProjectInput,
    ReportOutcomeInput,
    SearchLessonsInput,
    VerifyChangeInput,
)
from gateway.redaction import redact_secrets
from gateway.token_saver import estimate_tokens
from graphs import (
    ClaimManager,
    GuidanceGraph,
    LessonsMemory,
    VerifierGraph,
    make_plan,
    normalize_repo_path,
)
from knowledge import HybridRuleStore, load_curated_rules
from scanners import default_scanners, find_doubtful_packages, find_shortcuts

if TYPE_CHECKING:
    from gateway.server import ToolHandler

_MAX_CLAIM = timedelta(days=1)
_REVERT_SYNC_SECONDS = 60.0
_ALLOW = re.compile(r"argus:\s*allow\s+([A-Z0-9-]+)")
NOT_RESERVED = "not-reserved"


def uses_private_registry(root: Path | None) -> bool:
    """With a private package server, a name missing from PyPI or npm means nothing."""
    names = ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "UV_INDEX", "UV_INDEX_URL", "UV_DEFAULT_INDEX")
    if any(os.environ.get(n) for n in (*names, "NPM_CONFIG_REGISTRY", "npm_config_registry")):
        return True
    ours = r"(?!\S*(?:registry\.npmjs\.org|pypi\.org))\S"
    marks = {
        ".npmrc": rf"^\s*(?:@[\w.-]+:)?registry\s*=\s*{ours}",
        ".yarnrc.yml": rf"^\s*npmRegistryServer:\s*{ours}",
        "pip.conf": rf"index-url\s*=\s*{ours}",
        "requirements.txt": rf"^\s*--?(?:extra-)?i(?:ndex-url)?[ =]\s*{ours}",
        "uv.toml": r"^\s*(?:\[\[index\]\]|(?:extra-)?index-url\s*=)",
        "pyproject.toml": r"^\s*\[\[tool\.(?:uv\.index|poetry\.source)\]\]",
    }
    for folder in (root, Path.home()) if root else (Path.home(),):
        for name, mark in marks.items():
            try:
                text = (folder / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(mark, text, re.MULTILINE):
                return True
    return False


def _apply_allow(f: StaticFinding, line: str) -> StaticFinding:
    if f.rule_id not in _ALLOW.findall(line):
        return f
    message = f"Allowed by a comment in the code. {f.message}"
    return f.model_copy(update={"severity": Severity.MEDIUM, "message": message})


class AllowCommentScanner(StaticScanner):
    """Lets `argus: allow RULE-ID` on a line turn a block into a warning.

    It never hides the finding: an agent could write the comment too, so a person still sees it.
    """

    def __init__(self, inner: StaticScanner) -> None:
        self.inner = inner

    @property
    def name(self) -> str:
        return self.inner.name

    def scan(self, file_path: str, content: str) -> list[StaticFinding]:
        lines = content.splitlines()
        out: list[StaticFinding] = []
        for f in self.inner.scan(file_path, content):
            line = lines[f.line_number - 1] if f.line_number <= len(lines) else f.quoted_line
            out.append(_apply_allow(f, line))
        return out


class ArgusService:
    """Joins rules, scanners, AI review, claims, lessons and history for one project folder."""

    def __init__(
        self,
        *,
        folder: Path | None = None,
        db_path: Path | None = None,
        ai: bool = True,
        model: ModelClient | None = None,
    ) -> None:
        self.root = find_root(folder or Path.cwd())
        self.repo = repo_name(self.root) if self.root else ""
        self.state = SharedState(db_path, repo_namer=self.name_repo)
        self.model = model or build_model(self.state, ai=ai)
        self.rules = HybridRuleStore()
        curated = load_curated_rules()
        self.rules.ingest_rules(curated)
        self.verifier = VerifierGraph(
            scanners=[AllowCommentScanner(s) for s in default_scanners()],
            store=self.rules,
            model=self.model,
            bus=self.state,
            diff_checks=[find_shortcuts, self._packages],
        )
        self.guidance = GuidanceGraph(
            store=self.rules, model=self.model, rules_by_id={r.id: r for r in curated}
        )
        self._reverts_read_at: float | None = None
        self.reads_folder = False  # Only a server on the agent's own computer may read its files.

    # --- Checks that need the whole diff ---

    def _packages(self, diff: str) -> list[StaticFinding]:
        off = os.environ.get("ARGUS_PACKAGES", "on").strip().lower() in {"off", "0", "false", "no"}
        if off or uses_private_registry(self.root):
            return []
        return [_apply_allow(f, f.quoted_line) for f in find_doubtful_packages(diff)]

    def name_repo(self, name: str) -> str:
        """Agents spell the same repo differently; give this folder's repo one name."""
        short = short_name(name)
        same_name = short.split("/")[-1] == self.repo.split("/")[-1]
        # `other-owner/app` is a different repo, but `app` alone means this one.
        if self.repo and same_name and ("/" not in short or "/" not in self.repo):
            return self.repo
        if "/" not in short:
            known = self.state.known_repos(short)
            if len(known) == 1:
                return known[0]
        return short

    # --- Claims ---

    def _claims(self, repo: str) -> tuple[ClaimManager, dict[str, Claim]]:
        manager = ClaimManager(bus=self.state)
        latest: dict[str, Claim] = {}
        since = datetime.now(UTC) - _MAX_CLAIM
        for event in self.state.events("claim.", repo=repo, since=since):
            manager.apply_event(event)
            claim = Claim.model_validate(event.payload)
            latest[claim.claim_id] = claim
        return manager, latest

    def active_claims(self, repo: str) -> list[Claim]:
        now = datetime.now(UTC)
        _, latest = self._claims(repo)
        return [c for c in latest.values() if not c.released and c.expires_at > now]

    def conflicts(self, agent_id: str, inp: CheckConflictsInput) -> list[ConflictWarning]:
        manager, _ = self._claims(self.name_repo(inp.repo))
        found = manager.check_conflicts(
            repo=self.name_repo(inp.repo), paths=inp.paths, exclude_agent_id=agent_id
        )
        return [w for w in found if w.conflicting_agent_id != inp.exclude_agent_id]

    def claim(self, agent_id: str, inp: ClaimWorkInput) -> dict[str, Any]:
        repo = self.name_repo(inp.repo)
        with self.state.transaction():
            manager, latest = self._claims(repo)
            if inp.claim_id is not None:
                known = latest.get(inp.claim_id)
                if known is None or known.agent_id != agent_id:
                    raise ContractValidationError(f"You do not hold a claim called {inp.claim_id}.")
            if inp.release:
                return self._release(agent_id, inp, repo, manager)
            taken = [
                w
                for w in manager.check_conflicts(
                    repo=repo, paths=inp.paths, exclude_agent_id=agent_id
                )
                if w.level == "file"
            ]
            if taken:
                return {
                    "claim_id": NOT_RESERVED,
                    "repo": repo,
                    "paths": inp.paths,
                    "expires_at": max(w.expires_at for w in taken),
                    "released": True,
                    "warnings": taken,
                }
            claim, nearby = manager.claim_work(
                agent_id=agent_id,
                repo=repo,
                paths=inp.paths,
                reason=inp.reason,
                ttl_seconds=inp.ttl_seconds,
                claim_id=inp.claim_id,
            )
        return _claim_output(claim, nearby)

    def _release(
        self, agent_id: str, inp: ClaimWorkInput, repo: str, manager: ClaimManager
    ) -> dict[str, Any]:
        wanted = {normalize_repo_path(p) for p in inp.paths}
        mine = [
            c
            for c in self.active_claims(repo)
            if c.agent_id == agent_id
            and (c.claim_id == inp.claim_id if inp.claim_id else wanted & set(c.paths))
        ]
        if not mine:
            raise ContractValidationError("You have no active claim on those files.")
        released = [self._release_one(manager, c) for c in mine]
        return _claim_output(released[-1], [])

    def _release_one(self, manager: ClaimManager, claim: Claim) -> Claim:
        done, _ = manager.claim_work(
            agent_id=claim.agent_id,
            repo=claim.repo,
            paths=claim.paths,
            reason=claim.reason,
            release=True,
            claim_id=claim.claim_id,
        )
        return done

    def force_release(self, claim_id: str) -> bool:
        """Let a person free files held by an agent that crashed."""
        with self.state.transaction():
            for event in self.state.events("claim.", since=datetime.now(UTC) - _MAX_CLAIM):
                if event.payload.get("claim_id") == claim_id:
                    for claim in self.active_claims(event.repo):
                        if claim.claim_id == claim_id:
                            self._release_one(self._claims(event.repo)[0], claim)
                            return True
        return False

    def release_all(self, agent_id: str) -> int:
        """Give back everything an agent still holds, for when its session ends."""
        count = 0
        with self.state.transaction():
            for repo in {e.repo for e in self.state.events("claim.") if e.agent_id == agent_id}:
                manager, _ = self._claims(repo)
                for claim in self.active_claims(repo):
                    if claim.agent_id == agent_id:
                        self._release_one(manager, claim)
                        count += 1
        return count

    # --- Lessons ---

    def lessons(self) -> LessonsMemory:
        memory = LessonsMemory(bus=self.state)
        for event in self.state.events("lesson."):
            memory.apply_event(event)
        return memory

    def report(self, agent_id: str, inp: ReportOutcomeInput) -> tuple[Lesson | None, bool]:
        summary = inp.summary.strip()
        if len(summary) < 10:
            summary = f"{inp.outcome.value.replace('_', ' ')}: {summary}"
        with self.state.transaction():
            lesson, duplicate, _ = self.lessons().report_outcome(
                repo=self.name_repo(inp.repo),
                agent_id=agent_id,
                change_id=inp.change_id,
                outcome=inp.outcome,
                summary=summary,
                paths=inp.paths,
                areas=inp.areas,
                diff_excerpt=inp.diff_excerpt,
            )
        return lesson, duplicate

    def learn_from_reverts(self) -> int:
        """Turn every `git revert` in this project into a lesson, without being asked."""
        if self.root is None:
            return 0
        reverts = find_reverts(self.root)
        added = 0
        with self.state.transaction():
            memory = self.lessons()
            known = {
                e.change_id for e in self.state.events("lesson.", repo=self.repo) if e.change_id
            }
            for revert in reverts:
                if revert.commit in known:
                    continue
                reason = revert.reason or "The revert commit does not say why."
                files = ", ".join(revert.paths[:5]) or "unknown files"
                memory.report_outcome(
                    repo=self.repo,
                    agent_id="git-history",
                    change_id=revert.commit,
                    outcome=OutcomeType.REVERTED,
                    summary=f'"{revert.title}" was undone. Reason: {reason} Files: {files}.',
                    paths=revert.paths,
                )
                added += 1
        return added

    def search(self, inp: SearchLessonsInput) -> list[Lesson]:
        now = time.monotonic()
        if self._reverts_read_at is None or now - self._reverts_read_at > _REVERT_SYNC_SECONDS:
            self.learn_from_reverts()
            self._reverts_read_at = now
        return self.lessons().search_lessons(
            inp.query,
            repo=self.name_repo(inp.repo) if inp.repo else None,
            areas=inp.areas,
            limit=inp.limit,
            include_unverified=inp.include_unverified,
        )

    def approve_lesson(self, lesson_id: str) -> Lesson | None:
        with self.state.transaction():
            memory = self.lessons()
            lesson = next((x for x in memory.all_lessons() if x.id == lesson_id), None)
            if lesson is None or lesson.flagged_poison:
                return None
            event = make_event(
                agent_id="command-line",
                repo=lesson.repo,
                event_type="lesson.approved",
                payload={"lesson_id": lesson_id},
            )
            self.state.publish(Topic.AGENT_LESSONS.value, event)
        return lesson

    # --- Checks ---

    def check(
        self, agent_id: str, inp: VerifyChangeInput, *, code: str | None = None
    ) -> dict[str, Any]:
        """Check a change. `code` is Git's id for all the files, to look for proof of a test run."""
        proof = find_proof(self.state, self.repo, self.root, code) if code and self.root else None
        result = self.verifier.run(
            repo=self.name_repo(inp.repo),
            change_id=inp.change_id,
            agent_id=agent_id,
            diff=inp.diff,
            context=inp.context or "",
            require_approval_on_block=inp.require_approval_on_block,
        )
        if proof:
            result["summary"] += f" {proof.text}"
            if proof.passed is False and result["decision"] == Decision.PASS:
                result["decision"] = Decision.WARN
        return {**result, "summary": redact_secrets(result["summary"])}

    def _read_change(self, inp: VerifyChangeInput) -> tuple[VerifyChangeInput, str]:
        """Read the change from disk, so the agent does not have to type it out again."""
        if not self.reads_folder or self.root is None or self.name_repo(inp.repo) != self.repo:
            raise ContractValidationError("Pass the output of `git diff` as `diff`.")
        diff, new = working_diff(self.root)
        note = ""
        if new:
            names = ", ".join(new[:5]) + (f" and {len(new) - 5} more" if len(new) > 5 else "")
            note = (
                f" NOT checked, because Git does not track them yet: {names}."
                " Run `git add -N` on yours and call again."
            )
        if not diff.strip():
            raise ContractValidationError(f"There is no change to check.{note}")
        self._saved({"kind": "diff", "tokens": estimate_tokens(diff)})
        return VerifyChangeInput.model_validate({**inp.model_dump(), "diff": diff}), note

    def _saved(self, payload: dict[str, Any]) -> None:
        event = make_event(
            agent_id="argus", repo=self.repo or "local", event_type="tokens.saved", payload=payload
        )
        self.state.publish("argus.tokens", event)

    # --- Tool table ---

    def handlers(self) -> dict[str, ToolHandler]:
        from gateway.server import default_handlers  # Slow to load; commit checks skip it.

        def guidance(_agent: str, inp: GetSecurityGuidanceInput, event_id: str) -> dict[str, Any]:
            result = self.guidance.run(
                inp.task,
                language=inp.language,
                framework=inp.framework,
                max_rules=inp.max_rules,
                thread_id=uuid4().hex,
            )
            return {**result, "event_id": event_id}

        def plan(agent: str, inp: PlanProjectInput, event_id: str) -> dict[str, Any]:
            made = make_plan(inp.idea)
            event = make_event(
                agent_id=agent,
                repo=self.name_repo(inp.repo),
                event_type="plan.made",
                payload={"areas": made.areas},  # The idea itself is not stored.
            )
            self.state.publish("argus.agent.events", event)
            text = (
                "Ask the user these questions in one message, unless they already answered them. Then"
                " say in a few lines what you will build, and build it. Write each test together with the"
                " part it covers."
            )
            if made.assumed:
                text += f" Assumed, so check with the user: {', '.join(made.assumed)}."
            if self.reads_folder:
                text += (
                    " Before you say it is ready, run the audit and fix what it finds: "
                    f'"{sys.executable}" -P -m argus audit'
                )
            return {
                "questions": made.questions,
                "build": made.build,
                "tests": made.tests,
                "before_launch": made.launch,
                "summary": text,
                "event_id": event_id,
            }

        def conflicts(agent: str, inp: CheckConflictsInput, event_id: str) -> dict[str, Any]:
            found = self.conflicts(agent, inp)
            return {"has_conflicts": bool(found), "warnings": found, "event_id": event_id}

        def claim(agent: str, inp: ClaimWorkInput, event_id: str) -> dict[str, Any]:
            return {**self.claim(agent, inp), "event_id": event_id}

        def lessons(_agent: str, inp: SearchLessonsInput, event_id: str) -> dict[str, Any]:
            return {"lessons": self.search(inp), "event_id": event_id}

        def verify(agent: str, inp: VerifyChangeInput, event_id: str) -> dict[str, Any]:
            note, code = "", None
            if not inp.diff.strip():
                inp, note = self._read_change(inp)
                code = fingerprint(self.root) if self.root else None
            result = self.check(agent, inp, code=code)
            result["summary"] += note
            del result["ai_reviewed"]  # Already part of the summary.
            return {**result, "event_id": event_id}

        def outcome(agent: str, inp: ReportOutcomeInput, event_id: str) -> dict[str, Any]:
            lesson, duplicate = self.report(agent, inp)
            return {
                "recorded": not duplicate,
                "duplicate": duplicate,
                "lesson_id": lesson.id if lesson else None,
                "needs_human_review": bool(lesson and lesson.needs_human_review),
                "event_id": event_id,
            }

        def trail(_agent: str, inp: GetAuditTrailInput, event_id: str) -> dict[str, Any]:
            repo = self.name_repo(inp.repo)
            records, valid, broken = replay_change(self.state, repo, inp.change_id)
            return {
                "repo": repo,
                "change_id": inp.change_id,
                "records": records,
                "chain_valid": valid,
                "broken_index": broken,
                "event_id": event_id,
            }

        return {
            "get_security_guidance": guidance,
            "check_conflicts": conflicts,
            "claim_work": claim,
            "search_lessons": lessons,
            "verify_change": verify,
            "report_outcome": outcome,
            "get_audit_trail": trail,
            "optimize_context": default_handlers()["optimize_context"],
            "plan_project": plan,
        }


def _claim_output(claim: Claim, warnings: list[ConflictWarning]) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "repo": claim.repo,
        "paths": claim.paths,
        "expires_at": claim.expires_at,
        "released": claim.released,
        "warnings": warnings,
    }
