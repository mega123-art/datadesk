"""Memory summaries: derived projections, never truth (task 1.12; 7.12 §10, ADR-0003).

Used only to condense discussion and source text that does not fit a package. Four
defences against "a proposal became a decision" (§10):
1. Structure: a list of statements, each with a stance and the item numbers it cites.
2. The authority check below: decision or approval words need an attribution.
3. Placement: a summary is always shown as unreviewed, never as approved knowledge.
4. Coverage is computed by code from the citations, not reported by the model.
"""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from datadesk.memory.retrieval_contracts import ItemType, RetrievedItem

MEMORY_SUMMARY_V1 = "memory_summary_v1"
MAX_STATEMENTS = 8
MAX_STATEMENT_CHARS = 300

# ── Model output ─────────────────────────────────────────────────────────────

Stance = Literal[
    "proposal",  # someone suggests something
    "opinion",  # someone believes or assumes something
    "question",  # something asked or left open
    "reported_decision",  # someone SAYS a decision was made: reported, not established
    "statement",  # a plain statement of what an item says
    "disagreement",  # items that disagree: cites at least two
]


class SummaryStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    stance: Stance
    sources: list[int]  # the numbers of the items this sentence comes from


class SummaryDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statements: list[SummaryStatement]


# Words that claim authority, and words that say who claims it. A guard, not a proof:
# placement (always unreviewed) and the benchmark (task 1.15) back it up.
AUTHORITY_WORDS = re.compile(
    r"\b(approv\w*|decid\w*|decision\w*|agree\w*|confirm\w*|official\w*|sign\w*[- ]off|"
    r"ratif\w*|mandat\w*|polic(y|ies)|endors\w*|authori[sz]\w*)\b",
    re.IGNORECASE,
)
ATTRIBUTION_WORDS = re.compile(
    r"\b(says?|said|states?|stated|writes?|wrote|according to|reports?|reported|claims?|"
    r"claimed|propos\w*|suggest\w*|asks?|asked|believes?|believed|thinks?|thought|mentions?|"
    r"mentioned|no \w+ is recorded|not recorded)\b",
    re.IGNORECASE,
)


def check_summary(draft: SummaryDraft, item_count: int) -> list[str]:
    """Layer 3 (meaning). Returns the problems found; empty means acceptable."""
    problems: list[str] = []
    if not 1 <= len(draft.statements) <= MAX_STATEMENTS:
        problems.append(f"write 1 to {MAX_STATEMENTS} statements")
    for n, s in enumerate(draft.statements, start=1):
        if not s.text.strip() or len(s.text) > MAX_STATEMENT_CHARS:
            problems.append(f"statement {n}: 1 to {MAX_STATEMENT_CHARS} characters")
        if not s.sources or any(not 1 <= i <= item_count for i in s.sources):
            problems.append(f"statement {n}: cite item numbers between 1 and {item_count}")
        if s.stance == "disagreement" and len(set(s.sources)) < 2:
            problems.append(f"statement {n}: a disagreement cites at least two items")
        if AUTHORITY_WORDS.search(s.text) and not ATTRIBUTION_WORDS.search(s.text):
            problems.append(
                f"statement {n}: decision or approval words must say who said so "
                "(e.g. 'X proposed', 'a message states'); never state a decision as fact"
            )
    return problems


def coverage_notes(draft: SummaryDraft, item_count: int) -> tuple[str, ...]:
    """Which items no statement cites: computed here, never asked of the model."""
    cited = {i for s in draft.statements for i in s.sources}
    missing = [i for i in range(1, item_count + 1) if i not in cited]
    if not missing:
        return ()
    return (f"items {', '.join(map(str, missing))} of {item_count} are not reflected",)


# ── What is stored (7.12 §10.1) ──────────────────────────────────────────────


@dataclass(frozen=True)
class SourceItem:
    item_type: ItemType
    item_id: UUID  # claim and metric versions never change; chunks are of immutable sources


def fingerprint(items: Sequence[RetrievedItem], summary_version: str) -> str:
    """Same items, same statuses, same prompt: same summary. Any status change (a claim
    approved, retracted, disputed) gives a new fingerprint, so a stale summary is never
    reused."""
    parts = sorted(
        f"{i.item_type}:{i.item_id}:{i.lifecycle_status}:{i.review_status}:{i.epistemic_status}"
        for i in items
    )
    return hashlib.sha256("\n".join([summary_version, *parts]).encode()).hexdigest()


@dataclass(frozen=True)
class MemorySummary:
    summary_id: UUID
    statements: tuple[SummaryStatement, ...]
    source_items: tuple[SourceItem, ...]  # in the order they were numbered (1, 2, ...)
    fingerprint: str
    generated_at: datetime
    summary_version: str  # the prompt version
    model: str | None  # the model that wrote it
    coverage_notes: tuple[str, ...]
    # Scope and sensitivity are those of its sources, looked up by the store when saved.
    required_scopes: tuple[str, ...] = ()
    max_sensitivity: str | None = None

    @property
    def unresolved_conflicts(self) -> tuple[str, ...]:
        return tuple(s.text for s in self.statements if s.stance == "disagreement")
