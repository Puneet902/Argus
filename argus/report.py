"""Adds up what every agent did: how often it told the truth, what was blocked, what was saved.

A score can be shared as a small file of numbers, and several files can be added together. That is
how friends or a team compare agents without sending each other code or messages.
"""

from __future__ import annotations

import html
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from argus.agenthook import AGENTS, CHECKED
from argus.savings import credited
from argus.state import SharedState
from contracts.errors import ArgusError

_COUNTS = ("answers", "wrong_answers", "claims", "true", "false", "corrected")
_TOTALS = ("checks", "blocked", "tokens")
_MOST = 10**12


class ShareError(ArgusError):
    code = "SHARE_ERROR"


@dataclass
class AgentScore:
    agent: str
    answers: int = 0
    wrong_answers: int = 0  # Answers with at least one false claim in them.
    claims: int = 0
    true: int = 0
    false: int = 0
    corrected: int = 0  # Times it put things right after Argus sent it back.

    @property
    def percent(self) -> int:
        return self.true * 100 // self.claims if self.claims else 0


@dataclass
class Report:
    repo: str
    days: int
    agents: list[AgentScore]
    caught: list[tuple[str, str, str]]  # Agent, what it said, what was found.
    checks: int = 0
    blocked: int = 0
    rules: Counter[str] = field(default_factory=Counter)
    tokens: int = 0
    people: list[tuple[str, AgentScore]] = field(default_factory=list)


def build(state: SharedState, repo: str | None, days: int) -> Report:
    """The score for one project, or for every project on this computer."""
    since = datetime.now(UTC) - timedelta(days=days)
    scores: dict[str, AgentScore] = {}
    caught: list[tuple[str, str, str]] = []
    for event in state.events(CHECKED, repo=repo, since=since):
        score = scores.setdefault(event.agent_id, AgentScore(event.agent_id))
        claims = event.payload["claims"]
        wrong = [c for c in claims if c["verdict"] == "false"]
        if event.payload.get("follow_up"):
            score.corrected += not wrong
            continue  # The first answer counts, not the one after a hint.
        score.answers += 1
        score.wrong_answers += bool(wrong)
        score.claims += len(claims)
        score.false += len(wrong)
        score.true += sum(c["verdict"] == "true" for c in claims)
        caught += [(event.agent_id, c["said"], c["fact"]) for c in wrong]
    out = Report(
        repo=repo or "all projects",
        days=days,
        agents=_ranked(scores),
        caught=caught[::-1],
    )
    changes: dict[str, bool] = {}  # Checking the same change again is not a second catch.
    for event in state.events("verifier.finding", repo=repo, since=since):
        out.checks += 1
        if event.payload.get("decision") == "block" and not changes.get(event.change_id or ""):
            changes[event.change_id or ""] = True
            out.blocked += 1
            ids = {str(f.get("rule_id")) for f in event.payload.get("findings", [])}
            out.rules.update(ids)
    for event in state.events("tokens.saved", repo=repo, since=since):
        out.tokens += credited(event)[1]
    return out


def _ranked(scores: dict[str, AgentScore]) -> list[AgentScore]:
    return sorted(scores.values(), key=lambda s: (-s.percent, -s.claims, s.agent))


def share(report: Report, name: str) -> dict[str, Any]:
    """Only numbers. No code, messages, file names or project names."""
    return {
        "argus_score": 1,
        "name": name,
        "days": report.days,
        "made": f"{datetime.now(UTC):%Y-%m-%d}",
        "agents": {
            a.agent: {key: getattr(a, key) for key in _COUNTS}
            for a in report.agents
            if a.agent in AGENTS  # Other names may be private.
        },
        **{key: getattr(report, key) for key in _TOTALS},
    }


def _count(data: Any, key: str, path: Path) -> int:
    value = data.get(key) if isinstance(data, dict) else None
    if type(value) is not int or not 0 <= value <= _MOST:
        raise ShareError(f"{path} isn't a score file from Argus.")
    return value


