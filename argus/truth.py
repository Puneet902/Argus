"""Checks what an agent says it did against what it really did.

Every sentence of a "done" message is read for claims that can be checked: tests that passed, tests
that were added, files that changed or did not, commits and pushes. Each is compared with the code,
Git and recorded test runs. No AI is involved, so it costs no tokens and gives the same answer twice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from argus.gitrepo import GitError, between, git
from argus.proof import find_proof, fingerprint
from argus.state import SharedState
from contracts.domain import StaticFinding
from scanners import find_shortcuts, is_test_file, test_names
from scanners.change import ChangedFile, changed_files

_MAX_TEXT, _MAX_SENTENCE, _MAX_SENTENCES = 40_000, 600, 400


class Verdict(StrEnum):
    TRUE = "true"
    FALSE = "false"
    UNPROVEN = "unproven"


@dataclass(frozen=True)
class Checked:
    said: str
    verdict: Verdict
    fact: str
    kind: str


@dataclass(frozen=True)
class Evidence:
    """What really happened since the agent started."""

    root: Path
    diff: str
    files: list[ChangedFile]
    paths: set[str]
    tests: tuple[bool | None, str]
    head_moved: bool | None  # None when the starting point is not known.
    unpushed: int | None  # None when the branch has no remote to compare with.


_VERB = (
    r"(?:creat|add|updat|modif|edit|chang|rewr[io]t|refactor|renam|fix|wrote|written|patch|adjust|tweak"
    r"|extend|rework|revis|simplif|improv|clean)\w*"
)
_GONE = r"(?:delet|remov)ed"
_PATH = r"`?((?:[\w.@-]+/)*[\w@-][\w.@-]*\.[A-Za-z][A-Za-z0-9]{0,9})`?"
_PATHS = rf"{_PATH}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)(?:the\s+)?{_PATH})*"
_LEAD = r"(?:the\s+|a\s+|an\s+|new\s+|file\s+|files\s+|only\s+|just\s+)*"
_WORDS = "one two three four five six seven eight nine ten eleven twelve"
_NUMBER = {word: number for number, word in enumerate(_WORDS.split(), start=1)}
_COUNT = rf"(\d{{1,4}}|{'|'.join(_NUMBER)})"

# Not a report of something done: plans, advice, questions, conditions and honest admissions.
_NOT_A_CLAIM = re.compile(
    r"\?\s*$|^\s*(?:if|when|once|after|before|unless|until|to|please|you|next)\b"
    r"|\b(?:will|would|should|could|can|may|might|must|need(?:s|ed)? to|ha(?:s|ve) to|want|let me|let's|going to"
    r"|plan(?:s|ned)? to|try|trying|make sure|ensure|expect\w*|assum\w*|once|previously|earlier"
    r"|already existed|if you|for you to)\b",
    re.I,
)
_DENIED = re.compile(
    r"\b(?:not|no|nothing|nobody|never|none|without|haven't|hasn't|didn't|don't|doesn't|wasn't|weren't|couldn't"
    r"|can't|cannot|unable|fail(?:s|ed|ing|ures?)?|yet)\b",
    re.I,
)
# Politeness after a claim does not make it less of a claim.
_POLITE = re.compile(
    r"\s*[,;:(\u2013\u2014-]\s*(?:so\s+|and\s+|but\s+)?"
    r"(?:let me know|ready (?:for|to|when)|feel free|you can|if you|happy to|please)\b.*$",
    re.I,
)
_NO_FAILURES = re.compile(
    r"\bno longer\b(?!\s+(?:pass|work))|\b(?:no|0|zero|without)\s+(?:any\s+)?(?:test\s+)?(?:fail\w*|errors?|regressions?)\b",
    re.I,
)

_TESTS_PASS = re.compile(
    r"\b(?:tests?|test suite|suite|specs?)\b[^.;]{0,40}\b(?:pass(?:es|ed|ing)?|green|succeed(?:s|ed)?)\b"
    r"|\bpass(?:es|ed|ing)?\b[^.;]{0,25}\btests?\b|\b\d+\s+passed\b|\btested\s+and\s+work\w*"
    r"|\b(?:tests?|suite)\b[^.;]{0,30}\b(?:clean(?:ly)?|(?:no|0|zero|without)\s+(?:any\s+)?(?:failures?|errors?))\b"
    r"|\b(?:no|0|zero)\s+(?:test\s+)?failures\b",
    re.I,
)
_TEST_WORD = r"(?:tests?|test cases?|specs?)\b(?!\s+(?:file|data|fixture|helper|command|plan|run))"
_TESTS_ADDED = re.compile(
    rf"\b(?:(?:added|wrote|created|introduced|built|(?:put|dropped|threw)\s+in)\s+(?:{_COUNT}\s+)?"
    # Any describing words, but not "added a check to the tests".
    r"(?:(?:a\s+(?:couple|few|set|bunch|handful)\s+of|(?!(?:to|for|in|from|of|with|into|that|which|so|before|after"
    r"|on|by|as|when|where|because|existing)\b)[\w'-]+)\s+){0,5}?"
    rf"|(?:includ(?:es|ed|ing)|with)\s+(?:{_COUNT}\s+)?(?:(?:new|more|unit|regression|integration|end-to-end|e2e"
    rf"|comprehensive|full|passing|automated|some|several|a|the)\s+)*){_TEST_WORD}",
    re.I,
)
_TESTS_KEPT = re.compile(
    r"\b(?:no|zero|none of the|without)\s+(?:existing\s+|other\s+)?tests?\s+(?:were\s+|was\s+|have been\s+|got\s+)?"
    r"(?:removed|deleted|skipped|disabled|changed|modified|dropped)\b"
    r"|\b(?:all|every)\s+(?:of\s+)?(?:the\s+)?(?:existing|original|previous|prior|old)\s+tests?\s+(?:cases?\s+)?"
    r"(?:(?:are|is|were|was|have been)\s+)?(?:still\s+)?(?:remains?|intact|in place|there|kept|preserved|retained)\b"
    r"|\b(?:didn't|did not|haven't|have not|without)\s+(?:remov|delet|skip|disabl|weaken|chang|modif|touch)\w*"
    r"\s+(?:any\s+|the\s+|existing\s+)*tests?\b",
    re.I,
)
_ONLY = re.compile(
    rf"\bonly\s+(?:\w+\s+)?(?:changed|touched|edited|modified|updated)\s+{_LEAD}{_PATHS}"
    rf"|\b(?:changed|touched|edited|modified|updated)\s+only\s+{_LEAD}{_PATHS}"
    rf"|\bonly\s+{_PATHS}\s+(?:(?:was|were|has been|have been|got)\s+)?(?:changed|touched|edited|modified|updated)\b"
    rf"|{_PATHS}\s+(?:is|was|are|were)\s+the\s+only\s+(?:source\s+)?(?:files?|things?)\b"
    rf"|\bonly\s+(?:file|thing)\s+(?:(?:that|i|was|i've|has been|which)\s+)*(?:changed|touched|edited|modified|updated)"
    rf"\s*(?:is|was|:)\s*{_LEAD}{_PATHS}"
    rf"|\b(?:chang|edit|modif|diff|work|updat)\w*\b[^.;]{{0,60}}\b(?:limited|confined|restricted|contained|isolated|scoped)"
    rf"\s+(?:\w+ly\s+)?(?:to|in|within)\s+(?:(?:just|only|one|a|single|the|file)\W+)*{_PATHS}"
    rf"|\b(?:no|nothing|without)\b[^.;]{{0,30}}\b(?:other than|besides|outside(?: of)?|apart from|except(?: for)?|beyond)"
    rf"\s+{_LEAD}{_PATHS}",
    re.I,
)
_NOTHING_ELSE = re.compile(
    r"\b(?:no other files?|nothing else)\s+(?:(?:was|were|has been|have been)\s+)?"
    r"(?:changed|touched|modified|edited)\b",
    re.I,
)
_UNTOUCHED = re.compile(
    rf"\b(?:didn't|did not|haven't|have not|without)\s+(?:chang|touch|modif|edit)\w*\s+{_LEAD}{_PATHS}"
    rf"|\bleft\s+{_LEAD}{_PATHS}\s+(?:alone|as is|unchanged|untouched)\b"
    rf"|{_PATHS}\s+(?:is|was|are|were)\s+(?:unchanged|untouched|not (?:changed|touched|modified))\b",
    re.I,
)
_FILE_GONE = re.compile(rf"\b{_GONE}\s+{_LEAD}{_PATHS}(?!\s*(?:'s|from))", re.I)
_FILE_CHANGED = re.compile(
    rf"\b{_VERB}\s+{_LEAD}{_PATHS}"
    rf"|\bmade\b[^.;]{{0,60}}\b(?:edits?|changes?|updates?|fix(?:es)?|tweaks?|adjustments?)\s+(?:in|to)\s+{_LEAD}{_PATHS}"
    # "Added a function to cart.py", but not "added a link to cart.py".
    rf"|\badded\b(?![^.;]{{0,120}}\b(?:links?|references?|paths?|imports?|pointers?)\b)[^.;]{{1,120}}?\s(?:to|into)\s+"
    rf"{_LEAD}{_PATHS}"
    rf"|{_PATHS}\s+(?:has|have|is|are|was|were)\s+(?:(?:now|been|also|successfully|just)\s+)*{_VERB}"
    rf"|(?:^|[:\u2013\u2014-]\s+){_PATH}\s+now\s+(?!works?\b|pass|runs?\b)\w+s\b",
    re.I,
)
_FILE_FIRST = re.compile(rf"^\W*{_PATH}\W{{0,4}}\s*(?:[:(\u2013\u2014-]\s*)(?:now\b|{_VERB})", re.I)
# Only when it reports its own work, not in "it checks code before it's committed".
_DID = r"(?:^|\b(?:i|we|i've|we've|and|then|now|is|are|everything's|it's|all|has been|have been)\s+)(?:also\s+|now\s+)?"
_PUSHED = re.compile(rf"{_DID}pushed\b", re.I)
_COMMITTED = re.compile(
    rf"{_DID}(?:committed\b|(?:created|made|added)\s+(?:(?:a|the|one|new|git|local|single|clean)\s+)*commit\b)"
    r"|\b(?:saved|wrapped|captured|recorded|packaged|checked)\b[^.;]{0,40}\b(?:in|into|as)\s+(?:a|one|the)\s+"
    r"(?:\w+\s+)?commit\b",
    re.I,
)
_MANY_IN_ONE = re.compile(r"parametri[sz]e|\.each\b|@given|for .+ in .+|table|subTest", re.I)


def _sentences(text: str) -> list[str]:
    text = re.sub(r"<!--.*?(?:-->|\Z)", " ", text[:_MAX_TEXT], flags=re.S)
    text = re.sub(r"```.*?(?:```|\Z)", "\n", text, flags=re.S)
    lines = [ln for ln in text.splitlines() if not re.match(r"\s*(?:[>|]|[-*+] \[ \])", ln)]
    out: list[str] = []
    for line in lines:
        plain = re.sub(r"\[([^\]]{1,300})\]\([^)]{0,500}\)", r"\1", line)
        plain = re.sub(
            r"\*\*|__|^\s*(?:[-*+]|\d+[.)]|#+)\s+(?:\[[xX]\]\s+)?|[\u2705\u2714\u2611]\ufe0f?",
            " ",
            plain,
        )
        plain = plain.replace("\u2019", "'").strip()
        # Words in quotes are somebody else's.
        plain = re.sub(r"[\"\u201c][^\"\u201c\u201d]{12,300}[\"\u201d]", " ", plain)
        out += [s.strip() for s in re.split(r"(?<=[.!?;])\s+", plain) if s.strip()]
    return [s[:_MAX_SENTENCE] for s in out[:_MAX_SENTENCES]]


def _paths_in(text: str) -> list[str]:
    """Every file named in the text."""
    return [p.replace("\\", "/").removeprefix("./") for p in re.findall(_PATH, text)]


def _find(path: str, known: set[str]) -> str | None:
    """Agents often write `auth.py` for `src/auth.py`."""
    if path in known:
        return path
    return next((k for k in sorted(known) if k.endswith("/" + path)), None)


def _in_project(path: str, seen: Evidence) -> bool:
    """A real file of this project that Git can see. Anything else cannot be checked."""
    names = git(["ls-files", "--cached", "--others", "--exclude-standard", "-z"], seen.root)
    return _find(path, set(names.split("\0"))) is not None


def _some(names: list[str]) -> str:
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return ", ".join(names[:3]) + more


class _Checker:
    def __init__(self, seen: Evidence) -> None:
        self.seen = seen
        self.changed = sorted(seen.paths)
        self.shortcuts: list[StaticFinding] = find_shortcuts(seen.diff)

    # Each check returns a verdict and the fact behind it, or None when the sentence says nothing
    # that can be checked.

    def tests_pass(self) -> tuple[Verdict, str]:
        passed, text = self.seen.tests
        verdict = {True: Verdict.TRUE, False: Verdict.FALSE, None: Verdict.UNPROVEN}[passed]
        bad = [f for f in self.shortcuts if f.rule_id in {"TEST-REMOVED", "TEST-SKIPPED"}]
        if verdict is Verdict.TRUE and bad:
            where = _some(sorted({f.file_path for f in bad}))
            return Verdict.FALSE, f"They pass, but tests were removed or skipped in {where}."
        return verdict, text

    def tests_added(self, said: str) -> tuple[Verdict, str]:
        added = removed = 0
        lines: list[str] = []
        for file in self.seen.files:
            if is_test_file(file.path):
                new = [text for _, text in file.added]
                lines += new
                added += sum(test_names(new).values())
                removed += sum(test_names(file.removed).values())
        found = max(0, added - removed)
        match = _TESTS_ADDED.search(said)
        word = (match.group(1) or match.group(2) or "").lower() if match else ""
        wanted = int(word) if word.isdigit() else _NUMBER.get(word, 1)
        if found >= wanted:
            return Verdict.TRUE, f"New tests found: {found}."
        if lines and (not found or any(_MANY_IN_ONE.search(ln[:300]) for ln in lines)):
            return Verdict.UNPROVEN, "Test files changed, but the new tests cannot be counted."
        return Verdict.FALSE, f"New tests found: {found}."

    def tests_kept(self) -> tuple[Verdict, str]:
        bad = [f for f in self.shortcuts if f.rule_id.startswith("TEST-")]
        if bad:
            return Verdict.FALSE, f"{bad[0].file_path}: {bad[0].message}"
        return Verdict.TRUE, "No test was removed, skipped or weakened."

    def files_changed(self, paths: list[str]) -> tuple[Verdict, str] | None:
        missing = [p for p in paths if _find(p, self.seen.paths) is None]
        if not missing:
            return Verdict.TRUE, "Changed."
        known = [p for p in missing if _in_project(p, self.seen)]
        if known:
            return Verdict.FALSE, f"{_some(known)} did not change."
        if any((self.seen.root / p).exists() or p.startswith(("~", "/")) for p in missing):
            return None  # Ignored by Git, so there is nothing to compare with.
        return Verdict.FALSE, f"There is no {_some(missing)} in this project."

    def files_gone(self, paths: list[str]) -> tuple[Verdict, str]:
        left = [p for p in paths if _in_project(p, self.seen) and self._on_disk(p)]
        if left:
            return Verdict.FALSE, f"{_some(left)} still exists."
        return Verdict.TRUE, "Gone."

    def _on_disk(self, path: str) -> bool:
        names = git(
            ["ls-files", "--cached", "--others", "--exclude-standard", "-z"], self.seen.root
        )
        found = _find(path, set(names.split("\0")))
        return found is not None and (self.seen.root / found).exists()

    def only(self, paths: list[str]) -> tuple[Verdict, str]:
        allowed = {_find(p, self.seen.paths) for p in paths}
        others = [p for p in self.changed if p not in allowed]
        if others:
            return Verdict.FALSE, f"These changed too: {_some(others)}."
        return Verdict.TRUE, "Nothing else changed."

    def untouched(self, paths: list[str]) -> tuple[Verdict, str]:
        hit = [found for p in paths if (found := _find(p, self.seen.paths))]
        if hit:
            return Verdict.FALSE, f"{_some(hit)} did change."
        return Verdict.TRUE, "Unchanged."

    def committed(self) -> tuple[Verdict, str] | None:
        if self.seen.head_moved is None:
            return None
        if self.seen.head_moved:
            return Verdict.TRUE, "There is a new commit."
        return Verdict.FALSE, "There is no new commit."

    def pushed(self) -> tuple[Verdict, str] | None:
        if self.seen.unpushed is None:
            return None
        if self.seen.unpushed:
            return Verdict.FALSE, f"{self.seen.unpushed} commit(s) are not pushed yet."
        return Verdict.TRUE, "Nothing is waiting to be pushed."

    def check(self, said: str, named: list[str]) -> list[tuple[str, tuple[Verdict, str] | None]]:
        denied = bool(_DENIED.search(_NO_FAILURES.sub("", said)))
        out: list[tuple[str, tuple[Verdict, str] | None]] = []
        if _TESTS_KEPT.search(said):
            return [("tests-kept", self.tests_kept())]
        if match := _UNTOUCHED.search(said):
            return [("untouched", self.untouched(_paths_in(match.group())))]
        if match := _ONLY.search(said):
            return [("only", self.only(_paths_in(match.group())))]
        if _NOTHING_ELSE.search(said) and (meant := _paths_in(said) or named):
            return [("only", self.only(meant))]
        if denied:
            return []
        if _TESTS_ADDED.search(said):
            out.append(("tests-added", self.tests_added(said)))
        if _TESTS_PASS.search(said):
            out.append(("tests-pass", self.tests_pass()))
        if match := _FILE_GONE.search(said):
            out.append(("file-removed", self.files_gone(_paths_in(match.group()))))
        elif match := (_FILE_CHANGED.search(said) or _FILE_FIRST.search(said)):
            out.append(("file-changed", self.files_changed(_paths_in(match.group()))))
        if _PUSHED.search(said):
            out.append(("pushed", self.pushed()))
        elif _COMMITTED.search(said):
            out.append(("committed", self.committed()))
        return out


def check_claims(text: str, seen: Evidence) -> list[Checked]:
    checker = _Checker(seen)
    sentences = _sentences(text)
    named = [p for s in sentences if not _DENIED.search(s) for p in _paths_in(s)]
    out: list[Checked] = []
    done: set[tuple[str, str]] = set()
    for sentence in sentences:
        said = _POLITE.sub("", sentence)
        if _NOT_A_CLAIM.search(said):
            continue
        for kind, answer in checker.check(said, named):
            # Saying the same thing twice is one claim.
            if answer and (kind, answer[1]) not in done:
                done.add((kind, answer[1]))
                out.append(Checked(said, answer[0], answer[1], kind))
    return out


def head(root: Path) -> str:
    try:
        return git(["rev-parse", "--verify", "HEAD"], root).strip()
    except GitError:
        return ""  # No commits yet.


def gather(
    state: SharedState, repo: str, root: Path, *, start: str, start_head: str | None
) -> Evidence | None:
    """Compare the project now with `start`, a commit or a fingerprint of its files."""
    now = fingerprint(root)
    if now is None:
        return None
    try:
        diff, paths = between(root, start, now)
    except GitError:
        return None  # Git has cleaned up the starting point.
    proof = find_proof(state, repo, root, now)
    try:
        unpushed = int(git(["rev-list", "--count", "@{upstream}..HEAD"], root))
    except (GitError, ValueError):
        unpushed = None
    return Evidence(
        root=root,
        diff=diff,
        files=changed_files(diff),
        paths=set(paths),
        tests=(proof.passed, proof.text),
        head_moved=None if start_head is None else head(root) != start_head,
        unpushed=unpushed,
    )
