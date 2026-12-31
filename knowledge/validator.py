"""Rule validator for curated Argus security knowledge base."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from contracts.domain import SecurityRule
from contracts.errors import ContractValidationError


def validate_rules(raw_rules: Sequence[SecurityRule | dict[str, object]]) -> list[SecurityRule]:
    """Validate every rule and reject duplicates, missing fields, or bad URLs."""
    validated: list[SecurityRule] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rules):
        try:
            rule = item if isinstance(item, SecurityRule) else SecurityRule.model_validate(item)
        except ValidationError as exc:
            raise ContractValidationError(f"Rule at index {idx} failed validation: {exc}") from exc
        if rule.id in seen_ids:
            raise ContractValidationError(f"Duplicate rule ID detected: {rule.id}")
        if not rule.source_url.startswith(("https://", "http://")):
            raise ContractValidationError(f"Rule {rule.id} has invalid source URL")
        if rule.bad_example.strip() == rule.good_example.strip():
            raise ContractValidationError(
                f"Rule {rule.id} bad_example and good_example must differ"
            )
        seen_ids.add(rule.id)
        validated.append(rule)
    return validated
