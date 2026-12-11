"""Mathematical-consistency validator (stub).

Exercise 4 implements the real check. Until then this stub always reports the
extraction as consistent, which lets the CLI run end-to-end.
"""
from __future__ import annotations

from mortgage_extractor.config import DEFAULT_TOLERANCE_USD
from mortgage_extractor.models import MortgageExtraction, ValidationReport


def validate(
    extraction: MortgageExtraction,
    *,
    tolerance: float = DEFAULT_TOLERANCE_USD,
) -> ValidationReport:
    """Return a consistency report for ``extraction`` (stub: always consistent)."""
    del extraction, tolerance
    return ValidationReport(consistent=True)
