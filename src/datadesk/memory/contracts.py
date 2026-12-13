"""Output contracts for memory ingestion (tasks 1.5 and 1.6).

Two model calls per source (blueprint L4685-4814, L16727-16945):
- classification (stage 2): what kind of message is this, is it worth remembering?
- claim extraction (stage 3): the atomic claims it states, each with evidence.

Extraction can only propose: it never returns "confirmed"; every claim quotes the
source word for word, and every date quotes the words it came from.

The schemas stay simple (strings, numbers, enums, dates, lists of objects) so every
provider's strict mode accepts them; finer rules live in the check functions.
"""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

SOURCE_CLASSIFICATION_V1 = "source_classification_v1"
CLAIM_EXTRACTION_V2 = "claim_extraction_v2"

# ── Stage 2: classification and admission signals ───────────────────────────

SourceCategory = Literal[
    "business_rule",
    "metric_definition_change",
    "historical_observation",
    "preference",
    "hypothesis",
    "correction",
    "temporary_instruction",  # a one-off question, request or instruction
    "ordinary_conversation",
]
Level = Literal["low", "medium", "high"]


class SourceClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[SourceCategory]
    future_usefulness: Level
    stability: Literal["temporary", "ongoing"]
    contains_sensitive_information: bool
    reason: str


def check_classification(result: SourceClassification) -> list[str]:
    problems = []
    if not result.categories:
        problems.append("categories must name at least one category")
    if len(set(result.categories)) != len(result.categories):
        problems.append("categories must not repeat")
    if not result.reason.strip():
        problems.append("reason is empty")
    return problems


# ── Stage 3: atomic claims ───────────────────────────────────────────────────

KnowledgeType = Literal[
    "fact",
    "event",
    "definition",
    "business_rule",
    "procedure",
    "preference",
    "finding",
    "decision",
]
EntityType = Literal[
    "metric",
    "segment",
    "customer",
    "product",
    "seller",
    "category",
    "team",
    "person",
    "business_concept",
    "data_object",
]
# "confirmed" is deliberately absent: only review or verification can confirm.
ExtractedEpistemicStatus = Literal["observed", "inferred", "hypothesis", "disputed"]

_PREDICATE = re.compile(r"^[a-z][a-z0-9_]*$")


class Qualifier(BaseModel):
    """A narrowing condition, such as region = south or segment = enterprise."""

    model_config = ConfigDict(extra="forbid")
    name: str
    value: str


class ExtractedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str
    knowledge_type: KnowledgeType
    subject: str
    subject_type: EntityType
    predicate: str
    value: str
    unit: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None  # exclusive, like every period in the schema
    date_evidence: str | None = None  # the source words the dates come from
    qualifiers: list[Qualifier] = []
    epistemic_status: ExtractedEpistemicStatus
    evidence_quote: str
    extraction_confidence: float  # how sure the reading is, not whether the claim is true
    ambiguities: list[str] = []  # anything a reviewer must decide


class ClaimExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[ExtractedClaim]


def check_claim_extraction(result: ClaimExtraction, source_text: str) -> list[str]:
    """Layer 3 (meaning). Returns the problems found; empty means acceptable."""
    problems: list[str] = []
    seen: set[tuple[object, ...]] = set()
    for index, claim in enumerate(result.claims):
        where = f"claims[{index}]"
        if not claim.statement.strip() or not claim.subject.strip() or not claim.value.strip():
            problems.append(f"{where}: statement, subject and value must not be empty")
        if not _PREDICATE.match(claim.predicate):
            problems.append(f"{where}: predicate {claim.predicate!r} must be snake_case")
        if not claim.evidence_quote.strip() or claim.evidence_quote not in source_text:
            problems.append(f"{where}: evidence_quote must appear word for word in the source")
        has_dates = claim.valid_from is not None or claim.valid_to is not None
        if has_dates and (not claim.date_evidence or claim.date_evidence not in source_text):
            problems.append(
                f"{where}: dates need date_evidence quoted word for word from the source"
            )
        if claim.valid_from and claim.valid_to and claim.valid_from >= claim.valid_to:
            problems.append(f"{where}: valid_from must be before valid_to")
        if not 0 <= claim.extraction_confidence <= 1:
            problems.append(f"{where}: extraction_confidence must be between 0 and 1")
        names = [q.name for q in claim.qualifiers]
        if len(set(names)) != len(names):
            problems.append(f"{where}: qualifier names must not repeat")
        key = (
            claim.subject.casefold(),
            claim.predicate,
            claim.value.casefold(),
            claim.valid_from,
            claim.valid_to,
            frozenset((q.name, q.value) for q in claim.qualifiers),
        )
        if key in seen:
            problems.append(f"{where}: duplicates an earlier claim")
        seen.add(key)
    return problems
