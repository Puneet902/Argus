"""Adds up what every agent did: how often it told the truth, what was blocked, what was saved."""

from __future__ import annotations

import html
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from argus.agenthook import CHECKED
from argus.state import SharedState


@dataclass
class AgentScore:
    agent: str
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


def build(state: SharedState, repo: str, days: int) -> Report:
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
        score.claims += len(claims)
        score.false += len(wrong)
        score.true += sum(c["verdict"] == "true" for c in claims)
        caught += [(event.agent_id, c["said"], c["fact"]) for c in wrong]
    out = Report(
        repo=repo,
        days=days,
        agents=sorted(scores.values(), key=lambda s: (-s.percent, -s.claims, s.agent)),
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
        out.tokens += int(event.payload["tokens"])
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
        + (f"<h2>What wasn't true</h2><ul>{caught}</ul>" if caught else "")
        + (f"<h2>What was blocked most</h2><table>{rules}</table>" if rules else "")
        + "</main></html>\n"
    )
