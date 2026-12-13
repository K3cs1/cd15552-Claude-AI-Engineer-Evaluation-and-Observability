"""Validates extracted policy records and categorises failures.

The validator only handles semantic and consistency errors. JSON-syntax errors
are eliminated upstream by tool_choice-forced structured tool calls — the SDK
enforces the schema before this validator runs.
"""
from __future__ import annotations

from typing import Any

from policy_extractor.records import ValidationError


def validate_extraction(extraction: dict[str, Any]) -> ValidationError | None:
    """Return the first ValidationError found, or None if extraction is clean.

    Checks run in this order:
      1. Required fields absent (null) → missing_source
      2. Numeric fields out of legal range (negative premium, etc.) → format
      3. Cross-field consistency (premium vs sum of components) → consistency
    """
    return (
        _check_required_present(extraction)
        or _check_numeric_ranges(extraction)
        or _check_premium_components_consistency(extraction)
    )


_REQUIRED_FIELDS = ("premium_amount", "deductible", "coverage_limit", "endorsements", "exclusions")

_NON_NEGATIVE_FIELDS = {
    "premium_amount": "negative_premium",
    "deductible": "negative_deductible",
    "coverage_limit": "negative_coverage_limit",
}

# Components carry cents, so exact float equality would reject valid itemisations.
_PREMIUM_TOLERANCE = 0.01


def _check_required_present(extraction: dict[str, Any]) -> ValidationError | None:
    """Return missing_source ValidationError for the first null required field, else None."""
    for field in _REQUIRED_FIELDS:
        if extraction.get(field) is None:
            return ValidationError(
                field=field,
                observed_value="null",
                category="missing_source",
                detected_pattern=f"{field}_absent",
                message=(
                    f"{field} is null: the source document does not contain this "
                    "information, so retrying the extraction is futile."
                ),
            )
    return None


def _check_numeric_ranges(extraction: dict[str, Any]) -> ValidationError | None:
    """Return format ValidationError for any negative numeric field, else None."""
    for field, pattern in _NON_NEGATIVE_FIELDS.items():
        value = extraction.get(field)
        if value is not None and value < 0:
            return ValidationError(
                field=field,
                observed_value=str(value),
                category="format",
                detected_pattern=pattern,
                message=f"{field} must be non-negative, but the extraction returned {value}.",
            )
    return None


def _check_premium_components_consistency(
    extraction: dict[str, Any],
) -> ValidationError | None:
    """Return consistency ValidationError when stated premium ≠ sum(components), else None."""
    components = extraction.get("premium_components")
    premium = extraction.get("premium_amount")
    if not components or not isinstance(premium, (int, float)):
        return None

    total = sum(component["amount"] for component in components)
    delta = premium - total
    if abs(delta) <= _PREMIUM_TOLERANCE:
        return None
    return ValidationError(
        field="premium_amount",
        observed_value=f"stated={premium:.2f}, components_sum={total:.2f}",
        category="consistency",
        detected_pattern="premium_does_not_match_components",
        message=(
            f"premium_amount is {premium:.2f} but premium_components sum to {total:.2f} "
            f"(difference {delta:+.2f}). Re-check the stated total and each component."
        ),
    )
