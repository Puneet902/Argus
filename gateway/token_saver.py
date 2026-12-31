"""Deterministic token optimizer reducing agent prompt/output tokens without losing quality."""

from __future__ import annotations

import re
from dataclasses import dataclass

_FENCE_SPLIT_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")

_FILLER_PHRASES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bplease\s+(?:note|be advised)\s+that\b", re.I),
    re.compile(r"\bin\s+order\s+to\b", re.I),
    re.compile(r"\bit\s+is\s+important\s+to\s+(?:note|remember)\s+that\b", re.I),
    re.compile(r"\bas\s+(?:a\s+matter\s+of\s+fact|mentioned\s+(?:above|earlier|before))\b,?", re.I),
    re.compile(r"\bfeel\s+free\s+to\b", re.I),
    re.compile(r"\bdo\s+not\s+hesitate\s+to\b", re.I),
    re.compile(r"\bthank\s+you\s+(?:very\s+much|so\s+much|in\s+advance)\b[.!]?", re.I),
    re.compile(r"\b(?:sure|certainly|absolutely|of\s+course)[,!]?\s+(?:here\s+is|i\s+can)\b", re.I),
    re.compile(r"\bi\s+hope\s+this\s+helps\b[.!]?", re.I),
    re.compile(r"\blet\s+me\s+know\s+if\s+you\s+have\s+any\s+questions\b[.!]?", re.I),
    re.compile(r"\bjust\s+to\s+clarify\b,?", re.I),
    re.compile(r"\bactually,?\s*", re.I),
    re.compile(r"\bbasically,?\s*", re.I),
    re.compile(r"\bkindly\s+", re.I),
    re.compile(r"\bvery\s+", re.I),
    re.compile(r"\breally\s+", re.I),
)

_CAVEMAN_STOPWORDS = re.compile(
    r"\b(?:the|a|an|that|which|just|simply|literally|really|very|quite|please|kindly)\b",
    re.I,
)

MODE_DIRECTIVES: dict[str, str] = {
    "standard": "Be clear and direct. Skip greetings, filler, and repetition. Keep code exact.",
    "concise": (
        "Respond concisely: facts, exact code, file paths, and next steps only. "
        "Zero pleasantries, zero restating the question, short bullets."
    ),
    "caveman": (
        "CAVEMAN MODE: terse telegraphic output. Drop filler words, articles, and greetings. "
        "Keep ALL code blocks, identifiers, numbers, error codes, and security facts 100% exact."
    ),
}


@dataclass(frozen=True)
class CompressionResult:
    mode: str
    compressed_text: str
    system_directive: str
    original_tokens: int
    compressed_tokens: int
    saved_tokens: int
    savings_pct: float


def estimate_tokens(text: str) -> int:
    """Fast heuristic token count (~4 chars/token)."""
    stripped = text.strip()
    if not stripped:
        return 0
    return max(1, (len(stripped) + 3) // 4)


def _compress_prose(chunk: str, mode: str) -> str:
    out = chunk
    for pat in _FILLER_PHRASES:
        out = pat.sub("", out)
    if mode in ("concise", "caveman"):
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"\n{3,}", "\n\n", out)
    if mode == "caveman":
        out = _CAVEMAN_STOPWORDS.sub("", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r" +([,.;:!?])", r"\1", out)
    return out


def _dedupe_lines(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    seen_nonempty: set[str] = set()
    in_fence = False
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        norm = line.strip()
        if not norm:
            if out and out[-1].strip() != "":
                out.append("")
            continue
        # Deduplicate exact repeated prose lines (>= 25 chars)
        if len(norm) >= 25 and norm in seen_nonempty:
            continue
        seen_nonempty.add(norm)
        out.append(line.rstrip())
    return "\n".join(out).strip()


def compress_context(
    text: str,
    *,
    mode: str = "concise",
    preserve_code: bool = True,
) -> CompressionResult:
    """Compress prompt/context text while preserving code blocks and key facts verbatim."""
    if mode not in MODE_DIRECTIVES:
        raise ValueError(f"Unsupported compression mode: {mode}")

    orig_tokens = estimate_tokens(text)
    if not text.strip():
        return CompressionResult(
            mode=mode,
            compressed_text="",
            system_directive=MODE_DIRECTIVES[mode],
            original_tokens=0,
            compressed_tokens=0,
            saved_tokens=0,
            savings_pct=0.0,
        )

    if preserve_code:
        parts = _FENCE_SPLIT_RE.split(text)
        processed = [
            part if part.startswith("`") else _compress_prose(part, mode)
            for part in parts
        ]
        merged = "".join(processed)
    else:
        merged = _compress_prose(text, mode)

    compressed = _dedupe_lines(merged)
    comp_tokens = estimate_tokens(compressed)
    saved = max(0, orig_tokens - comp_tokens)
    pct = round((saved / orig_tokens) * 100.0, 2) if orig_tokens > 0 else 0.0

    return CompressionResult(
        mode=mode,
        compressed_text=compressed,
        system_directive=MODE_DIRECTIVES[mode],
        original_tokens=orig_tokens,
        compressed_tokens=comp_tokens,
        saved_tokens=saved,
        savings_pct=pct,
    )
