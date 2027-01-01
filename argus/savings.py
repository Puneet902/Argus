"""What Argus saved, in numbers and as a page to open in a browser."""

from __future__ import annotations

import html
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from string import Template

from argus.loops import CAUGHT, STOPPED
from argus.state import SharedState
from contracts.events import ArgusEvent

_DAYS = 14
# Claude Code shows at most 30,000 characters of a command's output, whoever shortens it.
_MOST_READ = 7_500


def credited(event: ArgusEvent) -> tuple[int, int]:
    """How much the agent would have read without Argus, and how much of that Argus saved.

    Entries are never changed, so an old one that claimed too much is corrected here.
    """
    tokens = int(event.payload["tokens"])
    if event.payload["kind"] == "diff":
        return 0, tokens
    before = int(event.payload.get("before") or 0)
    if not before:
        return 0, min(tokens, _MOST_READ)
    # The estimate leaves out spaces at the ends, so a full one can be a little under the limit.
    if event.agent_id == "claude-code" and before > _MOST_READ - 50:
        return 0, 0  # Claude Code would have cut this one down by itself.
    read = min(before, _MOST_READ)
    return read, max(0, read - (before - tokens))


@dataclass
class Savings:
    where: str
    total: int = 0
    today: int = 0
    week: int = 0
    before: int = 0  # Of the output that was shortened. Older entries did not note it.
    after: int = 0
    diffs: int = 0
    caught: int = 0
    stopped: int = 0
    money: float | None = None
    days: list[tuple[date, int]] = field(default_factory=list)
    projects: list[tuple[str, int]] = field(default_factory=list)
    loops: list[tuple[str, int]] = field(default_factory=list)


def build(state: SharedState, repo: str | None, price: float | None = None) -> Savings:
    """For one project, or for every project on this computer."""
    out = Savings(repo or "all your projects")
    today = datetime.now().astimezone().date()
    days: Counter[date] = Counter()
    projects: Counter[str] = Counter()
    for event in state.events("tokens.saved", repo=repo):
        before, tokens = credited(event)
        days[event.timestamp.astimezone().date()] += tokens
        projects[event.repo] += tokens
        if before:
            out.before += before
            out.after += max(0, before - tokens)
        if event.payload["kind"] == "diff":
            out.diffs += tokens
    out.total, out.today = days.total(), days[today]
    out.week = sum(n for day, n in days.items() if day > today - timedelta(days=7))
    out.days = [(d, days[d]) for d in (today - timedelta(days=_DAYS - 1 - i) for i in range(_DAYS))]
    out.projects = projects.most_common(8)
    for event in state.events("loop.", repo=repo):
        out.caught += event.event_type == CAUGHT
        out.stopped += event.event_type == STOPPED
        if event.event_type == CAUGHT:
            out.loops.append((str(event.payload["command"]), int(event.payload["times"])))
    out.loops = out.loops[:-6:-1]
    if price is not None:
        out.money = out.total * price / 1_000_000
    return out


def _bars(days: list[tuple[date, int]]) -> str:
    most = max((n for _, n in days), default=0)
    if not most:
        return ""
    bars = "".join(
        f'<li><b>{n:,}</b><i style="--h:{max(n * 100 // most, 2 if n else 0)}"></i>'
        f"<span>{d.day} {d:%b}</span></li>"
        for d, n in days
    )
    return f'<section><h2>Day by day</h2><ol class="days">{bars}</ol></section>'


def to_html(s: Savings) -> str:
    def esc(text: object) -> str:
        return html.escape(str(text))

    facts = [(s.today, "today"), (s.week, "in the last 7 days")]
    parts = [f"<div><b>{n:,}</b> tokens {words}</div>" for n, words in facts]
    if s.money is not None:
        parts.append(f"<div><b>${s.money:,.2f}</b> at your price</div>")
    body = ""
    if s.before:
        width = max(1, s.after * 100 // s.before)
        body += (
            "<section><h2>Long output, before and after</h2>"
            f'<div class="size"><i style="width:100%"></i><b>{s.before:,}</b> printed</div>'
            f'<div class="size less"><i style="width:{width}%"></i><b>{s.after:,}</b> read by your '
            "agent</div></section>"
        )
    body += _bars(s.days)
    if len(s.projects) > 1:
        rows = "".join(f"<tr><td>{esc(p)}</td><td>{n:,}</td></tr>" for p, n in s.projects)
        body += f"<section><h2>By project</h2><table>{rows}</table></section>"
    if s.caught:
        rows = "".join(
            f"<tr><td><code>{esc(c)}</code></td><td>failed {n} times</td></tr>" for c, n in s.loops
        )
        body += (
            f"<section><h2>Going in circles</h2><p>Argus noticed {s.caught} "
            f"{'loop' if s.caught == 1 else 'loops'} and stopped {s.stopped} repeat "
            f"{'run' if s.stopped == 1 else 'runs'}.</p><table>{rows}</table></section>"
        )
    if not s.total and not s.caught:
        body = (
            "<section><h2>Nothing to show yet</h2><p>Work with your agent as usual. Savings show "
            "up after the first long command output.</p></section>"
        )
    page = Template((Path(__file__).parent / "savings.html").read_text(encoding="utf-8"))
    return page.substitute(
        total=f"{s.total:,}", where=esc(s.where), facts="".join(parts), body=body,
        made=f"{datetime.now():%d %b %Y, %H:%M}",
    )  # fmt: skip
