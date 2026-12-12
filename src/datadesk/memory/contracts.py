"""Output contract for claim extraction, version 1 (task 1.5; used by task 1.6).

What a model must return when it turns a source text into candidate claims
(blueprint L2692-2756, L3334-3373). Extraction can only propose: it never
returns "confirmed", and every claim must quote the source word for word.

The schema stays simple (strings, enums, dates, lists of objects) so that every
provider's strict mode accepts it; finer rules live in `check_claim_extraction`.
"""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

CLAIM_EXTRACTION_V1 = "claim_extraction_v1"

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
    qualifiers: list[Qualifier] = []
    epistemic_status: ExtractedEpistemicStatus
    evidence_quote: str


class ClaimExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[ExtractedClaim]


def check_claim_extraction(result: ClaimExtraction, source_text: str) -> list[str]:
    """Layer 3 (meaning). Returns the problems found; empty means acceptable."""
    problems: list[str] = []
    seen: set[tuple[object, ...]] = set()
    for index, claim in enumerate(result.claims):
        where = f"claims[{index}]"
        if not claim.statement.strip():
            problems.append(f"{where}: statement is empty")
        if not _PREDICATE.match(claim.predicate):
            problems.append(f"{where}: predicate {claim.predicate!r} must be snake_case")
        if not claim.evidence_quote.strip() or claim.evidence_quote not in source_text:
            problems.append(f"{where}: evidence_quote must appear word for word in the source")
        if claim.valid_from and claim.valid_to and claim.valid_from >= claim.valid_to:
            problems.append(f"{where}: valid_from must be before valid_to")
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
