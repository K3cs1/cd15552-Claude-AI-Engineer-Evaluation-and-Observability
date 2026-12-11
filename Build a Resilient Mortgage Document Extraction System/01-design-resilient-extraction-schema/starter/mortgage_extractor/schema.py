"""JSON Schema for mortgage document extraction.

The schema is a single canonical structure spanning all three document types
(loan application, appraisal, income verification). Per-document-type extractor
tools share these properties but differ in their ``required`` lists.

Nullable fields use the union-type idiom (``type: ["<base>", "null"]``) so the
model can return ``null`` for absent fields rather than fabricating values.
Categorical fields that may grow over time use the ``enum + "other" + *_detail``
pattern: when none of the enum members fit, the model emits ``"other"`` and
writes a free-text reason into the sibling ``_detail`` field.
"""
from __future__ import annotations

from typing import Any

JsonSchema = dict[str, Any]


# Closed-but-extendable categorical value lists. The final entry of every list
# is "other" so the model has a legal escape hatch when the document names a
# category the schema does not yet cover; the free-text spillover goes into the
# sibling ``*_detail`` field.
PROPERTY_TYPES: list[str] = [
    "single_family",
    "condo",
    "townhouse",
    "multi_family_2_4",
    "manufactured",
    "pud",
    "cooperative",
    "other",
]
OCCUPANCY_TYPES: list[str] = [
    "primary_residence",
    "second_home",
    "investment",
    "other",
]
LOAN_PURPOSES: list[str] = [
    "purchase",
    "refinance_rate_term",
    "refinance_cash_out",
    "construction",
    "other",
]


def _nullable(base: str, description: str) -> JsonSchema:
    """A leaf the document may be silent on: the model emits null, not a guess."""
    return {"type": [base, "null"], "description": description}


def _detail(enum_field: str) -> JsonSchema:
    return _nullable(
        "string",
        f'Verbatim description from the document when {enum_field} is "other"; '
        "otherwise null.",
    )


def mortgage_data_schema() -> JsonSchema:
    """Return the canonical JSON Schema for mortgage data extraction.

    The schema is an object with four top-level sub-objects: borrower,
    property, loan, and income. Each sub-object has its own ``properties`` map
    and ``required`` list. The top-level ``required`` list names the
    sub-objects that must always be present.

    Design rules for this schema (these are the LO):

    1. A field that is reliably present in the document goes in the relevant
       sub-object's ``required`` list and has a plain ``type: "<base>"``.
    2. A field that is often absent uses the nullable union idiom:
       ``type: ["<base>", "null"]`` and stays out of ``required``.
    3. A categorical field whose value space will grow over time uses an
       ``enum`` ending in ``"other"`` and is paired with a sibling
       ``*_detail`` string field that captures the free-text spillover when
       the model emits ``"other"``.
    4. Per-document-type ``required`` lists (set by ``tools.doc_type_extractor``
       at extraction time) override the schema's top-level required list. Mark
       only what every document type carries here at the schema level.
    """
    borrower: JsonSchema = {
        "type": "object",
        "description": "The primary borrower (and co-borrower, if named).",
        "properties": {
            "full_name": {
                "type": "string",
                "description": "Primary borrower's full name as written in the document.",
            },
            "coborrower_name": _nullable(
                "string", "Co-borrower's full name; null if no co-borrower is named."
            ),
            "ssn_last4": _nullable(
                "string", "Last four digits of the borrower's SSN; null if not shown."
            ),
            "date_of_birth": _nullable(
                "string", "Borrower's date of birth (YYYY-MM-DD); null if not stated."
            ),
            "email": _nullable("string", "Borrower's email address; null if not stated."),
            "phone": _nullable("string", "Borrower's phone number; null if not stated."),
        },
        "required": ["full_name"],
    }

    property_: JsonSchema = {
        "type": "object",
        "description": "The subject property securing the loan.",
        "properties": {
            "address": {
                "type": "string",
                "description": "Full street address of the subject property.",
            },
            "property_type": {
                "type": "string",
                "enum": PROPERTY_TYPES,
                "description": 'Property type; use "other" and fill '
                "property_type_detail when no listed value fits.",
            },
            "property_type_detail": _detail("property_type"),
            "occupancy_type": {
                "type": ["string", "null"],
                "enum": [*OCCUPANCY_TYPES, None],
                "description": 'Intended occupancy; "other" plus occupancy_type_detail '
                "when no listed value fits; null if not stated.",
            },
            "occupancy_type_detail": _detail("occupancy_type"),
            "year_built": _nullable("integer", "Year the property was built; null if not stated."),
            "gross_living_area_sqft": _nullable(
                "integer",
                "Above-grade finished living area in square feet; null if not stated.",
            ),
            "hoa_dues_monthly": _nullable(
                "number", "Monthly HOA dues in USD; null if not stated."
            ),
            "appraised_value": _nullable(
                "number", "Appraised market value in USD; null if not stated."
            ),
        },
        "required": ["address", "property_type"],
    }

    loan: JsonSchema = {
        "type": "object",
        "description": "Terms of the requested mortgage loan.",
        "properties": {
            "amount": {"type": "number", "description": "Loan amount in USD."},
            "term_months": _nullable("integer", "Loan term in months; null if not stated."),
            "interest_rate": _nullable(
                "number", "Note interest rate as a percent (e.g. 6.375); null if not stated."
            ),
            "loan_purpose": {
                "type": ["string", "null"],
                "enum": [*LOAN_PURPOSES, None],
                "description": 'Purpose of the loan; "other" plus loan_purpose_detail '
                "when no listed value fits; null if not stated.",
            },
            "loan_purpose_detail": _detail("loan_purpose"),
            "loan_program": _nullable(
                "string", "Loan program (e.g. Conventional, FHA, VA); null if not stated."
            ),
        },
        "required": ["amount"],
    }

    income: JsonSchema = {
        "type": "object",
        "description": "Borrower's monthly income components, in USD.",
        "properties": {
            "base_monthly": _nullable("number", "Base salary/wages per month; null if not stated."),
            "bonus_monthly": _nullable("number", "Bonus income per month; null if not stated."),
            "bonus_ytd": _nullable("number", "Year-to-date bonus income; null if not stated."),
            "commission_monthly": _nullable(
                "number", "Commission income per month; null if not stated."
            ),
            "overtime_monthly": _nullable(
                "number", "Overtime income per month; null if not stated."
            ),
            "other_monthly": _nullable(
                "number", "Other recurring income per month; null if not stated."
            ),
            "stated_monthly_total": _nullable(
                "number",
                "Total monthly income exactly as printed in the document; null if the "
                "document does not print a total. Do not compute it yourself.",
            ),
        },
        "required": [],
    }

    return {
        "type": "object",
        "properties": {
            "borrower": borrower,
            "property": property_,
            "loan": loan,
            "income": income,
        },
        # No section is carried by every document type; doc_type_extractor
        # narrows this per type.
        "required": [],
    }


def list_nullable_fields(schema: JsonSchema) -> list[str]:
    """Return dotted paths of every nullable leaf field in the schema.

    A leaf is "nullable" when its declared ``type`` is a list containing
    ``"null"`` (the JSON Schema idiom for union with null). Object-typed
    properties are traversed recursively.
    """
    paths: list[str] = []

    def walk(node: JsonSchema, prefix: str) -> None:
        for name, child in node.get("properties", {}).items():
            path = f"{prefix}.{name}" if prefix else name
            declared = child.get("type")
            if declared == "object" or "properties" in child:
                walk(child, path)
            elif isinstance(declared, list) and "null" in declared:
                paths.append(path)

    walk(schema, "")
    return paths
