"""Live news-claim extraction via the Anthropic SDK.

`read_news` accepts any `NewsExtractor`; in production this implementation calls
Claude with a structured-output contract to convert article prose into claim
dicts. Tests inject a recorded-fixture extractor instead, so the test suite runs
offline — but the recorded fixtures were themselves produced by this same
extraction task against real Claude.

The prompt states the goal and the output contract; it does not prescribe
step-by-step parsing. It names the target supplier so the model can flag — not
silently resolve — an ambiguous entity match.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MODEL = "claude-opus-4-8"
MAX_TOKENS = 4096

_CLAIM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "claim": {"type": "string"},
                    "evidence": {"type": "string"},
                    "source_date": {"type": "string", "format": "date"},
                    "confidence": {"type": "number"},
                    "metric_id": {"type": "string"},
                    "needs_identifier": {"type": "boolean"},
                    "candidates": {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "claim",
                    "evidence",
                    "source_date",
                    "confidence",
                    "metric_id",
                    "needs_identifier",
                    "candidates",
                ],
            },
        }
    },
    "required": ["claims"],
}


def _system_prompt(supplier: str) -> str:
    return f"""You extract supply-chain risk findings about one supplier, {supplier}, from a \
news article, as a structured claim-source mapping.

Goal: capture every finding in the article that bears on the supply-chain risk of {supplier}, \
each traceable to what the article actually says.

Output contract, per claim:
- claim: one self-contained sentence stating the finding.
- evidence: the supporting passage, quoted from the article.
- source_date: ISO date (YYYY-MM-DD) the finding is reported for, taken from the article.
- confidence: 0.0 to 1.0, how directly the article supports the claim.
- metric_id: snake_case identifier of the risk described (e.g. port_disruption).
- needs_identifier: true when the article does not make clear that the finding is about \
{supplier} rather than a similarly named company; otherwise false.
- candidates: when needs_identifier is true, every company the mention could refer to; \
otherwise an empty list.

Never guess which company an ambiguous mention refers to: flag it and list the candidates.
If the article contains nothing about {supplier}, return an empty claims list."""


class AnthropicNewsExtractor:
    """Extracts claim dicts from article prose using the Anthropic SDK."""

    def __init__(self, supplier: str, client: Any | None = None) -> None:
        self.supplier = supplier
        if client is None:
            import anthropic  # imported lazily so tests need no SDK credentials

            client = anthropic.Anthropic()
        self._client: Any = client

    def extract(self, article_text: str) -> list[dict[str, object]]:
        response = self._client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=self._system_prompt_for(),
            messages=[{"role": "user", "content": article_text}],
            output_config={"format": {"type": "json_schema", "schema": _CLAIM_SCHEMA}},
        )
        text = next(block.text for block in response.content if block.type == "text")
        payload = json.loads(text)
        return [dict(claim) for claim in payload["claims"]]

    def _system_prompt_for(self) -> str:
        return _system_prompt(self.supplier)


class RecordedNewsExtractor:
    """Replays recorded extraction output keyed by article text.

    Lets the CLI run offline against the stored fixtures (themselves produced by
    `AnthropicNewsExtractor` against real Claude). Same interface as the live
    extractor, so `read_news` is agnostic to which one it gets.
    """

    def __init__(self, news_dir: str | Path, fixture_dir: str | Path) -> None:
        news_dir, fixture_dir = Path(news_dir), Path(fixture_dir)
        self._by_text: dict[str, list[dict[str, object]]] = {}
        for article in news_dir.glob("*.txt"):
            fixture = fixture_dir / f"{article.stem}.json"
            if fixture.exists():
                self._by_text[article.read_text().strip()] = json.loads(fixture.read_text())

    def extract(self, article_text: str) -> list[dict[str, object]]:
        return self._by_text.get(article_text.strip(), [])
