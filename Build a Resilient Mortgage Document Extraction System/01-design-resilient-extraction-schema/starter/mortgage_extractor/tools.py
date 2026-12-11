"""Anthropic tool definitions for the mortgage extraction pipeline.

A "tool" in the Anthropic Messages API is a JSON object with a ``name``,
``description``, and ``input_schema`` (JSON Schema). When the API returns a
``tool_use`` content block, its ``input`` is guaranteed to validate against
this schema, which is how this project enforces structured output.

The canonical extractor tool, :func:`extract_mortgage_data`, will be registered
for the second pass of the pipeline in Exercise 2. The classifier tool,
:func:`classify_document`, will be registered for the forced first pass. Both
share the schema you build in :mod:`mortgage_extractor.schema`.
"""
from __future__ import annotations

from typing import TypedDict

from mortgage_extractor.models import DocumentType
from mortgage_extractor.schema import JsonSchema, mortgage_data_schema

_EXTRACTION_RULES = (
    "Extract only what the document states. When the document does not state a "
    "field, emit null for it: never infer, estimate, or compute a value the "
    "document does not print. For categorical fields, when none of the enum "
    'values fits, emit "other" and copy the document\'s own wording into the '
    "sibling *_detail field."
)


class ToolDefinition(TypedDict):
    name: str
    description: str
    input_schema: JsonSchema


def extract_mortgage_data() -> ToolDefinition:
    """Return the canonical mortgage-data extractor tool definition.

    The tool's input_schema is the full mortgage_data_schema. The description
    is the model's read-once instruction sheet for what the tool extracts.
    """
    return {
        "name": "extract_mortgage_data",
        "description": (
            "Record the borrower, property, loan, and income details stated in a "
            "mortgage document (loan application, appraisal, or income "
            "verification). " + _EXTRACTION_RULES
        ),
        "input_schema": mortgage_data_schema(),
    }


def classify_document() -> ToolDefinition:
    """Return the document-classifier tool definition.

    The classifier returns one of the four supported document types plus a
    one-sentence reason. The reason is what surfaces in
    ``UnsupportedDocumentTypeError`` when the type is ``"other"``.
    """
    return {
        "name": "classify_document",
        "description": (
            "Classify the mortgage document as loan_application, appraisal, "
            "income_verification, or other (anything that is none of the three), "
            "and give a one-sentence reason citing what in the document decided it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "document_type": {
                    "type": "string",
                    "enum": [t.value for t in DocumentType],
                    "description": "The document's type.",
                },
                "reason": {
                    "type": "string",
                    "description": "One sentence explaining the classification.",
                },
            },
            "required": ["document_type", "reason"],
        },
    }


def doc_type_extractor(doc_type: DocumentType) -> ToolDefinition:
    """Return a doc-type-tailored extractor tool.

    The canonical schema is shared across document types. This function
    narrows the schema's ``required`` list to the sections a given document
    type is expected to carry, so each extractor tool only forces the model
    to populate the sections that document type actually contains.

    Friction-notes warning: every entry in the per-type required list is a
    license to fabricate when the document is silent. Pick what each document
    type *carries*, not what would be nice to have.
    """
    input_schema = mortgage_data_schema()
    input_schema["required"] = _required_sections_for(doc_type)
    label = doc_type.value.replace("_", " ")
    return {
        "name": f"extract_{doc_type.value}",
        "description": (
            f"Extractor for {label} documents. Record the mortgage details this "
            f"{label} states; populate the required sections "
            f"({', '.join(input_schema['required'])}) and include any other section "
            "only if the document actually describes it. " + _EXTRACTION_RULES
        ),
        "input_schema": input_schema,
    }


def flag_for_review() -> ToolDefinition:
    """Return the escape-hatch tool the model calls when it cannot extract.

    Registered alongside the doc-type-specific extractor for Exercise 2's
    ``tool_choice="any"`` extraction pass. The presence of this second tool
    is what makes ``"any"`` meaningful — with only one tool registered, the
    API behaves the same as forced.
    """
    return {
        "name": "flag_for_review",
        "description": (
            "Flag the document for human review instead of extracting it. Use this "
            "when the document is unreadable, is not the expected document type, or "
            "cannot be extracted without guessing required values."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why the document cannot be extracted reliably.",
                },
            },
            "required": ["reason"],
        },
    }


def _required_sections_for(doc_type: DocumentType) -> list[str]:
    """Which top-level sections must appear in the extractor's output.

    A loan application document carries borrower, property, and loan details
    together. An appraisal centres on the property. An income-verification
    document identifies the borrower and reports their income; it typically
    does not state the loan amount or describe the property.
    """
    sections = {
        DocumentType.LOAN_APPLICATION: ["borrower", "property", "loan"],
        DocumentType.APPRAISAL: ["property"],
        DocumentType.INCOME_VERIFICATION: ["borrower", "income"],
    }
    if doc_type not in sections:
        raise ValueError(f"No extractor is defined for document type {doc_type.value!r}")
    return list(sections[doc_type])


__all__ = [
    "ToolDefinition",
    "classify_document",
    "doc_type_extractor",
    "extract_mortgage_data",
    "flag_for_review",
]
