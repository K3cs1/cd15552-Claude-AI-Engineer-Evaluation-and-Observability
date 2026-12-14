"""Validates extracted policy records and categorises failures.

tool_choice forces a tool call, but it does not guarantee that the input matches
the schema: the model can still return, say, an object field as a JSON string. So
the validator checks field shapes before the semantic and consistency checks.
"""
from __future__ import annotations

from typing import Any

from policy_extractor.records import ValidationError


def validate_extraction(extraction: dict[str, Any]) -> ValidationError | None:
    """Return the first ValidationError found, or None if extraction is clean.

    Checks run in this order:
      1. Required fields absent (null) → missing_source
      2. Fields of the wrong JSON type (object sent as a string, etc.) → format
      3. Numeric fields out of legal range (negative premium, etc.) → format
      4. Cross-field consistency (premium vs sum of components) → consistency
    """
    err = _check_required_present(extraction)
    if err is not None:
        return err

    err = _check_shapes(extraction)
    if err is not None:
        return err

    err = _check_numeric_ranges(extraction)
    if err is not None:
        return err

    err = _check_premium_components_consistency(extraction)
    if err is not None:
        return err

    return None


_REQUIRED_FIELDS = ("premium_amount", "deductible", "coverage_limit", "endorsements", "exclusions")


def _check_required_present(extraction: dict[str, Any]) -> ValidationError | None:
    for field_name in _REQUIRED_FIELDS:
        value = extraction.get(field_name)
        if value is None:
            return ValidationError(
                field=field_name,
                observed_value="null",
                category="missing_source",
                detected_pattern=f"{field_name}_absent",
                message=(
                    f"Field {field_name!r} returned null — the source document does not "
                    "contain this information. Retry is futile; escalate to human review."
                ),
            )
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_named_list(value: Any, number_key: str, *, nullable: bool) -> bool:
    """True for a list of {"name": str, number_key: number} objects."""
    return isinstance(value, list) and all(
        isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and (_is_number(item.get(number_key)) or (nullable and item.get(number_key) is None))
        for item in value
    )


def _check_shapes(extraction: dict[str, Any]) -> ValidationError | None:
    confidence = extraction.get("confidence")
    components = extraction.get("premium_components")
    exclusions = extraction.get("exclusions")
    checks = [
        *(
            (name, _is_number(extraction.get(name)), "a plain number")
            for name in ("premium_amount", "deductible", "coverage_limit")
        ),
        (
            "endorsements",
            _is_named_list(extraction.get("endorsements"), "limit", nullable=True),
            "an array of {name, limit} objects",
        ),
        (
            "exclusions",
            isinstance(exclusions, list) and all(isinstance(e, str) for e in exclusions),
            "an array of strings",
        ),
        (
            "premium_components",
            components is None or _is_named_list(components, "amount", nullable=False),
            "an array of {name, amount} objects, or null",
        ),
        (
            "confidence",
            isinstance(confidence, dict) and all(_is_number(v) for v in confidence.values()),
            "an object mapping each field name to a number",
        ),
    ]
    for field_name, ok, expected in checks:
        if not ok:
            value = extraction.get(field_name)
            return ValidationError(
                field=field_name,
                observed_value=repr(value)[:200],
                category="format",
                detected_pattern=f"{field_name}_wrong_type",
                message=(
                    f"{field_name} must be {expected}, but the value returned was a "
                    f"{type(value).__name__} that does not match. Return structured JSON "
                    "for this field, not a string containing JSON."
                ),
            )
    return None


def _check_numeric_ranges(extraction: dict[str, Any]) -> ValidationError | None:
    premium = extraction.get("premium_amount")
    if isinstance(premium, (int, float)) and premium < 0:
        return ValidationError(
            field="premium_amount",
            observed_value=str(premium),
            category="format",
            detected_pattern="negative_premium",
            message=(
                f"premium_amount is {premium}, which is negative. Premium amounts must "
                "be a positive number in USD. Re-read the document and extract the "
                "correct positive value."
            ),
        )

    deductible = extraction.get("deductible")
    if isinstance(deductible, (int, float)) and deductible < 0:
        return ValidationError(
            field="deductible",
            observed_value=str(deductible),
            category="format",
            detected_pattern="negative_deductible",
            message=(
                f"deductible is {deductible}, which is negative. Deductibles must be a "
                "non-negative number in USD."
            ),
        )

    coverage_limit = extraction.get("coverage_limit")
    if isinstance(coverage_limit, (int, float)) and coverage_limit < 0:
        return ValidationError(
            field="coverage_limit",
            observed_value=str(coverage_limit),
            category="format",
            detected_pattern="negative_coverage_limit",
            message=f"coverage_limit is {coverage_limit}, which is negative.",
        )
    return None


def _check_premium_components_consistency(
    extraction: dict[str, Any],
) -> ValidationError | None:
    components = extraction.get("premium_components")
    premium = extraction.get("premium_amount")
    if not components or not isinstance(premium, (int, float)):
        return None
    component_sum = sum(c["amount"] for c in components)
    if abs(component_sum - premium) > 0.01:
        return ValidationError(
            field="premium_amount",
            observed_value=f"stated={premium}, components_sum={component_sum}",
            category="consistency",
            detected_pattern="premium_does_not_match_components",
            message=(
                f"premium_amount is stated as {premium} but the sum of premium_components "
                f"is {component_sum} (delta {premium - component_sum:+.2f}). Re-read "
                "the document and reconcile: either the stated premium is wrong or one "
                "of the components is wrong."
            ),
        )
    return None
