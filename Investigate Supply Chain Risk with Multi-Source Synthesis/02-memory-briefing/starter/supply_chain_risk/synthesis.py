"""Synthesis — turn provenance-carrying claims into an executive briefing.

The synthesis is deterministic Python (not an LLM call), so provenance
preservation and conflict annotation are *guaranteed*, not merely prompted:

- claims are grouped by the metric they describe (with shared-memory retrieval
  catching near-duplicate metric ids);
- each group is classified Well-Established / Contested / Incomplete;
- conflicts are **annotated, not arbitrated** — every conflicting value is kept
  with its source and date, and no single/averaged value is emitted;
- each finding carries a coverage annotation and an escalation flag driven by
  explicit criteria (never by model confidence or sentiment).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .memory import SharedMemory, _claim_id
from .models import Claim

WELL_ESTABLISHED = "Well-Established"
CONTESTED = "Contested"
INCOMPLETE = "Incomplete"
SECTIONS = (WELL_ESTABLISHED, CONTESTED, INCOMPLETE)

REL_TOL = 0.10  # values within 10% are treated as agreeing

# Metrics the investigation always tries to assess; a tracked metric with no
# usable source is reported as Incomplete (a coverage gap, not a fabricated one).
TRACKED_METRICS = (
    "on_time_delivery_rate",
    "defect_rate_ppm",
    "average_lead_time_days",
    "production_capacity_utilization",
)
# Metrics whose contested/incomplete state warrants human escalation.
HIGH_IMPACT = frozenset(
    {"on_time_delivery_rate", "defect_rate_ppm", "production_capacity_utilization"}
)
LOGISTICS = "logistics"
NEWS = "industry_news"


def _tokens(metric_id: str) -> set[str]:
    return set(metric_id.split("_"))


@dataclass
class MetricGroup:
    metric_id: str
    claims: list[Claim]


def group_by_metric(claims: list[Claim], memory: SharedMemory | None = None) -> list[MetricGroup]:
    """Cluster claims describing the same metric.

    Claims with an identical metric_id always group together. When `memory` is
    given, near-duplicate metric ids (different strings, same concept) are merged
    too: two claims unify if shared-memory retrieval ranks them as neighbours and
    their metric ids share at least two tokens (e.g. defect_rate / defect_rate_ppm).
    """
    parent = list(range(len(claims)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        parent[find(j)] = find(i)

    first_with_metric: dict[str, int] = {}
    for i, c in enumerate(claims):
        union(first_with_metric.setdefault(c.metric_id, i), i)

    if memory is not None:
        index_by_id = {_claim_id(c): i for i, c in enumerate(claims)}
        for i, c in enumerate(claims):
            for neighbour in memory.related_to(c):
                # The store may hold claims outside this call; ignore those.
                j = index_by_id.get(_claim_id(neighbour))
                if j is not None and len(_tokens(c.metric_id) & _tokens(neighbour.metric_id)) >= 2:
                    union(i, j)

    clusters: defaultdict[int, list[Claim]] = defaultdict(list)
    for i, c in enumerate(claims):
        clusters[find(i)].append(c)
    groups = [MetricGroup(_canonical_metric_id(cs), cs) for cs in clusters.values()]
    return sorted(groups, key=lambda g: g.metric_id)


def _canonical_metric_id(claims: list[Claim]) -> str:
    """Most common metric_id; ties prefer a tracked metric, then alphabetical order."""
    counts = Counter(c.metric_id for c in claims)
    return min(counts, key=lambda m: (-counts[m], m not in TRACKED_METRICS, m))


@dataclass
class Finding:
    metric_id: str
    classification: str
    claims: list[Claim]
    coverage: str
    escalate: bool
    escalation_reason: str = ""

    @property
    def sources(self) -> list[str]:
        seen: list[str] = []
        for c in self.claims:
            if c.source not in seen:
                seen.append(c.source)
        return seen


def _source_values(claims: list[Claim]) -> dict[str, float]:
    values: dict[str, float] = {}
    for c in claims:
        if c.value is not None and c.source not in values:
            values[c.source] = c.value
    return values


def _disagree(values: list[float]) -> bool:
    if len(values) < 2:
        return False
    low, high = min(values), max(values)
    return (high - low) / max(abs(low), abs(high), 1e-9) > REL_TOL


def _classify(group: MetricGroup) -> tuple[str, str]:
    """Return (classification, coverage_badge) for a present metric group."""
    n_sources = len({c.source for c in group.claims})
    if n_sources < 2:
        return WELL_ESTABLISHED, "single source only"
    if _disagree(list(_source_values(group.claims).values())):
        return CONTESTED, f"{n_sources} sources, conflicting"
    return WELL_ESTABLISHED, f"corroborated across {n_sources} sources"


def _escalation(metric_id: str, classification: str, claims: list[Claim]) -> tuple[bool, str]:
    """Explicit escalation criteria — never confidence/sentiment.

    Few-shot intent:
      on_time_delivery_rate Contested (high-impact) -> escalate
      defect_rate_ppm Well-Established               -> do not escalate
      production_capacity_utilization Incomplete     -> escalate (high-impact gap)
      supplier_financial_distress needs_identifier   -> escalate for clarification
    """
    if any(c.needs_identifier for c in claims):
        return True, "ambiguous supplier match, needs clarification"
    if metric_id in HIGH_IMPACT and classification == CONTESTED:
        return True, "high-impact metric with conflicting sources"
    if metric_id in HIGH_IMPACT and classification == INCOMPLETE:
        return True, "high-impact metric with no usable source"
    return False, ""


@dataclass
class Briefing:
    supplier: str
    findings: list[Finding] = field(default_factory=list)
    unavailable_sources: list[str] = field(default_factory=list)

    def section(self, name: str) -> list[Finding]:
        return [f for f in self.findings if f.classification == name]

    @property
    def escalations(self) -> list[Finding]:
        return [f for f in self.findings if f.escalate]

    def render(self) -> str:
        lines = [f"# Supply Chain Risk Briefing — {self.supplier}", ""]
        if self.unavailable_sources:
            lines.append(f"> Sources unavailable: {', '.join(self.unavailable_sources)}")
            lines.append("")
        for name in SECTIONS:
            lines.append(f"## {name}")
            findings = self.section(name)
            if not findings:
                lines.append("_none_")
                lines.append("")
                continue
            for f in findings:
                lines.extend(_render_finding(f))
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"


def _render_finding(f: Finding) -> list[str]:
    flag = f" [ESCALATE: {f.escalation_reason}]" if f.escalate else ""
    lines = [f"### {f.metric_id} ({f.coverage}){flag}", ""]
    if f.classification == INCOMPLETE:
        return [*lines, f"- Coverage: {f.coverage}", ""]

    numeric = [c for c in f.claims if c.value is not None]
    qualitative = [c for c in f.claims if c.value is None]

    if numeric and all(c.source == LOGISTICS for c in numeric):
        lines += ["| Metric | Value | As of | Source |", "|---|---|---|---|"]
        lines += [
            f"| {c.metric_id} | {_format_value(c)} | {c.source_date.isoformat()} | {c.source} |"
            for c in numeric
        ]
        lines.append("")
    elif numeric:
        # Every reported value is listed with its provenance; none is averaged or dropped.
        lines.append("- Reported values by source:")
        lines += [
            f"  - {c.source}: {_format_value(c)} (as of {c.source_date.isoformat()})"
            for c in numeric
        ]
        lines.append("")

    for c in qualitative:
        prose = " ".join(c.claim.split())
        lines.append(f"> {prose} ({c.source}, {c.source_date.isoformat()})")
        if c.needs_identifier:
            lines += [">", f"> Could refer to: {', '.join(c.candidates) or 'unknown'}"]
        lines.append("")
    return lines


def _format_value(c: Claim) -> str:
    return f"{c.value} {c.unit}" if c.unit else f"{c.value}"


def build_briefing(
    supplier: str,
    claims: list[Claim],
    memory: SharedMemory | None = None,
    *,
    tracked_metrics: tuple[str, ...] = TRACKED_METRICS,
    unavailable: dict[str, str] | None = None,
    unavailable_sources: list[str] | None = None,
) -> Briefing:
    """Assemble the coverage-tagged briefing.

    `unavailable` maps a metric_id to a failure reason (from a source that could
    not be read) so its metric is reported under Incomplete with that context.
    """
    findings: list[Finding] = []
    for group in group_by_metric(claims, memory):
        classification, coverage = _classify(group)
        escalate, reason = _escalation(group.metric_id, classification, group.claims)
        findings.append(
            Finding(group.metric_id, classification, group.claims, coverage, escalate, reason)
        )

    # Check the claims' own ids, not the group ids: a metric merged into a
    # near-duplicate's group is still covered.
    covered = {c.metric_id for c in claims}
    gap_reasons = dict.fromkeys(tracked_metrics, "no source reports this metric")
    gap_reasons.update(unavailable or {})
    for metric_id, gap_reason in gap_reasons.items():
        if metric_id in covered:
            continue
        escalate, reason = _escalation(metric_id, INCOMPLETE, [])
        findings.append(
            Finding(metric_id, INCOMPLETE, [], f"missing source: {gap_reason}", escalate, reason)
        )

    findings.sort(key=lambda f: (SECTIONS.index(f.classification), f.metric_id))
    return Briefing(
        supplier=supplier,
        findings=findings,
        unavailable_sources=list(unavailable_sources or []),
    )
