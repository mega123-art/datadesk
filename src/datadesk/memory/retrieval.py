"""Memory retrieval engine (task 1.10, blueprint 7.12).

The port first, then the engine (§15-16). The port: what the engine searches through. Each search method returns
candidates that already passed every hard filter (§5.1): the store applies them
inside the search, before ranking, so a filtered record can never be rescued by a
high score and a filter can never empty a top-50 list that had allowed records below.
Domain code: the database arrives through `RetrievalStore`.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from time import monotonic
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from datadesk.memory.ingestion import canonical_key, normalize_alias
from datadesk.memory.prompts import INTERPRET_PROMPT_VERSION, INTERPRET_SYSTEM, question_message
from datadesk.memory.retrieval_contracts import (
    QUERY_INTERPRETATION_V1,
    AccessScope,
    EntityName,
    EvidenceRef,
    Group,
    Intent,
    ItemType,
    QueryInterpretation,
    RetrievalRequest,
    RetrievalResult,
    RetrievedItem,
    check_query_interpretation,
)
from datadesk.shared.model_gateway import Message, ModelRequest, StructuredModel, StructuredResult
from datadesk.shared.retrieval_models import Embedder, Reranker


class RetrievalError(Exception):
    """Retrieval cannot run (for example, an unknown tenant)."""


@dataclass(frozen=True)
class Candidate:
    """One allowed item, as a search method found it. Statuses are read live from the
    claim, metric or source rows, never from the search copy."""

    item_type: ItemType
    item_id: UUID  # claim version, metric version, or (for a chunk) its projection
    text: str
    lifecycle_status: str | None = None
    review_status: str | None = None
    epistemic_status: str | None = None
    authority_kind: str | None = None
    approved_by: str | None = None
    subject_entity_id: UUID | None = None
    valid_from: date | None = None  # None: open on that side
    valid_to: date | None = None
    source_record_id: UUID | None = None  # chunks only
    chunk_start: int | None = None
    chunk_end: int | None = None
    version_number: int | None = None  # claim or metric version
    source_type: str | None = None  # chunks only: what the source is, and its own id
    source_external_id: str | None = None

    @property
    def key(self) -> tuple[ItemType, UUID]:
        """What makes two hits the same item, across search methods."""
        return (self.item_type, self.item_id)


class RetrievalStore(Protocol):
    """Every method applies the request's hard filters: tenant, access scope,
    sensitivity, lifecycle (never deleted or rejected; no candidates when
    governed_only), what was recorded by `known_at`, and overlap with the asked period."""

    def lexical(
        self, request: RetrievalRequest, query: str, model: str, limit: int
    ) -> list[Candidate]:
        """BM25 over claim, metric and chunk projections, best first; matches only.
        `model` picks one embedding model's projections, so no item appears twice."""
        ...

    def semantic(
        self, request: RetrievalRequest, vector: Sequence[float], model: str, limit: int
    ) -> list[Candidate]:
        """Exact cosine distance over projections embedded by `model`, nearest first."""
        ...

    def structured(self, request: RetrievalRequest, limit: int) -> list[Candidate]:
        """Claim and metric versions of the request's entities, straight from the main
        tables (indexed or not): dated before undated, then most recently recorded."""
        ...

    def evidence(
        self, request: RetrievalRequest, claim_version_ids: Sequence[UUID]
    ) -> dict[UUID, tuple[tuple[EvidenceRef, ...], int]]:
        """Per claim version: the evidence the asker may see, and how many links were
        withheld because the cited source's own current access rules forbid it."""
        ...

    def unindexed(self, request: RetrievalRequest, model: str) -> int:
        """Allowed claim versions that have no current projection for `model`."""
        ...

    def rejections(self, request: RetrievalRequest) -> Mapping[str, int]:
        """For the trace only: the request's entities' claim versions in this tenant
        that each hard filter excluded."""
        ...

    def resolve_entities(
        self, tenant: str, keys: Sequence[str], aliases: Sequence[str]
    ) -> list[UUID]:
        """Entities whose canonical key is in `keys` or that have an approved alias in
        `aliases`. Exact matching only; fuzzy matching is task 1.7."""
        ...

    def entity_names(self, tenant: str, entity_ids: Sequence[UUID]) -> list[EntityName]:
        """Canonical names of these entities, in the order given."""
        ...

    def save_trace(self, tenant: str, trace: "TraceRecord") -> UUID:
        """Store one content-free trace and return its id."""
        ...


