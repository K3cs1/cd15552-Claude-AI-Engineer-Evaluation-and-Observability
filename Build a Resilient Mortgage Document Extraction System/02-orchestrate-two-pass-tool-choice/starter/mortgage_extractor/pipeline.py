"""Two-pass extraction pipeline: classify, then extract.

The classification pass uses ``tool_choice={"type":"tool","name":...}`` — the
model is forced to call the classifier and cannot return free text. The
extraction pass uses ``tool_choice={"type":"any"}`` against a small set of
doc-type-specific tools (a primary extractor plus a ``flag_for_review`` escape
hatch). ``"any"`` rather than ``"auto"`` because ``"auto"`` would permit a
conversational text fallback; ``"any"`` guarantees a ``tool_use`` block.

This is a broad-then-pinpoint pattern: classify the document first, then drill
into the doc-type-specific extractor with a fallback for unrecoverable cases.
"""
from __future__ import annotations

import logging

from anthropic.types import Message, ToolUseBlock

from mortgage_extractor import prompts
from mortgage_extractor.client import RecordingClient
from mortgage_extractor.config import DEFAULT_MAX_TOKENS, DEFAULT_MODEL
from mortgage_extractor.errors import (
    ExtractionError,
    FlaggedForReviewError,
    UnsupportedDocumentTypeError,
)
from mortgage_extractor.models import (
    Classification,
    DocumentType,
    MortgageExtraction,
)
from mortgage_extractor.tools import (
    ToolDefinition,
    classify_document,
    doc_type_extractor,
    flag_for_review,
)

log = logging.getLogger(__name__)


class Pipeline:
    """Two-pass classifier + extractor over the Anthropic Messages API."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        client: RecordingClient | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self.model = model
        self.client = client or RecordingClient()
        self.max_tokens = max_tokens

    def run(self, document_text: str) -> MortgageExtraction:
        """Classify, then extract. Short-circuit on DocumentType.OTHER."""
        classification = self.classify_document(document_text)
        log.info(
            "Classified document as %s: %s",
            classification.document_type.value,
            classification.reason,
        )
        if classification.document_type is DocumentType.OTHER:
            raise UnsupportedDocumentTypeError(classification.reason)
        return self.extract(document_text, classification.document_type)

    def classify_document(self, document_text: str) -> Classification:
        """Pass 1: forced classifier call.

        Force the model to call the classifier tool exactly once via
        ``tool_choice={"type": "tool", "name": <classifier name>}``. This pass
        must produce a routing decision, not free text.
        """
        tool = classify_document()
        response = self.client.call(
            model=self.model,
            max_tokens=self.max_tokens,
            system=prompts.classifier_system_prompt(),
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=[{"role": "user", "content": document_text}],
        )
        block = _single_tool_use_block(response, expected_name=tool["name"])
        return Classification.model_validate(block.input)

    def extract(
        self,
        document_text: str,
        doc_type: DocumentType,
    ) -> MortgageExtraction:
        """Pass 2: tool_choice="any" extraction.

        Register the doc-type-specific extractor alongside ``flag_for_review``
        and let the model choose. ``"any"`` is what makes that choice
        meaningful — with a single tool registered, the API would behave the
        same as forced.
        """
        if doc_type is DocumentType.OTHER:
            raise UnsupportedDocumentTypeError(
                "extract() should not be called for DocumentType.OTHER; "
                "the classifier short-circuits before extraction"
            )

        extractor = doc_type_extractor(doc_type)
        escape_hatch = flag_for_review()
        tools: list[ToolDefinition] = [extractor, escape_hatch]
        response = self.client.call(
            model=self.model,
            max_tokens=self.max_tokens,
            system=prompts.extractor_system_prompt(doc_type),
            tools=tools,
            tool_choice={"type": "any"},
            messages=[{"role": "user", "content": document_text}],
        )
        block = _single_tool_use_block(response)

        if block.name == escape_hatch["name"]:
            reason = str(block.input.get("reason", "")) if isinstance(block.input, dict) else ""
            raise FlaggedForReviewError(reason)
        if block.name == extractor["name"]:
            return MortgageExtraction.model_validate(block.input)
        raise ExtractionError(
            f"Unexpected tool call {block.name!r}; expected "
            f"{extractor['name']!r} or {escape_hatch['name']!r}"
        )


def _single_tool_use_block(
    response: Message,
    *,
    expected_name: str | None = None,
) -> ToolUseBlock:
    """Pull the one ToolUseBlock out of an Anthropic Message response.

    Structured output lives in the ``tool_use`` block, not in the assistant
    text. Walk ``response.content`` looking for ``ToolUseBlock`` entries; if
    ``expected_name`` is set, narrow to matching blocks.
    """
    blocks = [b for b in response.content if isinstance(b, ToolUseBlock)]
    if not blocks:
        received = [type(b).__name__ for b in response.content]
        raise ExtractionError(
            f"Response contained no tool_use block; received content blocks: {received}"
        )
    if expected_name is None:
        return blocks[0]
    for block in blocks:
        if block.name == expected_name:
            return block
    raise ExtractionError(
        f"Expected a call to {expected_name!r}; received tool calls: "
        f"{[b.name for b in blocks]}"
    )
