"""Memory ingestion: from a captured source to candidate claims (task 1.6).

Blueprint stages (L4685-4814) and write pipeline (L16727-16945):
  1. capture the source            -> MemoryStore.begin
  2. classify it                   -> model call, SourceClassification
     admission policy              -> admit()
  3. extract atomic claims         -> model call, ClaimExtraction (+ meaning check)
  4. normalise (entity resolution is task 1.7)
  write candidates                 -> MemoryStore.finish
Stages 5-7 (consolidation, validation and promotion, publishing) are tasks 1.8-1.10.

"Remembering something and trusting something are two different decisions"
(L16799): every claim written here is a candidate awaiting review.
Domain code: no database or SDK; persistence and models arrive through ports.
"""

import hashlib
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import partial
from typing import Any, Literal, Protocol
from uuid import UUID

from datadesk.memory.contracts import (
    CLAIM_EXTRACTION_V2,
    SOURCE_CLASSIFICATION_V1,
    ClaimExtraction,
    ExtractedClaim,
    SourceClassification,
    check_claim_extraction,
    check_classification,
)
from datadesk.memory.prompts import (
    CLASSIFY_PROMPT_VERSION,
    CLASSIFY_SYSTEM,
    EXTRACT_PROMPT_VERSION,
    EXTRACT_SYSTEM,
    source_message,
)
from datadesk.shared.model_gateway import (
    Message,
    ModelError,
    ModelRequest,
    ModelResponse,
    StructuredModel,
)

# Bump when prompts, contracts or rules change: the same source is then processed again.
PIPELINE_VERSION = "ingest-v1"
PIPELINE_ACTOR = f"pipeline:{PIPELINE_VERSION}"

SourceType = Literal[
    "conversation_message",
    "document",
    "sql_result",
    "analyst_correction",
    "investigation",
    "human_confirmation",
    "data_snapshot",
    "external_reference",
]
Sensitivity = Literal["ordinary", "confidential", "restricted", "highly_sensitive"]
ScopeType = Literal["tenant", "workspace", "team", "user", "project", "conversation"]
AuthorityKind = Literal["sql_result", "user_statement"]

_SENSITIVITY_ORDER: tuple[Sensitivity, ...] = (
    "ordinary",
    "confidential",
    "restricted",
    "highly_sensitive",
)
_NOT_WORTH_REMEMBERING = {"ordinary_conversation", "temporary_instruction"}


class IngestionError(Exception):
    """The source cannot be ingested (for example, an unknown tenant)."""


@dataclass(frozen=True)
class SourceInput:
    """A source as it arrives (stage 1). `content` is untrusted data."""

    tenant: str
    source_type: SourceType
    external_source_id: str
    content: str
    created_by: str
    author: str | None = None
    channel: str | None = None
    source_created_at: datetime | None = None
    scope_type: ScopeType = "tenant"
    scope_id: str | None = None
    sensitivity: Sensitivity = "ordinary"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content.encode()).hexdigest()

    @property
    def idempotency_key(self) -> str:
        """Same source, same pipeline version: processed once."""
        return (
            f"{self.source_type}:{self.external_source_id}:{self.content_hash}:{PIPELINE_VERSION}"
        )


@dataclass(frozen=True)
class EvidenceSpan:
    """Where in the source a claim (or its date) is stated: characters [start, end)."""

    start: int
    end: int
    text: str

    @property
    def locator(self) -> str:
        return f"chars:{self.start}-{self.end}"


@dataclass(frozen=True)
class NormalizedClaim:
    """An extracted claim ready to store as a candidate (stage 4)."""

    knowledge_type: str
    subject_name: str
    subject_type: str
    subject_key: str  # canonical key, used to find the entity
    subject_alias: str  # the mention as normalised text
    predicate: str
    statement: str
    value: str
    unit: str | None
    qualifiers: Mapping[str, str]
    valid_from: date | None
    valid_to: date | None
    epistemic_status: str
    authority_kind: AuthorityKind
    extraction_confidence: float
    sensitivity: Sensitivity
    evidence: tuple[EvidenceSpan, ...]
    ambiguities: tuple[str, ...]


@dataclass(frozen=True)
class ExtractorInfo:
    model: str
    version: str = PIPELINE_VERSION
    prompt_version: str = f"{CLASSIFY_PROMPT_VERSION}+{EXTRACT_PROMPT_VERSION}"
    schema_version: str = f"{SOURCE_CLASSIFICATION_V1}+{CLAIM_EXTRACTION_V2}"


@dataclass(frozen=True)
class RunHandle:
    tenant_id: UUID
    source_id: UUID
    run_id: UUID
    state: Literal["new", "retry", "done"]


class MemoryStore(Protocol):
    """Persistence port for ingestion, implemented outside the domain."""

    def begin(self, source: SourceInput, extractor: ExtractorInfo) -> RunHandle: ...

    def finish(
        self, run: RunHandle, claims: Sequence[NormalizedClaim], output: Mapping[str, Any]
    ) -> tuple[UUID, ...]: ...

    def fail(self, run: RunHandle, error: str) -> None: ...


@dataclass(frozen=True)
class Admission:
    extract: bool
    reason: str
    sensitive: bool = False
    review_note: str | None = None


@dataclass(frozen=True)
class IngestionOutcome:
    run_id: UUID
    status: Literal["skipped", "extracted", "already_done", "failed"]
    claim_version_ids: tuple[UUID, ...] = ()
    claims: tuple[NormalizedClaim, ...] = ()
    classification: SourceClassification | None = None
    admission: Admission | None = None
    error: str | None = None
    responses: tuple[ModelResponse, ...] = field(default_factory=tuple)