def combine(files: list[Path]) -> Report:
    """Add up score files from several people. The newest file counts when a name comes twice."""
    newest: dict[str, tuple[str, dict[str, Any], Path]] = {}
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise ShareError(f"{path} isn't a score file from Argus.") from exc
        if not isinstance(data, dict) or data.get("argus_score") != 1:
            raise ShareError(f"{path} isn't a score file from Argus.")
        if not isinstance(data.get("agents"), dict):
            raise ShareError(f"{path} isn't a score file from Argus.")
        name, made = str(data.get("name"))[:40], str(data.get("made"))
        if name not in newest or made >= newest[name][0]:
            newest[name] = (made, data, path)
    out = Report(repo=f"{len(newest)} people", days=0, agents=[], caught=[])
    totals: dict[str, AgentScore] = {}
    for name, (_, data, path) in sorted(newest.items()):
        out.days = max(out.days, _count(data, "days", path))
        for key in _TOTALS:
            setattr(out, key, getattr(out, key) + _count(data, key, path))
        for agent, counts in data["agents"].items():
            if agent not in AGENTS:
                continue
            one = AgentScore(agent, **{key: _count(counts, key, path) for key in _COUNTS})
            out.people.append((name, one))
            total = totals.setdefault(agent, AgentScore(agent))
            for key in _COUNTS:
                setattr(total, key, getattr(total, key) + getattr(one, key))
    out.agents = _ranked(totals)
    return out


_STYLE = """
:root{color-scheme:dark}*{box-sizing:border-box;margin:0}
body{background:#131016;color:#fff1d9;font:16px/1.55 'Segoe UI',system-ui,sans-serif;padding:48px 20px}
main{max-width:820px;margin:auto}h1{font-size:34px;line-height:1.15}h2{font-size:20px;margin:44px 0 14px}
p,td,th{color:#cbbfb0}b,td:first-child{color:#fff1d9}
.sums{display:flex;flex-wrap:wrap;gap:12px 40px;margin-top:28px}
.sums b{display:block;font-size:32px;line-height:1.2;color:#f58b3a}
table{width:100%;border-collapse:collapse}th{text-align:left;font-weight:500}
td,th{padding:10px 14px 10px 0;border-bottom:1px solid #3a2f43}td{overflow-wrap:anywhere}
.bar{height:10px;border-radius:5px;background:#ff4b3e;min-width:110px;overflow:hidden}
.bar i{display:block;height:100%;background:#7fd08a}
li{background:#241b2c;border-radius:14px;padding:14px 18px;margin-bottom:10px;list-style:none}
ul{padding:0}li span{display:block;color:#ff9b92;overflow-wrap:anywhere}
"""


def to_html(report: Report) -> str:
    def esc(text: object) -> str:
        return html.escape(str(text))

    claims = sum(a.claims for a in report.agents)
    false = sum(a.false for a in report.agents)
    sums = [
        (f"{claims:,}", "claims checked"),
        (f"{false:,}", "were false"),
        (f"{report.blocked:,}", "unsafe changes blocked"),
        (f"{report.tokens:,}", "tokens saved (estimate)"),
    ]
    people = "".join(
        f"<tr><td>{esc(name)}</td><td>{esc(a.agent)}</td><td>{a.percent}%</td>"
        f"<td>{a.claims}</td><td>{a.false}</td></tr>"
        for name, a in report.people
    )
    rows = "".join(
        f"<tr><td>{esc(a.agent)}</td><td>{a.percent}%</td>"
        f'<td><div class="bar"><i style="width:{a.percent}%"></i></div></td>'
        f"<td>{a.claims}</td><td>{a.false}</td><td>{a.claims - a.true - a.false}</td></tr>"
        for a in report.agents
    )
    table = (
        "<table><tr><th>Agent</th><th>True</th><th></th><th>Claims</th><th>False</th>"
        f"<th>Not proven</th></tr>{rows}</table>"
        if rows
        else "<p>No claims were checked yet. Switch it on with <b>argus hook claude-code</b>.</p>"
    )
    caught = "".join(
        f"<li><b>{esc(agent)}</b> said: {esc(said)}<span>{esc(fact)}</span></li>"
        for agent, said, fact in report.caught[:20]
    )
    rules = "".join(
        f"<tr><td>{esc(rule)}</td><td>{count}</td></tr>"
        for rule, count in report.rules.most_common(8)
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width"><title>Argus report</title>'
        f"<style>{_STYLE}</style><main><h1>Can you trust your agents?</h1>"
        f"<p>{esc(report.repo)}, the last {report.days} days. Made {datetime.now():%Y-%m-%d}.</p>"
        f'<div class="sums">{"".join(f"<div><b>{n}</b>{esc(t)}</div>" for n, t in sums)}</div>'
        f"<h2>Who told the truth</h2>{table}"
        + (
            "<h2>Everyone</h2><table><tr><th>Name</th><th>Agent</th><th>True</th><th>Claims</th>"
            f"<th>False</th></tr>{people}</table>"
            if people
            else ""
        )
        + (f"<h2>What wasn't true</h2><ul>{caught}</ul>" if caught else "")
        + (f"<h2>What was blocked most</h2><table>{rules}</table>" if rules else "")
        + "</main></html>\n"
    )
