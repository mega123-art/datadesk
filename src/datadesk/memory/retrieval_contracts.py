"""Contracts for memory retrieval (task 1.10, blueprint 7.12).

Three shapes, one per stage boundary:
- QueryInterpretation: what the model reads out of a question (§2). Proposals only:
  entity mentions are names, not ids; code resolves them.
- RetrievalRequest: what the engine runs. Built by code, never by the model, and it
  must say who may see what (AccessScope): there is no default access.
- RetrievalResult: the evidence set (§9.1, §15.2). Every item keeps its statuses,
  validity, group and the reasons it was found, so nothing can pass for approved.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from datadesk.memory.contracts import EntityType, KnowledgeType

QUERY_INTERPRETATION_V1 = "query_interpretation_v1"
MAX_SUB_QUERIES = 5

# ── Stage 1: query understanding (model output) ─────────────────────────────

Intent = Literal[
    "definition_lookup",  # what does X mean, which definition applies
    "decision_history",  # what was decided, by whom, what changed
    "fact_lookup",  # a value or a statement about the business
    "historical_audit",  # what did we know at a past date
    "investigation_context",  # earlier findings about a topic
    "general",
]


class EntityMention(BaseModel):
    """A business thing named in the question, as written."""

    model_config = ConfigDict(extra="forbid")
    text: str
    entity_type: EntityType


class QueryInterpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    entities: list[EntityMention]
    knowledge_types: list[KnowledgeType]  # empty means any
    period_start: date | None = None  # business period asked about, [start, end)
    period_end: date | None = None
    period_evidence: str | None = None  # the question's words the period comes from
    as_known_at: date | None = None  # only for "what did we know then" questions
    wants_official_only: bool  # the question asks for the approved / official answer
    sub_queries: list[str]  # the smaller searches the question needs (§2 decomposition)
    ambiguities: list[str] = []  # what must be asked back, e.g. a month without a year


def check_query_interpretation(result: QueryInterpretation, question: str) -> list[str]:
    """Layer 3 (meaning). Returns the problems found; empty means acceptable."""
    problems: list[str] = []
    if not result.sub_queries or len(result.sub_queries) > MAX_SUB_QUERIES:
        problems.append(f"sub_queries must hold 1 to {MAX_SUB_QUERIES} searches")
    if any(not q.strip() for q in result.sub_queries):
        problems.append("sub_queries must not be empty strings")
    if any(not e.text.strip() for e in result.entities):
        problems.append("entity mentions must not be empty")
    has_period = result.period_start is not None or result.period_end is not None
    if has_period and (not result.period_evidence or result.period_evidence not in question):
        problems.append("a period needs period_evidence quoted word for word from the question")
    if result.period_start and result.period_end and result.period_start >= result.period_end:
        problems.append("period_start must be before period_end")
    if result.as_known_at is not None and result.intent != "historical_audit":
        problems.append("as_known_at is only for historical_audit questions")
    return problems


# ── Stage 2: the request the engine runs (built by code) ────────────────────

ScopeType = Literal["tenant", "workspace", "team", "user", "project", "conversation"]
Sensitivity = Literal["ordinary", "confidential", "restricted", "highly_sensitive"]
SENSITIVITY_ORDER: tuple[Sensitivity, ...] = (
    "ordinary",
    "confidential",
    "restricted",
    "highly_sensitive",
)


@dataclass(frozen=True)
class AccessScope:
    """What the asker may see (§5.1 hard filters). Until task 1.14 adds principals and
    roles, the caller states it explicitly. A scope id of None is only valid for the
    tenant-wide scope, matching the schema's rule."""

    scopes: frozenset[tuple[ScopeType, str | None]]
    max_sensitivity: Sensitivity = "ordinary"

    def __post_init__(self) -> None:
        if not self.scopes:
            raise ValueError("access must name at least one scope: there is no default access")
        for scope_type, scope_id in self.scopes:
            if (scope_type == "tenant") != (scope_id is None):
                raise ValueError(f"scope {scope_type!r} needs an id exactly when not 'tenant'")

    @property
    def sensitivity_levels(self) -> tuple[Sensitivity, ...]:
        """Every level up to and including the maximum."""
        return SENSITIVITY_ORDER[: SENSITIVITY_ORDER.index(self.max_sensitivity) + 1]

    @classmethod
    def parse(cls, scopes: Sequence[str], max_sensitivity: str = "ordinary") -> "AccessScope":
        """From text, e.g. ["tenant", "workspace:finance"]: the same `type:id` spelling
        the store uses. Raises ValueError for an unknown type or level."""
        parsed: set[tuple[ScopeType, str | None]] = set()
        for written in scopes:
            scope_type, _, scope_id = written.strip().partition(":")
            if scope_type not in get_args(ScopeType):
                raise ValueError(f"unknown scope type {scope_type!r} in {written!r}")
            parsed.add((scope_type, scope_id.strip() or None))  # type: ignore[arg-type]
        if max_sensitivity not in SENSITIVITY_ORDER:
            raise ValueError(f"unknown sensitivity {max_sensitivity!r}")
        return cls(frozenset(parsed), max_sensitivity)  # type: ignore[arg-type]