# ── The engine ───────────────────────────────────────────────────────────────

# Bump when ranking, grouping or filter rules change. v2: knowledge type is not a filter.
RETRIEVAL_VERSION = "retrieval-v2"
RRF_K = 60

# §8.1 presentation order: the governed answer, its evidence, discussion, then history.
GROUP_ORDER: tuple[Group, ...] = ("governed", "source_text", "discussion", "history_or_conflict")


@dataclass(frozen=True)
class TraceRecord:
    """What a trace stores (7.12 §14). Ids, counts, settings and reasons: no content."""

    requested_by: str
    question_hash: str
    settings: Mapping[str, Any]
    counts: Mapping[str, Any]
    selected: Sequence[Mapping[str, Any]]
    status: Literal["succeeded", "failed"]
    duration_ms: int
    interpreter_model: str | None = None
    embedding_model: str | None = None
    rerank_model: str | None = None
    error: str | None = None
    retrieval_version: str = RETRIEVAL_VERSION
    interpreter_prompt_version: str | None = None


@dataclass(frozen=True)
class Fused:
    candidate: Candidate
    score: float
    reasons: tuple[str, ...]


def fuse(rankings: Sequence[tuple[str, Sequence[Candidate]]], k: int = RRF_K) -> list[Fused]:
    """Reciprocal Rank Fusion (§4): score = sum of 1 / (k + rank) over the rankings an
    item appears in. Ranking only: it decides what is worth inspecting, never authority."""
    scores: dict[tuple[str, UUID], float] = {}
    reasons: dict[tuple[str, UUID], list[str]] = {}
    found: dict[tuple[str, UUID], Candidate] = {}
    for name, ranking in rankings:
        for rank, candidate in enumerate(ranking, start=1):
            key = candidate.key
            found.setdefault(key, candidate)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            reasons.setdefault(key, []).append(f"{name} rank {rank}")
    ordered = sorted(found, key=lambda key: (-scores[key], str(key[1])))
    return [Fused(found[key], scores[key], tuple(reasons[key])) for key in ordered]


def group_for(candidate: Candidate) -> Group:
    """§8.1: the group comes from status fields only. Deleted and rejected items never
    reach this point (hard filters)."""
    if candidate.item_type == "source_chunk":
        return "source_text"
    if (
        candidate.lifecycle_status in ("superseded", "retracted")
        or candidate.review_status == "disputed"
        or candidate.epistemic_status == "disputed"
    ):
        return "history_or_conflict"
    if candidate.lifecycle_status == "active" and candidate.review_status in (
        "approved",
        "not_required",
    ):
        return "governed"
    return "discussion"


def _end_of_day(day: date) -> datetime:
    """'What did we know on Sep 15' includes everything recorded during Sep 15 (UTC)."""
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC) - timedelta(
        microseconds=1
    )


def build_request(
    tenant: str,
    question: str,
    access: AccessScope,
    interpretation: QueryInterpretation,
    entity_ids: Sequence[UUID],
) -> RetrievalRequest:
    """Code, not the model, turns the interpretation into the request that runs."""
    return RetrievalRequest(
        tenant=tenant,
        question=question,
        access=access,
        searches=tuple(q.strip() for q in interpretation.sub_queries),
        entity_ids=tuple(entity_ids),
        knowledge_types=tuple(interpretation.knowledge_types),
        valid_from=interpretation.period_start,
        valid_to=interpretation.period_end,
        known_at=_end_of_day(interpretation.as_known_at) if interpretation.as_known_at else None,
        eligibility="governed_only" if interpretation.wants_official_only else "include_candidates",
    )


def _perspective(request: RetrievalRequest) -> str:
    period = (
        f"valid {request.valid_from or '…'} to {request.valid_to or '…'} (end exclusive)"
        if request.valid_from or request.valid_to
        else "any period"
    )
    known = f"as known at {request.known_at.isoformat()}" if request.known_at else "as known now"
    return f"{period}, {known}"


