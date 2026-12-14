"""Memory summaries: the storage port and making a summary (task 1.12; 7.12 §10,
ADR-0003).

A summary is made only for items that did not fit a package, is reused while its items
and their statuses are unchanged (the fingerprint), and is checked by the authority rule
before it is stored. Domain code: the database arrives through `SummaryStore`, the model
through `StructuredModel`.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Protocol
from uuid import UUID, uuid4

from datadesk.memory.context_contracts import section_for
from datadesk.memory.context_text import entry_text
from datadesk.memory.prompts import (
    SUMMARIZE_PROMPT_VERSION,
    SUMMARIZE_SYSTEM,
    summary_items_message,
)
from datadesk.memory.retrieval_contracts import RetrievedItem
from datadesk.memory.summary_contracts import (
    MEMORY_SUMMARY_V1,
    MemorySummary,
    SourceItem,
    SummaryDraft,
    check_summary,
    coverage_notes,
    fingerprint,
)
from datadesk.shared.model_gateway import Message, ModelRequest, StructuredModel


class SummaryError(Exception):
    """A summary cannot be stored or made (e.g. it cites items outside the tenant)."""


class SummaryStore(Protocol):
    def find(self, tenant: str, fingerprint: str) -> MemorySummary | None:
        """The stored summary for exactly these items, statuses and prompt, if any."""
        ...

    def save(self, tenant: str, summary: MemorySummary) -> MemorySummary:
        """Store it and return what was stored: scope, sensitivity and source records are
        computed from the database, never taken from the caller. If the fingerprint is
        already stored, the existing summary is returned. Raises SummaryError when an
        item is not this tenant's."""
        ...

    def delete_for_source(self, tenant: str, source_record_id: UUID) -> int:
        """Purge: delete every summary that holds this source's words. Returns how many."""
        ...


def summarize(
    items: Sequence[RetrievedItem],
    tenant: str,
    model: StructuredModel,
    store: SummaryStore,
    request_id: str,
) -> MemorySummary:
    """Condense these items, or reuse the stored summary of exactly these items and
    statuses. The model sees them in the package's own text form (labels, and content
    inside <text>), so the same protections against injected text apply."""
    if not items:
        raise SummaryError("nothing to summarise")
    fp = fingerprint(items, SUMMARIZE_PROMPT_VERSION)
    stored = store.find(tenant, fp)
    if stored is not None:
        return stored
    numbered = [entry_text(section_for(item), item) for item in items]
    result = model.generate(
        ModelRequest(
            task_type="memory_summarize",
            messages=(Message("user", summary_items_message(numbered)),),
            prompt_version=SUMMARIZE_PROMPT_VERSION,
            request_id=request_id,
            system=SUMMARIZE_SYSTEM,
            max_output_tokens=2000,
            response_contract=MEMORY_SUMMARY_V1,
        ),
        SummaryDraft,
        partial(check_summary, item_count=len(items)),
    )
    draft = result.value
    return store.save(
        tenant,
        MemorySummary(
            summary_id=uuid4(),
            statements=tuple(draft.statements),
            source_items=tuple(SourceItem(i.item_type, i.item_id) for i in items),
            fingerprint=fp,
            generated_at=datetime.now(UTC),
            summary_version=SUMMARIZE_PROMPT_VERSION,
            model=result.responses[-1].model if result.responses else None,
            coverage_notes=coverage_notes(draft, len(items)),
        ),
    )