Eligibility = Literal["include_candidates", "governed_only"]


@dataclass(frozen=True)
class RetrievalRequest:
    tenant: str
    question: str
    access: AccessScope
    searches: tuple[str, ...]  # one text per lexical / semantic search
    entity_ids: tuple[UUID, ...] = ()  # resolved canonical entities, for structured search
    # A hint from the interpreter, kept in the trace. Not a filter (§5.1 does not list it):
    # a wrong guess would hide evidence. Its use as a ranking signal is tuned in 1.15.
    knowledge_types: tuple[str, ...] = ()
    valid_from: date | None = None  # hard filter: overlaps [valid_from, valid_to)
    valid_to: date | None = None
    known_at: datetime | None = None  # None means now (current corrected history)
    eligibility: Eligibility = "include_candidates"
    per_search_limit: int = 50  # ADR-0002 starting values
    rerank_limit: int = 30

    def __post_init__(self) -> None:
        if not self.searches or any(not s.strip() for s in self.searches):
            raise ValueError("a request needs at least one non-empty search text")
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("valid_from must be before valid_to")
        if self.per_search_limit <= 0 or self.rerank_limit <= 0:
            raise ValueError("per_search_limit and rerank_limit must be positive")


# ── Stage 3: the result (the evidence set, §9.1 and §15.2) ──────────────────

ItemType = Literal["claim_version", "metric_version", "source_chunk"]
# §8.1: groups come from status fields, never from a relevance score.
Group = Literal["governed", "discussion", "history_or_conflict", "source_text"]
Channel = Literal["lexical", "semantic", "structured"]  # "relationship" arrives in 1.11


@dataclass(frozen=True)
class EvidenceRef:
    """A source a claim cites. The excerpt is untrusted data, never instructions."""

    source_record_id: UUID
    role: str  # supports, refutes, derived_from or contextualizes
    locator: str | None
    excerpt: str | None
    source_type: str | None = None  # e.g. "document": with the id below, a source people can find
    external_source_id: str | None = None  # the source's id in its own system


@dataclass(frozen=True)
class RetrievedItem:
    item_type: ItemType
    item_id: UUID
    text: str  # the statement, definition or chunk: data to analyse (§11.1)
    group: Group
    lifecycle_status: str | None  # None for source chunks, which have no lifecycle
    review_status: str | None
    epistemic_status: str | None  # claims only
    authority_kind: str | None
    approved_by: str | None  # as recorded; not checked against roles until 1.8 / 1.14
    subject_entity_id: UUID | None
    valid_from: date | None
    valid_to: date | None
    # False: the claim has no stated dates, so "valid then" is unknown. None: not a claim.
    validity_stated: bool | None
    reasons: tuple[str, ...]  # e.g. "lexical rank 2", "semantic rank 1"
    fused_score: float
    rerank_score: float | None = None
    evidence: tuple[EvidenceRef, ...] = ()
    evidence_withheld: int = 0  # evidence links hidden by the source's own access rules
    version_number: int | None = None  # claim or metric version; None for a source chunk


@dataclass(frozen=True)
class EntityName:
    """A resolved entity, named for people and models (7.12 §9.2 ENTITY)."""

    entity_id: UUID
    entity_type: str
    canonical_name: str


@dataclass(frozen=True)
class RetrievalResult:
    trace_id: UUID
    items: tuple[RetrievedItem, ...]
    temporal_perspective: str  # e.g. "valid 2026-09-01..2026-10-01, as known now"
    coverage_gaps: tuple[str, ...] = ()  # what was looked for and not found
    unresolved_conflicts: tuple[UUID, ...] = ()  # items whose status says disputed
    ambiguities: tuple[str, ...] = ()  # carried from interpretation, to ask back
    unindexed_versions: int = 0  # eligible claim versions with no search projection yet
    entities: tuple[EntityName, ...] = ()  # the request's resolved entities, by name
    intent: Intent = "general"  # from interpretation: sizes the context budget (task 1.12)
    asked_valid_from: date | None = None  # the business period asked about, [from, to)
    asked_valid_to: date | None = None
    # Counts of filtered-out records go to the operator's trace only: telling the asker
    # "4 records were hidden" would reveal that they exist.