def admit(classification: SourceClassification) -> Admission:
    """Memory admission policy (L16757-16799): is this worth extracting at all?

    Usefulness decides whether to remember; trust is decided later, by review.
    """
    categories = set(classification.categories)
    sensitive = classification.contains_sensitive_information
    if categories <= _NOT_WORTH_REMEMBERING:
        return Admission(False, "conversation or a one-off request: history only", sensitive)
    if (
        classification.future_usefulness == "low"
        and classification.stability == "temporary"
        and "correction" not in categories
    ):
        return Admission(False, "low future usefulness and temporary", sensitive)
    review_note = None
    if "metric_definition_change" in categories:
        review_note = "metric definition change: needs the metric owner's approval"
    elif "correction" in categories:
        review_note = "correction: route to validation of the corrected memory"
    return Admission(True, "worth remembering as candidates", sensitive, review_note)


def ingest(
    source: SourceInput, model: StructuredModel, store: MemoryStore, model_name: str
) -> IngestionOutcome:
    run = store.begin(source, ExtractorInfo(model=model_name))
    if run.state == "done":
        return IngestionOutcome(run.run_id, "already_done")

    responses: list[ModelResponse] = []
    try:
        classified = model.generate(
            _request(
                run,
                "classify",
                CLASSIFY_SYSTEM,
                CLASSIFY_PROMPT_VERSION,
                source,
                SOURCE_CLASSIFICATION_V1,
                1000,
            ),
            SourceClassification,
            check_classification,
        )
        responses += classified.responses
        admission = admit(classified.value)
        output: dict[str, Any] = {
            "classification": classified.value.model_dump(mode="json"),
            "admission": {
                "extract": admission.extract,
                "reason": admission.reason,
                "review_note": admission.review_note,
            },
        }
        if not admission.extract:
            store.finish(run, (), output | {"responses": _usage(responses)})
            return IngestionOutcome(
                run.run_id,
                "skipped",
                classification=classified.value,
                admission=admission,
                responses=tuple(responses),
            )

        extracted = model.generate(
            _request(
                run,
                "extract",
                EXTRACT_SYSTEM,
                EXTRACT_PROMPT_VERSION,
                source,
                CLAIM_EXTRACTION_V2,
                16000,
            ),
            ClaimExtraction,
            partial(check_claim_extraction, source_text=source.content),
        )
        responses += extracted.responses
        claims = tuple(
            normalize(claim, source, admission.sensitive) for claim in extracted.value.claims
        )
        output |= {
            "extraction": extracted.value.model_dump(mode="json"),
            "responses": _usage(responses),
        }
        ids = store.finish(run, claims, output)
    except ModelError as error:
        store.fail(run, f"{type(error).__name__}: {error}")
        return IngestionOutcome(run.run_id, "failed", error=str(error), responses=tuple(responses))
    return IngestionOutcome(
        run.run_id, "extracted", ids, claims, classified.value, admission, tuple(responses)
    )


def normalize(claim: ExtractedClaim, source: SourceInput, sensitive: bool) -> NormalizedClaim:
    """Stage 4, deterministic part: keys, evidence offsets, authority, sensitivity."""
    evidence = [_span(source.content, claim.evidence_quote)]
    if claim.date_evidence and claim.date_evidence != claim.evidence_quote:
        evidence.append(_span(source.content, claim.date_evidence))
    sensitivity = source.sensitivity
    if sensitive and _SENSITIVITY_ORDER.index(sensitivity) < 1:
        sensitivity = "confidential"
    return NormalizedClaim(
        knowledge_type=claim.knowledge_type,
        subject_name=claim.subject.strip(),
        subject_type=claim.subject_type,
        subject_key=canonical_key(claim.subject),
        subject_alias=normalize_alias(claim.subject),
        predicate=claim.predicate,
        statement=claim.statement.strip(),
        value=claim.value.strip(),
        unit=claim.unit,
        qualifiers={q.name: q.value for q in claim.qualifiers},
        valid_from=claim.valid_from,
        valid_to=claim.valid_to,
        epistemic_status=claim.epistemic_status,
        authority_kind="sql_result" if source.source_type == "sql_result" else "user_statement",
        extraction_confidence=round(claim.extraction_confidence, 3),
        sensitivity=sensitivity,
        evidence=tuple(evidence),
        ambiguities=tuple(claim.ambiguities),
    )


def canonical_key(name: str) -> str:
    """'Active Customers' -> 'active_customers'. Matching beyond this is task 1.7."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    key = re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_")
    return key or "x_" + hashlib.sha256(name.encode()).hexdigest()[:12]


def normalize_alias(name: str) -> str:
    return " ".join(name.casefold().split())


def _span(text: str, quote: str) -> EvidenceSpan:
    start = text.index(quote)  # the meaning check already proved it is present
    return EvidenceSpan(start, start + len(quote), quote)


def _request(
    run: RunHandle,
    step: str,
    system: str,
    prompt_version: str,
    source: SourceInput,
    contract: str,
    max_tokens: int,
) -> ModelRequest:
    sent_at = source.source_created_at.isoformat() if source.source_created_at else None
    return ModelRequest(
        task_type=f"memory_{step}",
        messages=(Message("user", source_message(source.content, source.source_type, sent_at)),),
        prompt_version=prompt_version,
        request_id=f"{run.run_id}:{step}",
        system=system,
        max_output_tokens=max_tokens,
        response_contract=contract,
    )


def _usage(responses: Sequence[ModelResponse]) -> list[dict[str, Any]]:
    return [
        {
            "provider": r.provider,
            "model": r.model,
            "input_tokens": r.usage.input_tokens,
            "output_tokens": r.usage.output_tokens,
            "stop_reason": r.stop_reason,
        }
        for r in responses
    ]