def _settings(request: RetrievalRequest) -> dict[str, Any]:
    return {
        "searches": len(request.searches),
        "entity_ids": [str(e) for e in request.entity_ids],
        "knowledge_types": list(request.knowledge_types),
        "valid_from": request.valid_from.isoformat() if request.valid_from else None,
        "valid_to": request.valid_to.isoformat() if request.valid_to else None,
        "known_at": request.known_at.isoformat() if request.known_at else None,
        "eligibility": request.eligibility,
        "scopes": sorted(f"{t}:{i or ''}" for t, i in request.access.scopes),
        "max_sensitivity": request.access.max_sensitivity,
        "per_search_limit": request.per_search_limit,
        "rerank_limit": request.rerank_limit,
        "rrf_k": RRF_K,
    }


def retrieve(
    request: RetrievalRequest,
    store: RetrievalStore,
    embedder: Embedder,
    reranker: Reranker,
    requested_by: str,
    ambiguities: Sequence[str] = (),
    coverage_gaps: Sequence[str] = (),
    interpreter: tuple[str | None, str | None] = (None, None),
    intent: Intent = "general",
) -> RetrievalResult:
    """Steps 6-8 and 11 of §16: search, merge, rerank, group, record the trace."""
    started = monotonic()
    trace_base = {
        "requested_by": requested_by,
        "question_hash": hashlib.sha256(request.question.encode()).hexdigest(),
        "settings": _settings(request),
        "interpreter_model": interpreter[0],
        "interpreter_prompt_version": interpreter[1],
        "embedding_model": embedder.model,
        "rerank_model": reranker.model,
    }
    try:
        result, counts, selected = _run(request, store, embedder, reranker)
    except Exception as error:
        store.save_trace(
            request.tenant,
            TraceRecord(
                **trace_base,
                counts={},
                selected=[],
                status="failed",
                duration_ms=int((monotonic() - started) * 1000),
                error=f"{type(error).__name__}: {error}"[:500],
            ),
        )
        raise
    trace_id = store.save_trace(
        request.tenant,
        TraceRecord(
            **trace_base,
            counts=counts,
            selected=selected,
            status="succeeded",
            duration_ms=int((monotonic() - started) * 1000),
        ),
    )
    gaps = list(coverage_gaps)
    if not result.items:
        gaps.append("nothing allowed for this asker matched the question")
    elif not any(item.group == "governed" for item in result.items):
        gaps.append("no approved (governed) record was found; the items found are unreviewed")
    return RetrievalResult(
        trace_id=trace_id,
        items=result.items,
        temporal_perspective=_perspective(request),
        coverage_gaps=tuple(gaps),
        unresolved_conflicts=result.unresolved_conflicts,
        ambiguities=tuple(ambiguities),
        unindexed_versions=result.unindexed_versions,
        entities=result.entities,
        intent=intent,
        asked_valid_from=request.valid_from,
        asked_valid_to=request.valid_to,
    )


