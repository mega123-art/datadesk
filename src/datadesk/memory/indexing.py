"""Search projections: the copies of memory that search runs over (task 1.10).

Blueprint L3034-3058 (projections are derived, never the truth), 7.12 §3-4, ADR-0002
(chunk size), ADR-0003 task 1.10 section. Three kinds of item are indexed:
- claim versions:  subject name + statement + value + qualifiers;
- metric versions: the registry definition, so "Net Revenue" finds its definition;
- source text:     split into overlapping chunks, each located in the source.

Statuses are NOT copied into the text: search reads them live from the main tables,
so a projection never goes stale when a claim is approved or superseded. Content is
append-only, so the only staleness left is "not indexed yet".
Domain code: the database and the embedding provider arrive through ports.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from datadesk.shared.retrieval_models import Embedder, Embeddings

# Bump a version when its text recipe changes: everything is then indexed again.
CLAIM_REPRESENTATION = "claim-text-v1"
METRIC_REPRESENTATION = "metric-text-v1"
CHUNK_REPRESENTATION = "source-chunk-v1"

# ADR-0002: about 400 tokens with 50 overlapping. With no tokenizer at hand we use the
# usual rule of thumb for English, about 4 characters per token.
CHUNK_CHARS = 1600
OVERLAP_CHARS = 200

_WORD = re.compile(r"\S+")


class IndexingError(Exception):
    """Indexing cannot make progress (a store that does not record what it wrote)."""


# ── Chunking ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int  # characters [start, end) of the source: text == source[start:end]
    end: int
    text: str


def chunk_text(
    text: str, max_chars: int = CHUNK_CHARS, overlap_chars: int = OVERLAP_CHARS
) -> list[Chunk]:
    """Split on word boundaries into chunks of at most `max_chars` (a single longer
    word becomes its own chunk). Each chunk after the first starts at the earliest
    word that lies within `overlap_chars` of the previous chunk's end, so a sentence
    cut at a boundary still appears whole in one of the two chunks."""
    words = [(m.start(), m.end()) for m in _WORD.finditer(text)]
    chunks: list[Chunk] = []
    i = 0
    while i < len(words):
        start = words[i][0]
        j = i
        while j + 1 < len(words) and words[j + 1][1] - start <= max_chars:
            j += 1
        end = words[j][1]
        chunks.append(Chunk(len(chunks), start, end, text[start:end]))
        if j == len(words) - 1:
            break
        # Always move forward by at least one word, so the loop ends.
        i = next((k for k in range(i + 1, j + 1) if words[k][0] >= end - overlap_chars), j + 1)
    return chunks


# ── What each kind of item looks like as searchable text ─────────────────────


@dataclass(frozen=True)
class ClaimRow:
    version_id: UUID
    subject_name: str
    predicate: str
    statement: str
    value: str
    unit: str | None
    qualifiers: Mapping[str, str]


@dataclass(frozen=True)
class MetricRow:
    version_id: UUID
    metric_name: str
    metric_key: str
    version_number: int
    description: str
    grain: str
    unit: str


@dataclass(frozen=True)
class SourceRow:
    source_id: UUID
    content: str


def claim_searchable_text(row: ClaimRow) -> str:
    """The statement plus the facts that make exact lookups work: the entity's
    official name (the statement may use an alias), the value and its qualifiers."""
    lines = [row.subject_name, row.statement, f"{row.predicate.replace('_', ' ')}: {row.value}"]
    if row.unit:
        lines[-1] += f" {row.unit}"
    lines += [f"{name}: {value}" for name, value in sorted(row.qualifiers.items())]
    return "\n".join(lines)


def metric_searchable_text(row: MetricRow) -> str:
    return "\n".join(
        [
            f"{row.metric_name} ({row.metric_key}), definition version {row.version_number}",
            row.description,
            f"grain: {row.grain}",
            f"unit: {row.unit}",
        ]
    )


# ── Port and the indexing loop ───────────────────────────────────────────────

TargetType = Literal["claim_version", "metric_version", "source"]


@dataclass(frozen=True)
class ProjectionDraft:
    target_type: TargetType
    target_id: UUID
    representation_version: str
    text: str
    chunk: Chunk | None = None  # sources only


class IndexStore(Protocol):
    """Each `pending_*` returns items with no current projection for this
    representation and embedding model. `write` stores drafts with their vectors in
    one transaction, skips any already written, and returns how many it inserted."""

    def pending_claims(self, tenant: str, model: str, limit: int) -> list[ClaimRow]: ...
    def pending_metrics(self, tenant: str, model: str, limit: int) -> list[MetricRow]: ...
    def pending_sources(self, tenant: str, model: str, limit: int) -> list[SourceRow]: ...
    def write(
        self, tenant: str, drafts: Sequence[ProjectionDraft], embeddings: Embeddings
    ) -> int: ...


@dataclass
class IndexReport:
    claim_versions: int = 0
    metric_versions: int = 0
    sources: int = 0
    chunks: int = 0
    tokens: int = 0


def _drafts_for_claims(rows: Sequence[ClaimRow]) -> list[ProjectionDraft]:
    return [
        ProjectionDraft(
            "claim_version", r.version_id, CLAIM_REPRESENTATION, claim_searchable_text(r)
        )
        for r in rows
    ]


def _drafts_for_metrics(rows: Sequence[MetricRow]) -> list[ProjectionDraft]:
    return [
        ProjectionDraft(
            "metric_version", r.version_id, METRIC_REPRESENTATION, metric_searchable_text(r)
        )
        for r in rows
    ]


def _drafts_for_sources(rows: Sequence[SourceRow]) -> list[ProjectionDraft]:
    return [
        ProjectionDraft("source", r.source_id, CHUNK_REPRESENTATION, chunk.text, chunk)
        for r in rows
        for chunk in chunk_text(r.content)
    ]


def index_tenant(
    tenant: str, store: IndexStore, embedder: Embedder, batch_size: int = 64
) -> IndexReport:
    """Index everything not yet indexed for this embedding model. Safe to rerun: a
    second run finds nothing pending and makes no provider call."""
    report = IndexReport()
    kinds = (
        ("claim_versions", store.pending_claims, _drafts_for_claims),
        ("metric_versions", store.pending_metrics, _drafts_for_metrics),
        ("sources", store.pending_sources, _drafts_for_sources),
    )
    for counter, pending, make_drafts in kinds:
        seen: set[UUID] = set()
        while rows := pending(tenant, embedder.model, batch_size):
            drafts = make_drafts(rows)
            ids = {d.target_id for d in drafts}
            # Guards against looping forever: every pending item must produce text, and
            # nothing written may come back as pending.
            if len(ids) != len(rows) or ids & seen:
                raise IndexingError(f"{counter}: pending items are not being indexed")
            seen |= ids
            embeddings = embedder.embed([d.text for d in drafts], "document")
            written = store.write(tenant, drafts, embeddings)
            setattr(report, counter, getattr(report, counter) + len(rows))
            if counter == "sources":
                report.chunks += written
            report.tokens += embeddings.total_tokens
    return report
