"""Coordinator — deterministic control-flow over the source readers.

Runs each scoped reader, collects successful claims into shared memory, and hands
them to synthesis. Error propagation is local-recovery: a reader that fails
returns a `ReaderResult` with structured `FailureContext`; the coordinator
proceeds on the remaining sources and annotates the gap in the briefing rather
than aborting. Only successful claims are written to shared memory — failures are
recorded as coverage gaps, not vectorized.

This is intentionally a plain control-flow function, not an LLM-driven
orchestrator (multi-agent orchestration is a separate module).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .memory import SharedMemory
from .models import ReaderResult
from .readers import (
    LOGISTICS_EXCLUSIVE_METRICS,
    NewsExtractor,
    read_audit,
    read_logistics,
    read_news,
    read_quality,
)
from .synthesis import Briefing, build_briefing

# Metrics each source is the sole expected provider of (for gap attribution).
EXCLUSIVE_METRICS = {"logistics": LOGISTICS_EXCLUSIVE_METRICS}


@dataclass
class InvestigationResult:
    briefing: Briefing
    reader_results: list[ReaderResult]


def investigate(
    supplier: str,
    data_dir: str | Path,
    extractor: NewsExtractor,
    *,
    simulate_logistics_timeout: bool = False,
    logistics_fail_after: int = 5,
    memory: SharedMemory | None = None,
) -> InvestigationResult:
    data_dir = Path(data_dir)
    news_dir = data_dir / "news"
    # A missing news directory is passed through so it surfaces as an access
    # failure instead of looking like "no news".
    articles = sorted(news_dir.glob("*.txt")) if news_dir.is_dir() else [news_dir]
    results = [
        read_audit(data_dir / "audit.json"),
        read_logistics(
            data_dir / "logistics.csv",
            fail_after=logistics_fail_after if simulate_logistics_timeout else None,
        ),
        read_quality(data_dir / "quality.sqlite"),
        *(read_news(article, extractor) for article in articles),
    ]

    # A failed read's partial results stay in its FailureContext: they are neither
    # synthesized nor vectorized.
    claims = [c for r in results if r.ok for c in r.claims]
    reported = {c.metric_id for c in claims}

    unavailable: dict[str, str] = {}
    unavailable_sources: list[str] = []
    for r in results:
        if r.ok:
            continue
        failure = r.error.failure_type if r.error else "unknown failure"
        note = f"{r.source} ({failure})"
        if note not in unavailable_sources:
            unavailable_sources.append(note)
        for metric_id in EXCLUSIVE_METRICS.get(r.source, ()):
            if metric_id not in reported:
                unavailable[metric_id] = f"{r.source} unavailable ({failure})"

    if memory is None:
        memory = SharedMemory()
    memory.add_claims(claims)

    briefing = build_briefing(
        supplier,
        claims,
        memory,
        unavailable=unavailable,
        unavailable_sources=unavailable_sources,
    )
    return InvestigationResult(briefing=briefing, reader_results=results)
