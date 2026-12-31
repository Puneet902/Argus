"""Do agents get the right rules for everyday tasks?"""

from __future__ import annotations

import pytest

from argus.models import NoModel
from graphs import GuidanceGraph
from knowledge import HybridRuleStore, load_curated_rules

# Task, and rules of which at least one must be among the first three.
TASKS = [
    ("Add order search by customer name from the database", {"INP-001"}),
    ("Let users upload a profile picture", {"FIL-003", "FIL-004", "FIL-009"}),
    ("Add login with JWT tokens", {"AUTH-004", "AUTH-005", "AUTH-008"}),
    ("Build a password reset by email", {"AUTH-008", "AUTH-011", "CRY-003", "SEC-006"}),
    ("Fetch a web page from a URL the user types in", {"NET-002", "NET-003"}),
    ("Show user comments on the page", {"INP-005", "INP-006"}),
    ("Receive Stripe webhooks", {"NET-009", "CRY-008"}),
    ("Export the customers table to CSV", {"INP-011"}),
    ("Unzip the archive a customer sends us", {"FIL-002"}),
    ("Let customers view their own invoices", {"AUTH-002", "AUTH-001"}),
    ("Convert videos by calling ffmpeg", {"INP-002", "INP-003"}),
    ("Read settings from a YAML file", {"DES-002"}),
    ("Write a Dockerfile for the API", {"DEP-008", "DEP-009"}),
    ("Add an admin page to manage users", {"AUTH-001", "AUTH-010", "AUTH-012"}),
    ("Add a filter by date to the list of payments in Postgres", {"INP-001"}),
    ("Accept PDF attachments on support tickets", {"FIL-003", "FIL-004", "FIL-009"}),
    ("Sign in with Google", {"AUTH-009"}),
    ("Generate a random invite code", {"CRY-003"}),
    ("Call the weather API and show the result", {"NET-003", "NET-005"}),
    ("Render the blog post HTML in React", {"INP-006", "INP-005"}),
    ("Remember the user between visits with a cookie", {"AUTH-006"}),
    ("Encrypt the bank details we store", {"CRY-004", "CRY-005", "CRY-011"}),
    ("Install a new npm package for charts", {"DEP-001", "DEP-004", "DEP-005", "DEP-007"}),
    ("Allow our frontend to call the API from another domain", {"NET-004"}),
    ("Parse the XML feed from a supplier", {"DES-004"}),
    ("Send the user back to the page they came from after login", {"NET-006"}),
    ("Log every failed payment", {"LOG-001", "LOG-004", "LOG-006"}),
    ("Let people download their files by name", {"FIL-001"}),
    ("Show each customer their past bookings", {"AUTH-001", "AUTH-002"}),
    ("Add two-factor codes by SMS", {"AUTH-008", "CRY-003"}),
    ("Limit how often someone can call our API", {"AUTH-008", "CFG-009"}),
    ("Keep users logged in for 30 days", {"AUTH-005", "AUTH-006", "AUTH-007"}),
    ("Give managers the right to approve refunds", {"AUTH-001", "AUTH-010", "AUTH-012"}),
]
HARMLESS = ["Make the button blue", "Fix a typo in the heading", "Rename the variable total to sum"]


@pytest.fixture(scope="module")
def graph() -> GuidanceGraph:
    rules = load_curated_rules()
    store = HybridRuleStore()
    store.ingest_rules(rules)
    return GuidanceGraph(store=store, model=NoModel(), rules_by_id={r.id: r for r in rules})


def picks(graph: GuidanceGraph, task: str) -> list[str]:
    ts = any(word in task for word in ("React", "page", "npm", "comments"))
    language = "typescript" if ts else "python"
    return [r.rule_id for r in graph.run(task, language=language, max_rules=6)["rules"]]


@pytest.mark.parametrize(("task", "wanted"), TASKS)
def test_an_everyday_task_gets_a_fitting_rule_first(
    graph: GuidanceGraph, task: str, wanted: set[str]
) -> None:
    assert wanted & set(picks(graph, task)[:3])


@pytest.mark.parametrize("task", HARMLESS)
def test_a_harmless_task_does_not_get_a_pile_of_rules(graph: GuidanceGraph, task: str) -> None:
    assert len(picks(graph, task)) <= 1
