"""The memory context package (task 1.12; 7.11 §20, 7.12 §9-10, ADR-0003).

Four things stay separate (7.12 §9.1): the candidate set and the evidence set come
from retrieval; this module describes the context package built from the evidence
set; the answer is the agent's (Phase 2/3). The package holds evidence and notes the
code derived from it. Task instructions belong to the harness.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from datadesk.memory.retrieval_contracts import EntityName, Intent, RetrievedItem
from datadesk.memory.summary_contracts import MemorySummary

# ── Sections ─────────────────────────────────────────────────────────────────

Section = Literal["approved", "evidence", "history", "conflicts", "discussion", "investigations"]
# 7.12 §9.4 priority order: also the order the package is shown in.
SECTION_ORDER: tuple[Section, ...] = (
    "approved",  # applicable governed definitions and facts
    "evidence",  # direct supporting source text
    "history",  # superseded and retracted versions
    "conflicts",  # disputed records and alternative claims
    "discussion",  # unreviewed claims
    "investigations",  # earlier analyses (Phase 3; always empty until then)
)
# Never dropped for space: the governed answer, and conflicts (§9.4: "do not silently
# drop important conflicts just to fit the budget").
MANDATORY: frozenset[Section] = frozenset({"approved", "conflicts"})


def section_for(item: RetrievedItem) -> Section:
    """Which section an item belongs to. Like the group, it comes from status only."""
    if item.group == "governed":
        return "approved"
    if item.group == "source_text":
        return "evidence"
    if item.group == "discussion":
        return "discussion"
    if item.review_status == "disputed" or item.epistemic_status == "disputed":
        return "conflicts"
    return "history"


# ── Budgets (7.12 §9.3: adapt to the question; starting values, tuned in 1.15) ──


@dataclass(frozen=True)
class BudgetProfile:
    """`total` tokens for the whole package. The mandatory sections take what they need
    first; the rest is shared out by `shares`, and space one section leaves unused goes
    to the next in priority order."""

    total: int
    shares: Mapping[Section, float]

    def __post_init__(self) -> None:
        if self.total <= 0:
            raise ValueError("a budget must be positive")
        if set(self.shares) & MANDATORY:
            raise ValueError("mandatory sections take what they need; they have no share")
        if any(s < 0 for s in self.shares.values()) or sum(self.shares.values()) > 1 + 1e-9:
            raise ValueError("shares must be non-negative and add up to at most 1")


_SHARES: Mapping[Section, float] = MappingProxyType(
    {"evidence": 0.4, "history": 0.2, "discussion": 0.2, "investigations": 0.2}
)
BUDGETS: Mapping[Intent, BudgetProfile] = MappingProxyType(
    {
        "definition_lookup": BudgetProfile(2000, _SHARES),
        "fact_lookup": BudgetProfile(2000, _SHARES),
        "decision_history": BudgetProfile(6000, _SHARES),
        "historical_audit": BudgetProfile(6000, _SHARES),
        "investigation_context": BudgetProfile(8000, _SHARES),
        "general": BudgetProfile(8000, _SHARES),
    }
)

# ── What the package holds ───────────────────────────────────────────────────


@dataclass(frozen=True)
class PackageEntry:
    section: Section
    item: RetrievedItem
    tokens: int  # of this entry as rendered, by the package's counter


NoteKind = Literal[
    "applies_only_within",  # a version's validity ends or starts inside the asked period
    "approver_not_recorded",  # approved status, but no recorded approver to cite
    "dates_not_stated",  # no validity dates: "valid then" is unknown
    "no_governed_record",  # nothing approved was found
    "unresolved_conflict",  # disputed records the answer must mention
    "evidence_withheld",  # cited sources hidden by their own access rules
    "over_budget",  # mandatory content alone exceeds the budget
    "omitted_for_space",  # items left out, listed in `omissions`
    "summarized_for_space",  # left-out items condensed in an unreviewed summary
]


@dataclass(frozen=True)
class DerivedNote:
    """Written by code from the evidence, never by a model and never from source text."""

    kind: NoteKind
    text: str
    item_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class Omission:
    section: Section
    item_id: UUID
    reason: Literal["budget", "duplicate"]
    tokens: int
    summarized_by: UUID | None = None  # the summary that condenses it, if any


# Only these sections may be condensed (ADR-0003): never approved knowledge, conflicts
# or history.
SUMMARIZABLE: tuple[Section, ...] = ("evidence", "discussion")


@dataclass(frozen=True)
class PackageSummary:
    section: Section
    summary: MemorySummary
    tokens: int  # as rendered, separator included


@dataclass(frozen=True)
class ContextPackage:
    question: str
    retrieval_trace_id: UUID
    temporal_perspective: str
    entities: tuple[EntityName, ...]
    entries: tuple[PackageEntry, ...]  # in SECTION_ORDER, best first inside a section
    notes: tuple[DerivedNote, ...]
    omissions: tuple[Omission, ...]
    budget: int
    used_tokens: int
    counter: str  # which TokenCounter measured it
    coverage_gaps: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()  # to ask back before answering
    unindexed_versions: int = 0
    summaries: tuple[PackageSummary, ...] = ()
    summary_errors: tuple[str, ...] = ()  # for the operator; never rendered
    by_section: Mapping[Section, tuple[PackageEntry, ...]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        grouped = {s: tuple(e for e in self.entries if e.section == s) for s in SECTION_ORDER}
        object.__setattr__(self, "by_section", MappingProxyType(grouped))

    @property
    def over_budget(self) -> bool:
        return self.used_tokens > self.budget