def _run(
    request: RetrievalRequest, store: RetrievalStore, embedder: Embedder, reranker: Reranker
) -> tuple[RetrievalResult, dict[str, Any], list[dict[str, Any]]]:
    limit = request.per_search_limit
    numbered = len(request.searches) > 1
    rankings: list[tuple[str, Sequence[Candidate]]] = []
    embedded = embedder.embed(list(request.searches), "query")
    for i, (search, vector) in enumerate(
        zip(request.searches, embedded.vectors, strict=True), start=1
    ):
        suffix = f" (search {i})" if numbered else ""
        rankings.append((f"lexical{suffix}", store.lexical(request, search, embedder.model, limit)))
        rankings.append(
            (f"semantic{suffix}", store.semantic(request, vector, embedder.model, limit))
        )
    rankings.append(("structured", store.structured(request, limit)))

    fused = fuse(rankings)
    shortlist = fused[: request.rerank_limit]
    reranked = reranker.rerank(request.question, [f.candidate.text for f in shortlist])
    rerank_score = {s.index: s.score for s in reranked.scores}

    claim_ids = [f.candidate.item_id for f in shortlist if f.candidate.item_type == "claim_version"]
    evidence = store.evidence(request, claim_ids)
    items = []
    for index, f in enumerate(shortlist):
        c = f.candidate
        refs, withheld = evidence.get(c.item_id, ((), 0))
        if c.item_type == "source_chunk" and c.source_record_id is not None:
            refs = (
                EvidenceRef(
                    c.source_record_id,
                    "contextualizes",
                    f"chars:{c.chunk_start}-{c.chunk_end}",
                    None,
                    c.source_type,
                    c.source_external_id,
                ),
            )
        items.append(
            RetrievedItem(
                item_type=c.item_type,
                item_id=c.item_id,
                text=c.text,
                group=group_for(c),
                lifecycle_status=c.lifecycle_status,
                review_status=c.review_status,
                epistemic_status=c.epistemic_status,
                authority_kind=c.authority_kind,
                approved_by=c.approved_by,
                subject_entity_id=c.subject_entity_id,
                valid_from=c.valid_from,
                valid_to=c.valid_to,
                validity_stated=None
                if c.item_type == "source_chunk"
                else (c.valid_from is not None or c.valid_to is not None),
                reasons=f.reasons,
                fused_score=f.score,
                rerank_score=rerank_score.get(index),
                evidence=refs,
                evidence_withheld=withheld,
                version_number=c.version_number,
            )
        )
    # Groups first (from status), then the reranker's order inside each group.
    items.sort(key=lambda it: (GROUP_ORDER.index(it.group), -(it.rerank_score or 0.0)))
    unindexed = store.unindexed(request, embedder.model)
    counts: dict[str, Any] = {name: len(ranking) for name, ranking in rankings}
    counts |= {
        "fused": len(fused),
        "reranked": len(shortlist),
        "unindexed": unindexed,
        "rejected": dict(store.rejections(request)),
        "evidence_withheld": sum(it.evidence_withheld for it in items),
        "embedding_tokens": embedded.total_tokens,
        "rerank_tokens": reranked.total_tokens,
    }
    selected = [
        {
            "item_type": it.item_type,
            "item_id": str(it.item_id),
            "group": it.group,
            "reasons": list(it.reasons),
            "fused_score": round(it.fused_score, 6),
            "rerank_score": it.rerank_score,
        }
        for it in items
    ]
    conflicts = tuple(
        it.item_id
        for it in items
        if it.review_status == "disputed" or it.epistemic_status == "disputed"
    )
    result = RetrievalResult(
        trace_id=UUID(int=0),
        items=tuple(items),
        temporal_perspective="",
        unresolved_conflicts=conflicts,
        unindexed_versions=unindexed,
        entities=tuple(store.entity_names(request.tenant, request.entity_ids)),
    )
    return result, counts, selected


def interpret(
    question: str, model: StructuredModel, request_id: str
) -> StructuredResult[QueryInterpretation]:
    """Step 1 of §16: one structured model call, checked for meaning."""
    return model.generate(
        ModelRequest(
            task_type="memory_interpret",
            messages=(Message("user", question_message(question)),),
            prompt_version=INTERPRET_PROMPT_VERSION,
            request_id=request_id,
            system=INTERPRET_SYSTEM,
            max_output_tokens=2000,
            response_contract=QUERY_INTERPRETATION_V1,
        ),
        QueryInterpretation,
        partial(check_query_interpretation, question=question),
    )


def ask(
    question: str,
    tenant: str,
    access: AccessScope,
    requested_by: str,
    model: StructuredModel,
    store: RetrievalStore,
    embedder: Embedder,
    reranker: Reranker,
) -> RetrievalResult:
    """From a question to an evidence set: interpret, resolve names, build the request,
    retrieve. The model proposes; code decides what runs."""
    interpreted = interpret(question, model, request_id=f"interpret:{uuid4()}")
    reading = interpreted.value
    entity_ids: list[UUID] = []
    gaps = []
    for mention in reading.entities:
        found = store.resolve_entities(
            tenant, [canonical_key(mention.text)], [normalize_alias(mention.text)]
        )
        if not found:
            gaps.append(f"no known entity named {mention.text!r}; searched by text only")
        entity_ids += [e for e in found if e not in entity_ids]
    request = build_request(tenant, question, access, reading, entity_ids)
    served_by = interpreted.responses[-1].model if interpreted.responses else None
    return retrieve(
        request,
        store,
        embedder,
        reranker,
        requested_by,
        ambiguities=reading.ambiguities,
        coverage_gaps=gaps,
        interpreter=(served_by, INTERPRET_PROMPT_VERSION),
        intent=reading.intent,
    )
